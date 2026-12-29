# La Canasta: prices of more supermarkets, saved every day: Disco and Vea (Greater Buenos Aires, Cencosud
# like Jumbo), Toledo (Mar del Plata) and Cordiez (Cordoba). Same searches and same columns as
# scrape_supermarkets.py. Result: data-extra/YYYY-MM-DD.csv.gz.
# Collected since 11 Nov 2026 (until 30 Nov on the separate branch "datos-extra", copied here on 1 Dec 2026).
# From 1 Dec 2026 it runs inside the daily workflow, right after scrape_supermarkets.py, and Cordiez and Vea
# count in the index (precios_del_dia.py). Disco and Toledo are collected but not counted.
# From 5 Dec 2026 also Josimar (Greater Buenos Aires) and Modo Market (online supermarket), both with the
# same public catalog as the others (Ramon: "add everything we can, but reliable"). Collected, not counted yet:
# they can only enter the index (sumar_supermercados.py rules: same barcode, in stock 85% of days) once they
# have a full month of prices, so the earliest is the January 2027 report (January against December).
# Checked 4 Dec 2026 and NOT added: Hipermercado Libertad, La Anónima, Super Mami and Yaguar block automatic
# requests (403); La Coope, Átomo, Makro, Diarco, Maxiconsumo, Vital and La Gallega have no public catalog like this.
# From 22 Dec 2026 also Comodín (Jujuy and Salta, comodinencasa.com.ar), for the app's scanner only, not the index.
import csv, datetime, gzip, os, sys, time
from urllib.parse import quote
from zoneinfo import ZoneInfo
import requests
import importlib.util

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
SHOPS = {"Disco": "https://www.disco.com.ar", "Vea": "https://www.vea.com.ar",
         "Toledo": "https://www.toledodigital.com.ar", "Cordiez": "https://www.cordiez.com.ar",
         "Josimar": "https://www.josimar.com.ar", "ModoMarket": "https://www.modomarket.com",
         "Comodin": "https://www.comodinencasa.com.ar"}
# the same search list as the daily collection (read from scrape_supermarkets.py without running it)
src = open("scrape_supermarkets.py", encoding="utf-8").read()
ns = {}
exec(src[src.index("SEARCHES = ["):src.index("COLUMNS = [")], ns)
TERMS = ns["SEARCHES"] + ns["EXTRA_SEARCHES"]
COLUMNS = ["date", "shop", "search", "sku_id", "ean", "name", "brand", "category",
           "unit", "unit_multiplier", "price", "list_price", "available", "basket_type", "extra"]
today = datetime.datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date().isoformat()
# --only Toledo: collect just that shop and ADD it to today's file, keeping every other shop's rows
# as they are (used by reintentar.yml when a shop was down or low at the daily run; only if it gets more rows than before).
ONLY = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
if ONLY:
    SHOPS = {ONLY: SHOPS[ONLY]}
rows = {}
for shop, base in SHOPS.items():
    before, fails = len(rows), 0
    for term in TERMS:
        try:
            d = requests.get(f"{base}/api/catalog_system/pub/products/search?ft={quote(term)}&_from=0&_to=49",
                             headers={"User-Agent": UA}, timeout=30).json()
        except Exception:
            d, fails = [], fails + 1
        for p in d if isinstance(d, list) else []:
            for it in p.get("items") or []:
                try:
                    o = it["sellers"][0]["commertialOffer"]
                except (KeyError, IndexError, TypeError):
                    continue
                k = (shop, it.get("itemId"))
                if k in rows:
                    continue
                rows[k] = {"date": today, "shop": shop, "search": term, "sku_id": it.get("itemId"), "ean": it.get("ean"),
                           "name": it.get("nameComplete") or p.get("productName"), "brand": p.get("brand"),
                           "category": (p.get("categories") or [""])[0], "unit": it.get("measurementUnit"),
                           "unit_multiplier": it.get("unitMultiplier"), "price": o.get("Price"),
                           "list_price": o.get("ListPrice"), "available": o.get("IsAvailable"), "basket_type": "", "extra": ""}
        time.sleep(1)
    print(f"{shop}: {len(rows) - before} prices ({fails} searches failed)")
os.makedirs("data-extra", exist_ok=True)
out = f"data-extra/{today}.csv.gz"
if ONLY:
    if not rows:
        sys.exit(f"{ONLY}: still no prices, today's file left as it was")
    keep = []
    if os.path.exists(out):
        with gzip.open(out, "rt", newline="", encoding="utf-8") as f:
            allr = list(csv.DictReader(f))
        keep = [r for r in allr if r["shop"] != ONLY]
        if len(rows) <= len(allr) - len(keep):
            sys.exit(f"{ONLY}: {len(rows)} prices now, not more than the {len(allr) - len(keep)} already saved; left as it was")
    with gzip.open(out + ".tmp", "wt", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS); w.writeheader(); w.writerows(keep); w.writerows(rows.values())
    os.replace(out + ".tmp", out)
    print("added", len(rows), ONLY, "prices to", out, "kept", len(keep), "rows of the other shops")
else:
    with gzip.open(out, "wt", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS); w.writeheader(); w.writerows(rows.values())
    print("saved", len(rows), "prices for", today)
