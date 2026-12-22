"""Builds the price data of the La Canasta app (lacanastaindex.com/app) from the daily price files. Runs every day.

python make_app_precios.py   (reads this folder, writes app/data/; promos.json and inflacion.json there are edited by hand)

Writes:
  index.json        every product available today: ean, name, brand, category, cheapest price and shop, number of shops
  p/<nn>.json       details by the EAN's last two digits: price in each shop today (paid and regular)
                    and the cheapest price of each of the last 31 days (for the history chart and the verdict)
  meta.json         date, shops, categories
  photos: "f" in p/<nn>.json, the store's own photo address (from precios/fotos.json and app-datos/fotos-app.json
          in the prices folder, when they exist). Photos load from the store; nothing is copied.

Rules (same as the index and the brand reports):
  - only available products, with a real barcode (13-digit codes starting with 2 are in-store weighed items: skipped)
  - Coto: shelf price of store 200
  - Jumbo, Vea, Disco: their regular price field is not reliable, so regular = paid
  - a price more than 2.5x or less than 0.4x the median of the same barcode in other shops that day is a website error: dropped
"""
import argparse, csv, gzip, json, os, re, statistics, unicodedata
from collections import defaultdict

SHOPS = ["Carrefour", "Coto", "Dia", "ChangoMas", "Jumbo", "Vea", "Disco", "Cordiez", "Josimar", "ModoMarket", "Toledo", "Comodin"]
NO_LIST = {"Jumbo", "Vea", "Disco"}
CATS = [  # (id, name, keywords in a shop's category path or product name), first match wins
    ("bebidas", "Bebidas", r"bebida|gaseosa|cerveza|vino|agua|jugo|aperitivo|fernet|whisky|licor"),
    ("lacteos", "Lácteos y quesos", r"l[aá]cteo|leche|yogur|queso|manteca|crema|dulce de leche|postre"),
    ("carnes", "Carnes y fiambres", r"carne|carnicer|pollo|pescad|fiambre|embutid|salchich|hamburgues|jam[oó]n|salam"),
    ("verduleria", "Frutas y verduras", r"fruta|verdur|verduler"),
    ("congelados", "Congelados", r"congelad"),
    ("limpieza", "Limpieza", r"limpieza|detergente|lavandina|jab[oó]n para ropa|suavizante|papel higi|rollo de cocina|servillet"),
    ("perfumeria", "Perfumería y bebés", r"perfumer|higiene|cuidado personal|shampoo|desodorante|pañal|beb[eé]s?\b|cosm[eé]t"),
    ("almacen", "Almacén", r"."),
]


def norm_ean(x):
    try:
        return str(int(float(x)))
    except (TypeError, ValueError):
        return ""


def load_day(prices_dir, day):
    """{ean: {shop: (name, brand, category, paid, regular)}} for one day."""
    out = {}
    for sub in ("data", "data-extra"):
        path = os.path.join(prices_dir, sub, f"{day}.csv.gz")
        if not os.path.exists(path):
            continue
        for r in csv.DictReader(gzip.open(path, "rt", encoding="utf-8")):
            if r.get("available") != "True" or r["shop"] not in SHOPS:
                continue
            ean = norm_ean(r.get("ean"))
            paid = float(r.get("price") or 0)
            reg = float(r.get("list_price") or 0) or paid
            if r["shop"] == "Coto":
                ex = json.loads(r.get("extra") or "{}")
                ean = norm_ean(ex.get("product_main_ean")) or ean
                s = (ex.get("stores") or {}).get("200")
                paid = reg = float(s) if s else paid
            if r["shop"] in NO_LIST:
                reg = paid
            if not ean or len(ean) < 8 or paid <= 0 or (len(ean) == 13 and ean.startswith("2")):
                continue
            reg = max(reg, paid)
            out.setdefault(ean, {})[r["shop"]] = (re.sub(r"\s+", " ", r["name"]).strip(), (r.get("brand") or "").strip(),
                                                   r.get("category") or "", paid, reg)
    for ean, d in out.items():
        if len(d) >= 3:
            med = statistics.median(v[3] for v in d.values())
            for s in [s for s, v in d.items() if v[3] > 2.5 * med or v[3] < 0.4 * med]:
                del d[s]
    return out


def category(rows):
    # the shops' own aisle names first; the product name only when no aisle says anything
    paths = " ".join(v[2] for v in rows.values()).lower()
    names = " ".join(v[0] for v in rows.values()).lower()
    for text in (paths, names):
        for cid, _, rx in CATS[:-1]:
            if re.search(rx, text):
                return cid
    return "almacen"


def best_name(rows):
    # the most complete name, cleaned of a shop's doubled title ("X 1 Kg X 1kg")
    names = sorted((v[0] for v in rows.values()), key=len)
    return names[len(names) // 2] if names else ""


def plain(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prices", default=os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "app", "data"))
    ap.add_argument("--days", type=int, default=31)
    a = ap.parse_args()
    fotos = {}
    for fp in ("precios/fotos.json", "app-datos/fotos-app.json"):
        try:
            d = json.load(open(os.path.join(a.prices, fp), encoding="utf-8"))
            fotos.update({norm_ean(k): v for k, v in (d.get("fotos", d) if isinstance(d, dict) else {}).items() if isinstance(v, str) and v.startswith("https://")})
        except (OSError, ValueError):
            pass
    both = sorted(set(f[:10] for f in os.listdir(os.path.join(a.prices, "data")) if f.endswith(".csv.gz"))
                  & set(f[:10] for f in os.listdir(os.path.join(a.prices, "data-extra")) if f.endswith(".csv.gz")))
    days = both[-a.days:]
    today = days[-1]
    hist = {d: load_day(a.prices, d) for d in days}
    T = hist[today]
    os.makedirs(os.path.join(a.out, "p"), exist_ok=True)
    index, shards = [], defaultdict(dict)
    for ean, rows in T.items():
        name, brand = best_name(rows), max((v[1] for v in rows.values()), key=len)
        cheap_shop = min(rows, key=lambda s: rows[s][3])
        cat = category(rows)
        index.append([ean, name, brand, cat, round(rows[cheap_shop][3]), SHOPS.index(cheap_shop), len(rows)])
        spark = []
        for d in days:
            dd = hist[d].get(ean)
            spark.append(round(min(v[3] for v in dd.values())) if dd else 0)
        first = next((hist[d][ean] for d in days if ean in hist[d]), rows)
        shards[ean[-2:]][ean] = {
            "s": {SHOPS.index(s): [round(v[3]), round(v[4])] for s, v in rows.items()},
            "h": spark,
            "m": [round(statistics.median(v[4] for v in first.values())), round(statistics.median(v[4] for v in rows.values()))],
        }
        if ean in fotos:
            shards[ean[-2:]][ean]["f"] = fotos[ean]
    # photo in the list rows too: row[7] = "<host number><path>", hosts listed once in meta.json ("ph")
    hosts = []
    for r in index:
        u = fotos.get(r[0])
        m = re.match(r"https://([^/]+)(/.*)", u or "")
        if m:
            if m.group(1) not in hosts:
                hosts.append(m.group(1))
            r.append(f"{hosts.index(m.group(1))}{m.group(2)}")
    index.sort(key=lambda r: (-r[6], r[1]))
    idx = None  # La Canasta's regular-price index over the same window
    try:
        rows_i = {r["date"]: float(r["index_regular"]) for r in csv.DictReader(open(os.path.join(a.prices, "index", "daily.csv")))}
        a0 = next((rows_i[d] for d in days if d in rows_i), None)
        if a0 and today in rows_i:
            idx = round(rows_i[today] / a0 - 1, 4)
    except (OSError, KeyError, ValueError):
        pass
    json.dump({"date": today, "days": [days[0], today], "shops": SHOPS,
               "cats": [[c, n] for c, n, _ in CATS], "count": len(index), "idx_regular": idx, "ph": hosts},
              open(os.path.join(a.out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    json.dump(index, open(os.path.join(a.out, "index.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    for k, v in shards.items():
        json.dump(v, open(os.path.join(a.out, "p", f"{k}.json"), "w", encoding="utf-8"), separators=(",", ":"))
    print(f"{today}: {len(index)} products, {len(shards)} detail files, {sum(1 for r in index if r[0] in fotos)} with photo, history {days[0]}..{today}")


if __name__ == "__main__":
    main()
