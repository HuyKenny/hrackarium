#!/usr/bin/env python3
"""Deploy dist/ as Workers static assets — no Worker script anywhere, so no request is ever billed.

    python3 scripts/deploy.py staging       # one Worker "hrackarium-staging" on workers.dev (noindex build, must fit one Worker)
    python3 scripts/deploy.py production    # main Worker on hrackarium.cz/* (+ www) + the product shard Worker(s)
    python3 scripts/deploy.py production --plan   # only print the split and check the limits (no upload, no secrets needed)

Workers FREE (account on Free since 22. 12. 2026): a Worker version holds at most 20 000 files and the account has no
room for another Worker (100/100). Product pages /produkt/<x>… always go to the existing shard Workers (SHARDS) by the
first character of the slug; each shard gets the routes hrackarium.cz/produkt/<x>* (more specific routes win over
hrackarium.cz/*). Everything else stays in the main Worker. Before anything is uploaded the script checks that every
Worker fits LIMIT and that no new shard Worker would be needed - it never creates one. Every shard is assets-only too.
Needs CLOUDFLARE_API_TOKEN + CLOUDFLARE_ACCOUNT_ID in the environment (GitHub secrets). Prints no secrets.
"""
import json
import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
DIST = APP / "dist"
LIMIT = int(os.environ.get("CF_WORKER_FILE_LIMIT", "18500"))     # Workers Free: 20 000 files per version (margin kept)
MAIN = "hrackarium"
# Shard Workers that EXIST, with the first characters of the product slugs they serve. These are exactly the routes
# hrackarium.cz/produkt/<c>* that the zone has (checked 22. 12. 2026), so a deploy never moves a route; every other
# first character (0, s-z, ...) is served by the main Worker. Never add a Worker here without creating it first (Kenny).
SHARDS = {"hrackarium-s00": "123456789abcdefghijklmnopqr"}


def worker_of(slug):
    """Which Worker serves /produkt/<slug>/ (build.py budgets product pages per Worker with this)."""
    return next((name for name, chars in SHARDS.items() if slug[:1] in chars), MAIN)
WRANGLER = "wrangler@4.151.3"
ZONE = "hrackarium.cz"


def count(d):
    return sum(1 for p in d.rglob("*") if p.is_file())


FORBIDDEN = ("main", "d1_databases", "kv_namespaces", "r2_buckets", "durable_objects", "queues", "services", "ai", "browser",
             "vectorize", "hyperdrive", "analytics_engine_datasets", "triggers", "cron", "workflows")


def wrangler(cfg, name):
    """Cost guard: this site must stay assets-only (no Worker script, no D1/KV/R2/AI binding, no cron) — static asset
    requests are free, anything with code or storage is billed on the shared Cloudflare account."""
    bad = [k for k in FORBIDDEN if k in cfg]
    if bad:
        sys.exit(f"refusing to deploy {name}: billed features in config: {bad}")
    if set(cfg.get("assets", {})) - {"directory", "html_handling", "not_found_handling"}:
        sys.exit(f"refusing to deploy {name}: unexpected assets options")
    path = APP / f".wrangler-{name}.json"
    path.write_text(json.dumps(cfg, indent=1))
    r = subprocess.run(["npx", "--yes", WRANGLER, "deploy", "--config", str(path)], cwd=APP)
    path.unlink(missing_ok=True)
    if r.returncode:
        sys.exit(f"deploy of {name} failed")


def base_cfg(name, directory):
    return {"name": name, "compatibility_date": "2026-10-01", "preview_urls": False, "observability": {"enabled": False},
            "assets": {"directory": str(directory), "html_handling": "auto-trailing-slash", "not_found_handling": "404-page"}}


def main():
    env = sys.argv[1] if len(sys.argv) > 1 else "staging"
    plan_only = "--plan" in sys.argv
    total = count(DIST)
    print(f"dist: {total} files, limit {LIMIT} per Worker")
    if env == "staging":
        if total > LIMIT:
            sys.exit(f"staging must fit one Worker ({total} > {LIMIT}); build with HRK_MAX_PRODUCTS")
        if plan_only:
            return
        cfg = base_cfg("hrackarium-staging", DIST)
        cfg["workers_dev"] = True
        wrangler(cfg, "hrackarium-staging")
        return
    prod = DIST / "produkt"
    files = Counter()
    for p in (prod.iterdir() if prod.exists() else []):
        files[worker_of(p.name)] += count(p) if p.is_dir() else 1
    extra = 3                     # 404.html, _headers, _redirects in every shard
    main_files = total - sum(n for w, n in files.items() if w != MAIN)
    print(f"plan: {MAIN} {main_files} files (of them {files[MAIN]} product files); "
          + "; ".join(f"{w} {files[w] + extra} files" for w in SHARDS))
    over = [w for w in SHARDS if files[w] + extra > LIMIT] + ([MAIN] if main_files > LIMIT else [])
    if over:
        sys.exit(f"over the Workers Free limit of {LIMIT} files: {over} - nothing uploaded (lower the product budget in build.py)")
    if plan_only:
        return
    shard_dirs = []
    for i, (name, chars) in enumerate(SHARDS.items()):     # always deploy every shard: their routes exist
        d = APP / f"dist-s{i:02d}"
        shutil.rmtree(d, ignore_errors=True)
        (d / "produkt").mkdir(parents=True)
        for p in list(prod.iterdir()) if prod.exists() else []:
            if worker_of(p.name) == name:
                shutil.move(str(p), d / "produkt" / p.name)
        shutil.copy(DIST / "404.html", d / "404.html")
        shutil.copy(DIST / "_headers", d / "_headers")
        if (DIST / "_redirects").exists():      # product 301s (/produkt/<old slug>/ -> category) are answered by the shard
            shutil.copy(DIST / "_redirects", d / "_redirects")
        shard_dirs.append((name, d, chars))
    print(f"sharded: {len(shard_dirs)} shard Workers, main keeps {count(DIST)} files")
    for name, d, chars in shard_dirs:
        if count(d) > LIMIT:
            sys.exit(f"shard {name} too big")
    if count(DIST) > LIMIT:
        sys.exit("main too big")
    for name, d, chars in shard_dirs:
        cfg = base_cfg(name, d)
        cfg["workers_dev"] = False
        cfg["routes"] = [{"pattern": f"{ZONE}/produkt/{c}*", "zone_name": ZONE} for c in chars]
        wrangler(cfg, name)
    cfg = base_cfg(MAIN, DIST)
    cfg["workers_dev"] = False
    cfg["routes"] = [{"pattern": f"{ZONE}/*", "zone_name": ZONE}, {"pattern": f"www.{ZONE}/*", "zone_name": ZONE}]
    wrangler(cfg, MAIN)


if __name__ == "__main__":
    main()
