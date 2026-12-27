"""Keeps the app's prices fresh when the government file (Precios Claros) can't be downloaded.

Only for the app's scanner and "Armá tu compra", never for the index. Runs after the daily online catalogue
(catalogo.yml). If the province prices on the branch app-sepa are older than today's online prices, it replaces the
price of each chain that also sells online with today's online shelf price, for the same barcode:
  - only chains whose online prices matched their shelf prices on the last good government day (control.json,
    at least 90% of products within 15%); Carrefour Maxi (80%) and chains with no online shop keep their last price;
  - only when the new price is between half and double the old one (anything else is a wrong unit or a typo);
  - our daily collection (data/, data-extra/) first, the full online catalogue second.
Then it rebuilds "Armá tu compra" (c/) and the same-kind groups (g/, k/) from the refreshed prices.
meta.json gets "online_date" (the day of the online prices) and "fresh" (the chains that have it).

python app_refresco.py --sepa <app-sepa folder> [--catalogo catalogo.json.gz]
"""
import csv
import glob
import gzip
import json
import os
import re
import shutil
import statistics
import sys
from collections import defaultdict

import sepa_app as S

ROOT = os.path.dirname(os.path.abspath(__file__))


def arg(name, default=""):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def online_prices():
    """{shop: {ean: shelf price}} from the latest day of our own collection, and its date."""
    days = sorted(glob.glob(os.path.join(ROOT, "data", "*.csv.gz")))
    if not days:
        return {}, ""
    day = os.path.basename(days[-1])[:10]
    out = defaultdict(dict)
    for p in [days[-1]] + glob.glob(os.path.join(ROOT, "data-extra", day + ".csv.gz")):
        for r in csv.DictReader(gzip.open(p, "rt", encoding="utf-8")):
            try:
                e, v = str(int(float(r["ean"]))), float(r["price"])
                lp = float(r.get("list_price") or 0)
            except (TypeError, ValueError):
                continue
            if r.get("available") == "True" and v > 0:
                # same rule as sepa_app.py's check: the list price when believable (not Jumbo, Vea, Disco)
                out[r["shop"]][e] = lp if r["shop"] not in ("Jumbo", "Vea", "Disco") and v <= lp <= v * 3 else v
    return out, day


def build_compra(sepa, names, meta):
    """c/<prov>.json for "Armá tu compra" from the published province prices (same rules as sepa_app.compra_files)."""
    items = []
    for iid, label, size_txt, unit, std, rx, ex in S.COMPRA:
        rxc, exc = re.compile(rx), re.compile(ex)
        items.append((iid, unit, std, {e: n for e, n in names.items() if rxc.search(S.plain(n)) and not exc.search(S.plain(n))}))
    for prov in meta["prov"]:
        shards = {os.path.basename(f)[:2]: json.load(open(f)) for f in glob.glob(os.path.join(sepa, "p", prov, "*.json"))}
        out = {}
        for iid, unit, std, match in items:
            rows = []
            for e, n in match.items():
                sz = S.size_of(None, None, n)
                if not sz or sz[1] != unit or not (std * 0.4 <= sz[0] <= std * 2.5):
                    continue
                for ch, price, nb in shards.get(e[-2:], {}).get(e, []):
                    rows.append((ch, e, S.nice(n), price / sz[0] * std, std / sz[0]))
            if not rows:
                continue
            mid = statistics.median(r[3] for r in rows)
            g = defaultdict(list)
            for ch, e, n, p, r in rows:
                if mid / 4 <= p <= mid * 4:
                    g[ch].append((p, e, n, r))
            d = {}
            for ch, lst in g.items():
                lst.sort()
                pick = lambda f: lst[min(len(lst) - 1, int(round(f * (len(lst) - 1))))]
                d[str(ch)] = [[round(x[0]), x[1], x[2], round(x[3], 3)] for x in (lst[0], pick(0.5), pick(0.8))]
            out[iid] = d
        os.makedirs(os.path.join(sepa, "c"), exist_ok=True)
        json.dump(out, open(os.path.join(sepa, "c", prov + ".json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))


def main():
    sepa = arg("--sepa")
    meta = json.load(open(os.path.join(sepa, "meta.json"), encoding="utf-8"))
    ours, day = online_prices()
    cat_path = arg("--catalogo")
    cat = {}
    if cat_path and os.path.exists(cat_path):
        try:
            cat = json.load(gzip.open(cat_path, "rt", encoding="utf-8"))
        except (OSError, ValueError) as e:
            print("catalogue not readable:", str(e)[:100])
    day = max(day, cat.get("date", ""))
    if not day or day <= meta["date"]:
        print(f"government prices ({meta['date']}) are as new as the online ones ({day}): nothing to do")
        return
    try:
        check = json.load(open(os.path.join(sepa, "control.json"), encoding="utf-8")).get("check", {})
    except (OSError, ValueError):
        check = {}
    fresh = {}  # chain index -> online shop
    by_name = {v: k for k, v in S.APP_NAMES.items()}  # "Comodín" -> "Comodin" (its rows come from the online catalogue)
    for i, c in enumerate(meta["chains"]):
        shop = c.get("shop") or by_name.get(c["name"])
        # chains we only have online (their rows are online prices already), or that passed the shelf check
        if shop and (c["name"] not in check or (check[c["name"]].get("within_15pct") or 0) >= 0.9):
            fresh[i] = shop
    price_of = lambda shop, e: ours.get(shop, {}).get(e) or ((cat.get("shops", {}).get(shop, {}).get("products", {}).get(e) or [0])[0])
    changed = kept = 0
    for f in glob.glob(os.path.join(sepa, "p", "*", "*.json")):
        d = json.load(open(f, encoding="utf-8"))
        dirty = False
        for e, rows in d.items():
            for row in rows:
                shop = fresh.get(row[0])
                if not shop:
                    continue
                new = price_of(shop, e)
                if new and row[1] / 2 <= new <= row[1] * 2:
                    if round(new) != row[1]:
                        row[1] = round(new)
                        dirty = True
                    changed += 1
                else:
                    kept += 1
        if dirty:
            json.dump(d, open(f, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    meta["online_date"] = day
    meta["fresh"] = sorted(fresh)
    json.dump(meta, open(os.path.join(sepa, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print(f"online prices of {day} for {len(fresh)} chains: {changed} prices updated, {kept} kept from {meta['date']}")

    # rebuild "Armá tu compra" and the same-kind groups from the refreshed prices
    names = {e: n for e, n, b in json.load(open(os.path.join(sepa, "s.json"), encoding="utf-8"))}
    try:
        for r in json.load(open(os.path.join(ROOT, "app", "data", "index.json"), encoding="utf-8")):
            names.setdefault(r[0], r[1])
    except (OSError, ValueError):
        pass
    for old in ("c", "g", "k"):
        shutil.rmtree(os.path.join(sepa, old), ignore_errors=True)
    build_compra(sepa, names, meta)
    sizes = {e: v for e, v in ((e, S.size_of(None, None, n)) for e, n in names.items()) if v}
    prices = []
    for prov in meta["prov"]:
        for f in glob.glob(os.path.join(sepa, "p", prov, "*.json")):
            for e, lst in json.load(open(f, encoding="utf-8")).items():
                prices.extend((e, prov, ch, price) for ch, price, nb in lst)
    S.kind_files(sepa, sizes, names, prices)


if __name__ == "__main__":
    main()
