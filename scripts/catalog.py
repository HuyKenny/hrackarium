"""Merge offers from all shops into products and keep everything stable between runs.

Matching: EAN/GTIN first, then a set number (LEGO 42115, Playmobil 71148, Bruder 02752 …) for the brands that print it,
otherwise the offer stays its own product. Slugs, price history and a short snapshot of products that went out of stock
live in data/state/state.json.gz (CI keeps it encrypted as a release asset).
"""
import gzip
import json
import os
import re
import statistics
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import taxonomy as X

APP = Path(__file__).resolve().parent.parent
RAW = APP / "data/raw"
WEEKLY = APP / "data/weekly"   # offers frozen by the last weekly (full) run: the product range changes only then
STATE = APP / "data/state"
TODAY = date.today()
DAY = TODAY.toordinal()
GONE_DAYS = 45            # an out-of-stock product keeps its page ("momentálně nedostupné") this long, then a redirect stub
REDIRECT_DAYS = 365       # ... then its URL is an instant redirect to its category this long (Kenny 22. 12. 2026), then 404
REDIRECT_CAP = int(os.environ.get("HRK_REDIRECT_CAP", "20000"))   # size of state["moved"] (only priority URLs among them become 301s, build.py)
HISTORY_DAYS = 120


def norm_ean(e):
    d = re.sub(r"\D", "", str(e or ""))
    if len(d) in (8, 12, 13, 14) and set(d) != {"0"}:
        d = d.lstrip("0").zfill(13) if len(d) > 8 else d
        return d if len(d) <= 13 else ""
    return ""


def https(u):
    return "https://" + u[7:] if (u or "").startswith("http://") else (u or "")


def shop_fallback(shop, rec):
    """Single-brand shops (LEGO.com) name products without the brand ("Starter Kit"): their own category, unless vetoed."""
    return shop.get("fallback_cat") if shop.get("fallback_cat") and not X.veto(rec) else None


# Image sources ranked by weight for the product's main photo (measured 10. 11. 2026): hosts whose renditions we can request small go first,
# datadepo (fixed 688 px, 300-500 kB) last — a product sold by several shops should not get its heaviest photo.
SMALL_IMG = ("lego.com/cdn", "cdn.myshoptet.com", "cdn.sevt.cz", "mrakyhracek.cz/data/tmp", "pompo.cz/data/tmp", "sparkys.cz/data/cache",
             "i.actva.cz", "bruderland.cz/data/tmp")


def img_rank(u):
    if not u:
        return 3
    if any(h in u for h in SMALL_IMG):
        return 0
    return 2 if "images.datadepo.cz" in u else 1


def full_mode():
    """Full run = the range comes straight from the fresh feeds (new products appear, vanished ones go).
    Otherwise (daily/push runs) the range is the weekly snapshot and today's feeds only refresh price and link."""
    return os.environ.get("HRK_FULL") == "1" or not WEEKLY.exists()


def todays_prices(path):
    over = {}
    if path.exists():
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                if float(r.get("p") or 0) > 0 and r.get("go"):
                    over[r["id"]] = (r["p"], r.get("was"), r["go"], r.get("url"))
    return over


def load_offers(shops):
    out, dropped = [], Counter()
    full = full_mode()
    for s in shops:
        only_match = bool(s.get("match_only"))
        # match_only shops never change the range, so they always come from today's feed (prices fresh every day)
        p = (RAW if full or only_match else WEEKLY) / f"{s['id']}.jsonl.gz"
        if not p.exists():
            continue
        over = {} if full or only_match else todays_prices(RAW / f"{s['id']}.jsonl.gz")
        with gzip.open(p, "rt", encoding="utf-8") as f:
            for line in f:
                r = json.loads(line)
                o = over.get(r["id"])
                if o:
                    r["p"], r["was"], r["go"] = o[0], o[1], o[2]
                    r["url"] = o[3] or r.get("url")
                if only_match:                      # attach() only: the matched product keeps its own category, name and photos
                    price = float(r.get("p") or 0)
                    ean, setno = norm_ean(r.get("ean")), X.set_number(r, X.brand_of(r) or "")
                    if price > 0 and r.get("go") and (ean or setno):
                        out.append({"shop": s["id"], "oid": r["id"], "ean": ean, "setno": setno, "match_only": True,
                                    "price": round(price), "was": round(float(r.get("was") or 0)), "url": r.get("url") or "", "go": r["go"]})
                    continue
                cat = X.classify(r) or (shop_fallback(s, r))
                if not cat:
                    dropped[s["id"]] += 1
                    continue
                price = float(r["p"] or 0)
                if price <= 0 or not r.get("go"):
                    continue
                brand = X.brand_of(r) or s.get("brand", "")
                title = X.clean(r["t"])
                out.append({
                    "shop": s["id"], "oid": r["id"], "title": title, "desc": X.clean(re.sub(r"<[^>]+>", " ", r.get("d") or "")),
                    "brand": brand, "ean": norm_ean(r.get("ean")), "setno": X.set_number(r, brand),
                    "img": "" if s.get("no_images") else https(r.get("img")),
                    "imgs": [] if s.get("no_images") else [https(u) for u in r.get("imgs") or [] if u][:4],
                    "price": round(price), "was": round(float(r.get("was") or 0)), "url": r.get("url") or "", "go": r["go"],
                    "cat": cat, "age": X.age_of(r), "sex": X.gender_of(r), "path": r.get("cat") or "",
                })
    return out, dropped


class DSU:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def mixed(s):
    """Prefer normally cased titles over SHOUTING ones."""
    letters = [c for c in s if c.isalpha()]
    return sum(1 for c in letters if c.islower()) / (len(letters) or 1)


def cluster(offers, shop_rank):
    dsu = DSU()
    for i, o in enumerate(offers):
        dsu.find(i)
    first = {}
    for i, o in enumerate(offers):
        for key in (("e:" + o["ean"]) if o["ean"] else None, ("s:" + o["setno"]) if o["setno"] else None):
            if key:
                if key in first:
                    dsu.union(first[key], i)
                else:
                    first[key] = i
    groups = defaultdict(list)
    for i in range(len(offers)):
        groups[dsu.find(i)].append(offers[i])
    products = []
    for offs in groups.values():
        eans = sorted({o["ean"] for o in offs if o["ean"]})
        sets = sorted({o["setno"] for o in offs if o["setno"]})
        pid = ("e:" + eans[0]) if eans else ("s:" + sets[0]) if sets else f"o:{offs[0]['shop']}:{offs[0]['oid']}"
        # one offer per shop (the cheapest), cheapest first
        best = {}
        for o in sorted(offs, key=lambda o: o["price"]):
            best.setdefault(o["shop"], o)
        shop_offers = sorted(best.values(), key=lambda o: (o["price"], shop_rank.get(o["shop"], 99)))
        rep = sorted(offs, key=lambda o: (shop_rank.get(o["shop"], 99), -mixed(o["title"])))[0]
        name = re.sub(r"^(\S+(?:\s\S+)?)\s+\1\b", r"\1", rep["title"], flags=re.I)      # "PlanToys PlanToys Bobří hráz" -> "PlanToys Bobří hráz"
        brands = Counter(o["brand"] for o in offs if o["brand"])
        cats = Counter(o["cat"] for o in offs)
        cat = cats.most_common(1)[0][0]
        if cat.split("/")[0] in ("fan-darky", "drevene") and len(cats) > 1:   # broad buckets lose against a concrete category
            cat = next(c for c, _ in cats.most_common() if c.split("/")[0] not in ("fan-darky", "drevene"))
        ages = [o["age"] for o in offs if o["age"] is not None]
        sexes = {o["sex"] for o in offs if o["sex"]}
        desc = max((o["desc"] for o in offs), key=len)
        # bambule.cz thumbnails do not show in some visitors' browsers (10. 11. 2026): use any other shop's picture first
        img_order = sorted(offs, key=lambda o: (o["shop"] == "bambule", img_rank(o["img"]), shop_rank.get(o["shop"], 99)))
        img = next((o["img"] for o in img_order if o["img"]), "")
        imgs = []
        for o in offs:
            for u in [o["img"]] + o["imgs"]:
                if u and u != img and u not in imgs:
                    imgs.append(u)
        products.append({
            "_keys": ["e:" + e for e in eans] + ["s:" + x for x in sets],
            "id": pid, "name": name, "brand": brands.most_common(1)[0][0] if brands else "", "ean": eans[0] if eans else "",
            "cat": cat, "age": min(ages) if ages else None, "sex": sexes.pop() if len(sexes) == 1 else "", "desc": desc,
            "img": img, "imgs": imgs[:6], "dry": " ".join(o["title"] for o in offs).lower(),
            "paths": " ".join(sorted({o["path"] for o in offs if o["path"]}))[:500],
            "offers": [{"shop": o["shop"], "price": o["price"], "was": o["was"], "go": o["go"], "url": o["url"]} for o in shop_offers],
            "price": shop_offers[0]["price"],
            "lego": X.lego_series(name) if (brands.most_common(1)[0][0] if brands else "") == "LEGO" or cat == "lego" else "",
            "lic": X.licences_of(name),
        })
    return products


MATCH_RATIO = (0.35, 3.0)    # measured 19. 12. 2026 on Alza: 0.7-1.5x for 92 %, outliers were pack sizes and wrong matches


def attach(products, extra, shop_rank):
    """match_only offers (Alza) join a product we already have — by EAN, or by set number only when the offer has no EAN.
    They never create a product, never merge two of ours and never touch name/category/photos/pid. Returns {shop: attached}."""
    by_key = {}
    for p in products:
        for k in p.pop("_keys", ()):
            by_key.setdefault(k, p)
    best = {}
    for o in sorted(extra, key=lambda o: o["price"]):
        p = by_key.get("e:" + o["ean"]) if o["ean"] else by_key.get("s:" + o["setno"]) if o["setno"] else None
        if p is not None:
            best.setdefault((p["id"], o["shop"]), (p, o))
    got = Counter()
    for p, o in best.values():
        if any(x["shop"] == o["shop"] for x in p["offers"]):
            continue
        # one EAN, another pack (1 balloon vs 50) or a wrong set: off by more than this from our shops' median is not the same offer
        ratio = o["price"] / statistics.median(x["price"] for x in p["offers"])
        if not MATCH_RATIO[0] <= ratio <= MATCH_RATIO[1]:
            got["_price_mismatch"] += 1
            continue
        p["offers"].append({"shop": o["shop"], "price": o["price"], "was": o["was"], "go": o["go"], "url": o["url"]})
        p["offers"].sort(key=lambda x: (x["price"], shop_rank.get(x["shop"], 99)))
        p["price"] = p["offers"][0]["price"]
        got[o["shop"]] += 1
    return dict(got)


def sanity(products):
    """Price errors in feeds: an offer under 45 % of the same product's other offers is dropped."""
    dropped = 0
    for p in products:
        if len(p["offers"]) < 3:
            continue
        keep = []
        for o in p["offers"]:
            others = [x["price"] for x in p["offers"] if x is not o]
            if o["price"] < 0.45 * statistics.median(others):
                dropped += 1
            else:
                keep.append(o)
        p["offers"] = keep
        p["price"] = keep[0]["price"]
    return dropped


# ---------------------------------------------------------------- slugs, history, gone products

def product_slug(p):
    s = X.slugify(p["name"])
    if p["brand"] and not s.startswith(X.slugify(p["brand"])) and X.slugify(p["brand"]) not in s:
        s = X.slugify(p["brand"]) + "-" + s
    return s[:90].rsplit("-", 1)[0] if len(s) > 90 else s


def assign_slugs(products, state):
    slugs = state.setdefault("slugs", {})
    used = set(slugs.values())
    new = 0
    for p in products:
        if p["id"] in slugs:
            continue
        base = product_slug(p) or "hracka"
        s, i = base, 2
        while s in used:
            s, i = f"{base}-{i}", i + 1
        slugs[p["id"]] = s
        used.add(s)
        new += 1
    for p in products:
        p["slug"] = slugs[p["id"]]
    return new


def price_history(products, state):
    """Change points [day, price] per product; the 30-day low is what shoppers care about (and it is honest:
    only prices we saw ourselves)."""
    ph = state.setdefault("ph", {})
    for p in products:
        h = ph.setdefault(p["id"], [])
        if not h or h[-1][1] != p["price"] or DAY - h[-1][0] >= 7:
            if h and h[-1][0] == DAY:
                h[-1][1] = p["price"]
            else:
                h.append([DAY, p["price"]])
        while len(h) > 1 and h[1][0] <= DAY - HISTORY_DAYS:
            h.pop(0)
        p["hist"] = h
        prices = [x[1] for x in h if x[0] >= DAY - 30] + ([h[0][1]] if h and h[0][0] < DAY - 30 else [])
        p["low30"] = min(prices) if prices else p["price"]
        p["since"] = h[0][0]
    live = {p["id"] for p in products}
    for k in list(ph):
        if k not in live and (not ph[k] or ph[k][-1][0] < DAY - HISTORY_DAYS):
            ph.pop(k)


AGG_DAYS = 120


def collect_study_data(products, state):
    """Daily aggregates for the data studies (huy.cz/barometr, /studie/): how many products carry a claimed original price ("was"), how big the
    claimed discounts are, and for how many of them the claimed price is higher than anything we saw as a selling price in the last 14 days.
    Aggregates only (the public repo and the studies never carry shop-level prices). One entry per day, idempotent for the same day."""
    agg = state.setdefault("agg", {})
    rows = []
    for p in products:
        o = p["offers"][0]
        claim = o.get("was") or 0
        if claim <= o["price"] or (claim - o["price"]) / claim > 0.8:
            continue
        h = p.get("hist") or [[DAY, p["price"]]]
        seen = h[0][0] <= DAY - 7                      # at least a week of our own observations
        recent = [x[1] for x in h if x[0] >= DAY - 14]
        before = [x[1] for x in h if x[0] < DAY - 14]
        top = max(recent + before[-1:] or [p["price"]])
        rows.append((p["cat"].split("/")[0], round((claim - o["price"]) / claim * 100), seen, claim > top * 1.01))
    pct = sorted(r[1] for r in rows)
    eligible = [r for r in rows if r[2]]
    by_cat = {}
    for top in {p["cat"].split("/")[0] for p in products}:
        n = sum(1 for p in products if p["cat"].split("/")[0] == top)
        c = [r for r in rows if r[0] == top]
        by_cat[top] = [n, len(c), sorted(r[1] for r in c)[len(c) // 2] if c else 0]
    agg[str(DAY)] = {"n": len(products), "multi": sum(1 for p in products if len(p["offers"]) > 1), "claim": len(rows),
                     "med": pct[len(pct) // 2] if pct else 0, "p25": pct[len(pct) // 4] if pct else 0, "p75": pct[len(pct) * 3 // 4] if pct else 0,
                     "elig": len(eligible), "unseen": sum(1 for r in eligible if r[3]), "cat": by_cat}
    for k in list(agg):
        if int(k) < DAY - AGG_DAYS:
            agg.pop(k)


def gone_products(products, state, last_seen_snapshot):
    """Products that disappeared keep a "momentálně nedostupné" page for GONE_DAYS (search engines and links keep
    working; the page points to similar toys). After that their URL becomes a redirect stub to the category for
    REDIRECT_DAYS: state["moved"] = {slug: [category, first stub day]}, at most REDIRECT_CAP (oldest drop first)."""
    gone = state.setdefault("gone", {})
    moved = state.setdefault("moved", {})
    live = {p["id"] for p in products}
    for pid, snap in last_seen_snapshot.items():
        if pid not in live and pid not in gone:
            gone[pid] = dict(snap, day=DAY)
    for pid in list(gone):
        if pid in live:
            gone.pop(pid)
        elif gone[pid]["day"] < DAY - GONE_DAYS:
            g = gone.pop(pid)
            moved[g["slug"]] = [g["cat"], DAY]
    live_slugs = {p["slug"] for p in products}
    for s in [s for s, (_, d) in moved.items() if s in live_slugs or d < DAY - REDIRECT_DAYS]:
        moved.pop(s)
    if len(moved) > REDIRECT_CAP:
        for s in sorted(moved, key=lambda s: moved[s][1])[:len(moved) - REDIRECT_CAP]:
            moved.pop(s)
    state["snap"] = {p["id"]: {"slug": p["slug"], "name": p["name"], "brand": p["brand"], "cat": p["cat"], "img": p["img"],
                               "price": p["price"]} for p in products if p.get("page")}
    return gone


def load_state():
    p = STATE / "state.json.gz"
    if p.exists():
        with gzip.open(p, "rt", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state):
    STATE.mkdir(parents=True, exist_ok=True)
    with gzip.open(STATE / "state.json.gz", "wt", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, separators=(",", ":"))
