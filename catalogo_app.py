"""Full online catalogue of supermarkets, for the app's scanner and its product photos. Not used by the index.
- Chains the app only knows online (not in Precios Claros): their prices in the provinces where they have branches.
- Chains that are also in Precios Claros (Carrefour, Día, Jumbo, Vea, Disco, ChangoMás): only products their
  branches didn't report, in the provinces where they have branches, marked "precio online"; and photos.

The daily price collection only searches about 200 words per chain. This walks every category of each store
instead, so every product with a barcode is found. Same public catalogue the stores' own websites use (VTEX).

Writes /tmp/app-catalogo/catalogo.json.gz (published on the branch "app-catalogo", only the latest day):
  {"date": ..., "shops": {shop: {"provinces": [...] or null, "products": {barcode: [shelf price, name, brand, photo]}}}}
  provinces null: wherever the chain has branches in Precios Claros.
sepa_app.py adds these prices to the app's prices by province, in the provinces where each chain has branches.
Run: python catalogo_app.py --out /tmp/app-catalogo
"""
import datetime, gzip, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo
import requests

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
# shop: (website, provinces where it has branches)
SHOPS = {
    "Cordiez": ("https://www.cordiez.com.ar", ["AR-X"]),
    "Josimar": ("https://www.josimar.com.ar", ["AR-C", "AR-B"]),
    "ModoMarket": ("https://www.modomarket.com", ["AR-C", "AR-B"]),
    "Comodin": ("https://www.comodinencasa.com.ar", ["AR-Y", "AR-A"]),
    "Toledo": ("https://www.toledodigital.com.ar", ["AR-B"]),
    "Carrefour": ("https://www.carrefour.com.ar", None),
    "Dia": ("https://diaonline.supermercadosdia.com.ar", None),
    "Jumbo": ("https://www.jumbo.com.ar", None),
    "Vea": ("https://www.vea.com.ar", None),
    "Disco": ("https://www.disco.com.ar", None),
    "ChangoMas": ("https://www.masonline.com.ar", None),
}
MAX_MIN = 50  # minutes per store at most (Jumbo, Vea and Disco are slow)
PAGE, CAP = 50, 2500  # the store answers 50 products a time, and at most up to the 2,500th of one category


def get(url, tries=3):
    for k in range(tries):
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=40)
            if r.status_code in (200, 206):
                return r.json()
            if r.status_code in (429, 503):
                time.sleep(5 * (k + 1))
                continue
            return None
        except Exception:
            time.sleep(2 * (k + 1))
    return None


def leaves(tree, path=()):
    for c in tree or []:
        p = path + (c["id"],)
        kids = c.get("children") or []
        yield p, bool(kids)
        if kids:
            yield from leaves(kids, p)


def crawl(shop, base):
    tree = get(f"{base}/api/catalog_system/pub/category/tree/3") or []
    cats = [p for p, has_kids in leaves(tree) if not has_kids] or [(c["id"],) for c in tree]
    found, start = {}, time.time()

    def one_cat(path):
        out, frm = {}, 0
        while frm < CAP and time.time() - start < MAX_MIN * 60:
            d = get(f"{base}/api/catalog_system/pub/products/search?fq=C:/{'/'.join(map(str, path))}/&_from={frm}&_to={frm + PAGE - 1}")
            if not isinstance(d, list) or not d:
                break
            for p in d:
                for it in p.get("items", []):
                    e = (it.get("ean") or "").strip()
                    try:
                        e = str(int(e))
                    except ValueError:
                        continue
                    if len(e) < 8 or (len(e) == 13 and e.startswith("2")):
                        continue
                    try:
                        off = it["sellers"][0]["commertialOffer"]
                    except (KeyError, IndexError):
                        continue
                    price, lp = off.get("Price") or 0, off.get("ListPrice") or 0
                    if not off.get("IsAvailable", off.get("AvailableQuantity", 0) > 0) or price <= 0:
                        continue
                    shelf = lp if price <= lp <= price * 3 else price  # the shelf price, without the store's promotion
                    img = ""
                    if it.get("images"):
                        img = re.sub(r"/arquivos/ids/(\d+)(-\d+-\d+)?/", r"/arquivos/ids/\1-200-200/", it["images"][0].get("imageUrl", "")).replace("http://", "https://")
                    out[e] = [round(shelf, 2), p.get("productName", ""), p.get("brand", ""), img]
            if len(d) < PAGE:
                break
            frm += PAGE
            time.sleep(0.2)
        return out

    with ThreadPoolExecutor(3) as pool:
        for part in pool.map(one_cat, cats):
            found.update(part)
    print(f"{shop}: {len(cats)} categories, {len(found)} products with barcode, {round(time.time() - start)} s")
    return found


def main():
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "/tmp/app-catalogo"
    os.makedirs(out, exist_ok=True)
    day = datetime.datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date().isoformat()
    res = {"date": day, "shops": {}}
    def one(item):
        shop, (base, provs) = item
        try:
            return shop, provs, crawl(shop, base)
        except Exception as e:
            print(shop, "failed:", str(e)[:150])
            return shop, provs, {}

    with ThreadPoolExecutor(4) as pool:  # different stores at the same time, each one at its own pace
        for shop, provs, prods in pool.map(one, SHOPS.items()):
            if prods:
                res["shops"][shop] = {"provinces": provs, "products": prods}
    with gzip.open(os.path.join(out, "catalogo.json.gz"), "wt", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, separators=(",", ":"))
    print("total", sum(len(v["products"]) for v in res["shops"].values()))


if __name__ == "__main__":
    main()
