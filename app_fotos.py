"""Finds the store's own photo of the products in the La Canasta app (lacanastaindex.com/app), a few thousand a day.

Writes app-datos/fotos-app.json: {"fotos": {ean: photo address}, "sin": {ean: date last tried}}.
The app loads each photo straight from the store's own address (nothing is copied onto the site), the same way
the price pages do with precios/fotos.json. Products sold in more supermarkets go first. A barcode with no photo
is tried again after 14 days. Stops after --minutes (default 9) so the daily run stays short. --workers sets how many lookups run at once (default 4).
Run: python app_fotos.py
"""
import csv, gzip, json, os, re, sys, time, glob
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "app-datos", "fotos-app.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
SHOPS = {"Carrefour": "https://www.carrefour.com.ar", "Dia": "https://diaonline.supermercadosdia.com.ar",
         "ChangoMas": "https://www.masonline.com.ar", "Jumbo": "https://www.jumbo.com.ar",
         "Vea": "https://www.vea.com.ar", "Disco": "https://www.disco.com.ar"}
ORDER = ["Carrefour", "Dia", "Jumbo", "ChangoMas", "Disco", "Vea"]


def norm(x):
    try:
        return str(int(float(x)))
    except (TypeError, ValueError):
        return ""


def today_rows():
    """{ean: [(shop, sku_id), ...]} from the latest day's price files."""
    day = sorted(os.path.basename(p)[:10] for p in glob.glob(os.path.join(ROOT, "data", "*.csv.gz")))[-1]
    out = {}
    for sub in ("data", "data-extra"):
        p = os.path.join(ROOT, sub, f"{day}.csv.gz")
        if not os.path.exists(p):
            continue
        for r in csv.DictReader(gzip.open(p, "rt", encoding="utf-8")):
            e = norm(r.get("ean"))
            if r.get("available") != "True" or r["shop"] not in SHOPS or len(e) < 8 or (len(e) == 13 and e.startswith("2")):
                continue
            out.setdefault(e, set()).add((r["shop"], r["sku_id"]))
    return {e: sorted(v, key=lambda x: ORDER.index(x[0])) for e, v in out.items()}


def find(skus):
    for shop, sku in skus:
        try:
            j = requests.get(f"{SHOPS[shop]}/api/catalog_system/pub/products/search?fq=skuId:{sku}",
                             headers={"User-Agent": UA}, timeout=20).json()
            url = next(i["images"][0]["imageUrl"] for p in j for i in p["items"] if str(i["itemId"]) == str(sku) and i.get("images"))
            return re.sub(r"/arquivos/ids/(\d+)(-\d+-\d+)?/", r"/arquivos/ids/\1-200-200/", url).replace("http://", "https://")
        except Exception:
            continue
        finally:
            time.sleep(0.3)
    return None


def main():
    minutes = float(sys.argv[sys.argv.index("--minutes") + 1]) if "--minutes" in sys.argv else 9
    workers = int(sys.argv[sys.argv.index("--workers") + 1]) if "--workers" in sys.argv else 4
    stop = time.time() + minutes * 60
    try:
        db = json.load(open(OUT, encoding="utf-8"))
    except (OSError, ValueError):
        db = {}
    fotos, sin = db.get("fotos", {}), db.get("sin", {})
    try:  # photos the price pages already found
        for k, v in json.load(open(os.path.join(ROOT, "precios", "fotos.json"), encoding="utf-8")).items():
            fotos.setdefault(norm(k), v)
    except (OSError, ValueError):
        pass
    rows = today_rows()
    again = (date.today() - timedelta(days=14)).isoformat()
    todo = [e for e in sorted(rows, key=lambda e: -len(rows[e])) if e not in fotos and sin.get(e, "") < again]
    found = tried = 0

    def one(e):
        if time.time() > stop:
            return e, False
        return e, find(rows[e])

    with ThreadPoolExecutor(workers) as pool:
        for e, url in pool.map(one, todo):
            if url is False:
                continue
            tried += 1
            if url:
                fotos[e] = url
                sin.pop(e, None)
                found += 1
            else:
                sin[e] = date.today().isoformat()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump({"fotos": dict(sorted(fotos.items())), "sin": dict(sorted(sin.items()))}, open(OUT, "w", encoding="utf-8"),
              separators=(",", ":"))
    print(f"{len(todo)} barcodes without photo, {tried} tried, {found} found, {len(fotos)} with photo in total")


if __name__ == "__main__":
    main()
