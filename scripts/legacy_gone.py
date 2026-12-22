#!/usr/bin/env python3
"""Product URLs from the 404 logs that this catalogue does not have (an older shop on the domain, or products dropped before
dead URLs got redirect pages) -> the category their words classify into. Only confident matches (a strong title phrase).

    python3 scripts/legacy_gone.py [--redirects] [--root] <404-report.json> [...]   # rows: {"path", "kind": "real", "cf_hits", "gsc"}

--root:      also old product URLs at the top level (/lego-city-60246-policejni-stanice/), 301 rules only

--redirects: real 301 rules in a marked block of data/redirects.txt (build.py redirects_file skips a source that is a live
             page again and sends a rule whose category left to the nearest listing). Capped at MAX_RULES and so that the
             file keeps well under the 2 000 static rules Cloudflare allows.
default:     data/gone-legacy.tsv (slug <TAB> category) for build.py redirect_stubs - when _redirects is full."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import taxonomy as X  # noqa: E402

APP = Path(__file__).resolve().parent.parent
TSV = APP / "data/gone-legacy.tsv"
RED = APP / "data/redirects.txt"
MARK = "# --- product URLs from the 404 logs (scripts/legacy_gone.py) ---"
MAX_RULES, STATIC_BUDGET = 600, 1500
SPAM = re.compile(r"casino|kasino|poker|slot|viagra|cialis|porn|xxx|sex|escort|loan|pujck|crypto", re.I)
SRC = re.compile(r"/produkt/([a-z0-9][a-z0-9_-]{0,200})/(?:\d{1,5}/)?")
ROOT = re.compile(r"/([a-z0-9][a-z0-9_-]{2,200})/")


def category(slug):
    words = re.sub(r"[-_]\d{5,}$", "", slug).replace("-", " ").replace("_", " ")
    if hasattr(X, "title_class"):          # (category, strong): a strong title phrase only
        cat, strong = X.title_class({"t": words})
        return cat if cat and cat != X.VETOED and strong and cat in X.TREE else None
    cat = X.classify({"t": words})          # title rules only (no shop path here)
    return cat if cat in X.TREE else None


def main(args):
    redirects = "--redirects" in args
    root = redirects and "--root" in args
    rows = []
    for f in (a for a in args if not a.startswith("--")):
        rows += json.loads(Path(f).read_text())["rows"]
    rows.sort(key=lambda r: -(r.get("cf_hits") or 0) - 1000 * bool(r.get("gsc")) - 100 * len(r.get("linked_from") or []))
    if redirects:
        text = RED.read_text() if RED.exists() else "# old URL -> new URL, status (build.py redirects_file)\n"
        head, _, block = text.partition(MARK)
        have = {l.split()[0]: l.split()[1] for l in block.splitlines() if l.strip() and not l.startswith("#")}
        other = {l.split()[0] for l in head.splitlines() if l.strip() and not l.startswith("#")}
        budget = min(MAX_RULES, STATIC_BUDGET - len(other))
    else:
        have = {}
        if TSV.exists():
            have = dict(l.split("\t")[:2] for l in TSV.read_text().splitlines() if l.strip() and not l.startswith("#"))
        budget = 10 ** 9
    added = skipped = 0
    for r in rows:
        m = SRC.fullmatch(r["path"]) or (root and ROOT.fullmatch(r["path"]))
        if r.get("kind") != "real" or not m or SPAM.search(r["path"]) or len(have) >= budget:
            continue
        key = r["path"] if redirects else m.group(1)
        if key in have or (redirects and key in other) or (not redirects and r["path"] != f"/produkt/{m.group(1)}/"):
            continue
        cat = category(m.group(1))
        if not cat:
            skipped += 1
            continue
        have[key] = f"/{cat}/" if redirects else cat
        added += 1
    if redirects:
        RED.write_text(head.rstrip("\n") + "\n" + MARK + "\n" + "".join(f"{s} {t} 301\n" for s, t in have.items()))
        print(f"{RED.name}: {len(have)} product rules in the 404 block ({added} new, {skipped} without a confident category, budget {budget})")
    else:
        TSV.write_text("# old product URL slug <TAB> category (scripts/legacy_gone.py; build.py writes redirect pages)\n"
                       + "".join(f"{s}\t{c}\n" for s, c in have.items()))
        print(f"{TSV.name}: {len(have)} lines ({added} new, {skipped} without a confident category)")


if __name__ == "__main__":
    main(sys.argv[1:])
