# La Canasta: adds the products of the new supermarkets to the basket (run by hand once, 1 December 2026).
#
# From 1 December 2026 the index also counts Cordiez (Córdoba), Vea (Cencosud, like Jumbo) and Coto.
# A product of these shops only enters if it is EXACTLY a product already in the basket: the same barcode
# as a basket product of Carrefour, Jumbo, ChangoMás or Día, so it gets that product's type. Then the same
# strict rules as ampliar_canasta.py: in stock on at least 85% of the days, in stock 6 of the last 7 days,
# its name never changed, its price never tripled or fell to a third from one day to the next, and at most
# 10 products of each type in each shop (the ones in stock most days first).
# Coto: its barcode is in extra.product_main_ean, and the price used is the shelf price of store 200 (Coto's
# online store), which has no promotions: Coto only counts in the regular-price index.
# Disco (same owner as Jumbo and Vea) and Toledo (98% of its prices never change) are collected, not counted.
# Usage: python sumar_supermercados.py          -> prints what would be added
#        python sumar_supermercados.py --apply  -> adds them to basket.csv, counting from 2026-12-01

import csv, glob, gzip, json, os, sys
from collections import defaultdict

START = "2026-12-01"     # first day these products count
SINCE = "2026-11-11"     # days looked at (the new shops are collected since 11 Nov 2026)
MAX_PER = 10
MIN_DAYS_SHARE = 0.85
NEW_SHOPS = ["Cordiez", "Vea", "Coto"]

basket = list(csv.DictReader(open("basket.csv", encoding="utf-8")))
ean_rows = defaultdict(list)
for r in basket:
    if r["ean"] and r["shop"] in ("Carrefour", "Jumbo", "ChangoMas", "Dia"):
        ean_rows[r["ean"]].append(r)
ean_type = {e: rs[0] for e, rs in ean_rows.items() if len({x["type_id"] for x in rs}) == 1}
have = {(r["shop"], r["sku_id"]) for r in basket}


def norm_ean(x):
    try:
        return str(int(float(x)))
    except (TypeError, ValueError):
        return ""


days = defaultdict(dict)  # shop -> date -> sku -> (ean, name, price or None)
for p in sorted(glob.glob("data-extra/????-??-??.csv.gz")):
    d = os.path.basename(p)[:10]
    if not SINCE <= d <= START:
        continue
    for r in csv.DictReader(gzip.open(p, "rt", encoding="utf-8")):
        if r["shop"] in ("Cordiez", "Vea"):
            ok = r["available"] == "True" and float(r["price"] or 0) > 0
            days[r["shop"]].setdefault(d, {})[r["sku_id"]] = (norm_ean(r["ean"]), r["name"], float(r["price"]) if ok else None)
for p in sorted(glob.glob("data/????-??-??.csv.gz")):
    d = os.path.basename(p)[:10]
    if not SINCE <= d <= START:
        continue
    for r in csv.DictReader(gzip.open(p, "rt", encoding="utf-8")):
        if r["shop"] != "Coto":
            continue
        ex = json.loads(r["extra"] or "{}")
        s200 = (ex.get("stores") or {}).get("200")
        ok = r["available"] == "True" and s200 and float(s200) > 0
        days["Coto"].setdefault(d, {})[r["sku_id"]] = (norm_ean(ex.get("product_main_ean")), r["name"], float(s200) if ok else None)

added = []
for shop in NEW_SHOPS:
    dates = sorted(days[shop])
    cands = defaultdict(list)
    for sku in {k for d in dates for k in days[shop][d]}:
        if (shop, sku) in have:
            continue
        hist = [days[shop][d].get(sku) for d in dates]
        e = next((h[0] for h in hist if h and h[0]), "")
        if e not in ean_type:
            continue
        ps = [h[2] for h in hist if h and h[2]]
        if len(ps) < MIN_DAYS_SHARE * len(dates) or sum(1 for h in hist[-7:] if h and h[2]) < 6:
            continue
        if len({h[1] for h in hist if h}) > 1:
            continue
        if any(b / a > 3 or b / a < 1 / 3 for a, b in zip(ps, ps[1:])):
            continue
        b = ean_type[e]
        cands[b["type_id"]].append((len(ps), len(ean_rows[e]), sku, e, next(h[1] for h in hist if h), b))
    n = 0
    for t, lst in sorted(cands.items()):
        lst.sort(key=lambda x: (-x[0], -x[1], x[2]))
        for _, _, sku, e, name, b in lst[:MAX_PER]:
            added.append({"type_id": t, "product_type": b["product_type"], "category": b["category"], "shop": shop,
                          "sku_id": sku, "ean": e, "name": name, "from_date": START})
            n += 1
    print(f"{shop}: {n} products, {len(cands)} types ({len(dates)} days, {dates[0]} to {dates[-1]})")

if "--apply" in sys.argv:
    cols = ["type_id", "product_type", "category", "shop", "sku_id", "ean", "name", "from_date"]
    with open("basket.csv", "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writerows(added)
    print(f"basket.csv: {len(added)} products added, counting from {START}.")
