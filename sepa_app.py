"""Prices in every province for the La Canasta app (lacanastaindex.com/app), from the government's Precios Claros
(SEPA) file: every branch of the big chains reports its shelf prices every day (Resolución 12/2016).

What it does, once a day:
1. Downloads the newest SEPA file (datos.produccion.gob.ar, about 320 MB).
2. For each province, chain and barcode: the typical shelf price (median of that chain's branches in the
   province) and how many branches have it.
3. Checks each chain we also collect online (Día, Carrefour, Jumbo, Vea, Disco, ChangoMás, Toledo) against our
   own prices of the same day. A chain whose prices don't match is left out that day.
4. Drops a price that is more than 3 times above or below the same product's price everywhere else
   (a wrong unit or a typo).
Wholesalers (the separate "mayoristas" file) and pharmacies are included, marked as such. Petrol station shops and chains
whose data stopped updating are left out.

Writes:
  --out folder (the app's data, published on the branch "app-sepa", only the latest day):
    meta.json            date, chains, provinces (branches, chains, towns)
    p/<prov>/<nn>.json   {barcode: [[chain, price, branches], ...]} cheapest first, nn = last 2 digits
    n/<nn>.json          {barcode: [name, brand, photo?]} for products that aren't in the app's online list
    s.json               [[barcode, name, brand], ...] the same products, for searching by name
    control.json         the chain check of step 3
  data-sepa/<date>.csv.gz  (in the main repo, kept every day) the same prices for the index basket's barcodes,
                           saved to study adding these chains to the index.
Run: python sepa_app.py --out /tmp/app-sepa
"""
import csv, glob, gzip, io, json, math, os, re, shutil, statistics, sys, time, zipfile, zlib
from collections import defaultdict
import duckdb, requests

ROOT = os.path.dirname(os.path.abspath(__file__))
API = "https://datos.produccion.gob.ar/api/3/action/package_show?id=sepa-precios"
API_MAY = "https://datos.produccion.gob.ar/api/3/action/package_show?id=precios-claros-sepa-mayoristas"
UA = {"User-Agent": "Mozilla/5.0 (La Canasta; lacanastaindex.com)"}
WORK = "/tmp/sepa"

PROV = {"AR-A": "Salta", "AR-B": "Buenos Aires", "AR-C": "CABA", "AR-D": "San Luis", "AR-E": "Entre Ríos",
        "AR-F": "La Rioja", "AR-G": "Santiago del Estero", "AR-H": "Chaco", "AR-J": "San Juan", "AR-K": "Catamarca",
        "AR-L": "La Pampa", "AR-M": "Mendoza", "AR-N": "Misiones", "AR-P": "Formosa", "AR-Q": "Neuquén",
        "AR-R": "Río Negro", "AR-S": "Santa Fe", "AR-T": "Tucumán", "AR-U": "Chubut", "AR-V": "Tierra del Fuego",
        "AR-W": "Corrientes", "AR-X": "Córdoba", "AR-Y": "Jujuy", "AR-Z": "Santa Cruz"}
PROV_TEXT = {re.sub(r"[^a-z]", "", v.lower().replace("í", "i").replace("é", "e").replace("ó", "o").replace("ú", "u")): k
             for k, v in PROV.items()}
PROV_TEXT.update({"capitalfederal": "AR-C", "ciudadautonomadebuenosaires": "AR-C", "caba": "AR-C"})

# SEPA chain name -> (name in the app, online shop it matches for card discounts and the check, or None)
CHAINS = [
    (r"^supermercados dia", "Día", "Dia"),
    (r"^express$", "Carrefour Express", "Carrefour"),
    (r"^market$", "Carrefour Market", "Carrefour"),
    (r"^hipermercado carrefour", "Carrefour Hiper", "Carrefour"),
    (r"^maxi$", "Carrefour Maxi", "Carrefour"),
    (r"^la anonima", "La Anónima", None),
    (r"^cooperativa obrera", "Cooperativa Obrera", None),
    (r"^vea$", "Vea", "Vea"),
    (r"^disco$", "Disco", "Disco"),
    (r"^jumbo$", "Jumbo", "Jumbo"),
    (r"changomas", "ChangoMás", "ChangoMas"),
    (r"^toledo", "Toledo", "Toledo"),
    (r"^supermercados comodin", "Comodín", None),
    (r"^maxi comodin", "Maxi Comodín", None),
    (r"^mariano max", "Mariano Max", None),
    (r"^california", "California", None),
    (r"^topsy", "Topsy", None),
    (r"^bomba", "Bomba", None),
    (r"^farmacity", "Farmacity (farmacia)", None),
    (r"^simplicity", "Simplicity (perfumería)", None),
    (r"^axion", "Axion (estación de servicio)", None),
    (r"^deheza", "Deheza (estación de servicio)", None),
    (r"^estacion lima", "Estación Lima (estación de servicio)", None),
]
# "Armá tu compra" in the app: everyday products, each with the size people usually buy.
# (id, name in the app, size shown, unit, size in that unit, what the product name starts with, what it must not have)
COMPRA = [
    ("leche", "Leche entera", "1 litro", "l", 1, r"^leche .*entera|^leche entera", r"polvo|chocolat|condens|deslact|vegetal|almendra|coco|avena|soja|cafe|frutilla|vainilla|infantil|crecimiento|cero lactosa|sin lactosa"),
    ("pan", "Pan lactal", "500 g", "kg", 0.5, r"^pan .*lactal|^pan de molde", r"rallado|hamburg|pancho|sin tacc|integral|salvado|semilla|multicereal|keto"),
    ("arroz", "Arroz", "1 kg", "kg", 1, r"^arroz\b", r"integral|yamani|galleta|listo|con |risotto|preparad|basmati|jazmin|harina|inflado|azucar|leche|sushi"),
    ("fideos", "Fideos secos", "500 g", "kg", 0.5, r"^fideos?\b", r"arroz|sin tacc|integral|huevo|instant|sopa|ramen|lasa|noqui|ravio|fresco|rellen|legumbre"),
    ("aceite", "Aceite de girasol", "1,5 litros", "l", 1.5, r"^aceite .*girasol", r"oliva|mezcla|aerosol|spray|maiz|canola|soja|alto oleico"),
    ("yerba", "Yerba mate", "1 kg", "kg", 1, r"^yerba\b", r"compuesta|con |saboriz|sabor|hierbas|cocido|saquito|organica|frutos|naranja|limon|menta|cedron|boldo|citrus|pomelo"),
    ("azucar", "Azúcar", "1 kg", "kg", 1, r"^azucar\b", r"impalpable|mascabo|organica|light|edulcor|negra|rubia|morena|integral|vainill"),
    ("harina", "Harina de trigo", "1 kg", "kg", 1, r"^harina .*(000|0000|trigo)", r"leudante|integral|maiz|arroz|garbanzo|almendra|sin tacc|pizza|preparad|avena"),
    ("huevos", "Huevos", "12 unidades", "un", 12, r"^huevos?\b", r"pascua|chocolate|codorniz|liquid|polvo|kinder"),
    ("cafe", "Café instantáneo", "170 g", "kg", 0.17, r"^cafe .*instantaneo", r"capsula|cappucc|con leche|crema|descafe|saquito"),
    ("gaseosa", "Gaseosa cola", "2,25 litros", "l", 2.25, r"^gaseosa .*cola|^coca[ -]?cola", r"zero|light|diet|sin azucar|menos azucar|lata|cherry|vainilla|limon|lima|naranja|pomelo|manzana|tonica|guarana|uva"),
    ("agua", "Agua mineral", "2 litros", "l", 2, r"^agua .*(mineral|sin gas|de mesa)", r"con gas|saboriz|sabor|\bsab\b|naranja|pomelo|limon|manzana|durazno|pera|frutilla|tonica|lavandina|oxigenada|destilada|desmineraliz|bateri|quim-bat|micelar|colonia|perfume|bidon|gasificada"),
    ("dulce", "Dulce de leche", "400 g", "kg", 0.4, r"^dulce de leche", r"repostero|alfajor|galletita|helado|light|sin azucar|cabra|reducid"),
    ("manteca", "Manteca", "200 g", "kg", 0.2, r"^manteca\b", r"cacao|mani|light|untable|karite"),
    ("yogur", "Yogur bebible", "1 litro", "l", 1, r"^yogur.*bebible", r"griego|proteina|kefir|descremad"),
    ("mayonesa", "Mayonesa", "500 g", "kg", 0.5, r"^mayonesa\b", r"light|vegana|oliva|ajo|sabor|lima"),
    ("pure", "Puré de tomate", "520 g", "kg", 0.52, r"^pure de tomate|^pure tomate", r"saboriz|albahaca"),
    ("atun", "Atún", "170 g", "kg", 0.17, r"^atun\b", r"saboriz|ensalada|pate|light"),
    ("sal", "Sal fina", "500 g", "kg", 0.5, r"^sal fina|^sal de mesa|^sal\b.*fina", r"parrillera|gruesa|light|baja|marina|rosada|himalaya|apio|ajo|condiment"),
    ("polenta", "Polenta", "500 g", "kg", 0.5, r"^polenta\b", r"frita|lista|con queso|queso|espinaca|crema|calabaza|verdura"),
    ("galletitas", "Galletitas de agua", "300 g", "kg", 0.3, r"^galletitas? .*(agua|crackers?)", r"dulce|rellen|chocolate|sin sal|arroz"),
    ("mermelada", "Mermelada", "454 g", "kg", 0.454, r"^mermelada\b", r"light|diet|sin azucar|reducid"),
    ("vino", "Vino tinto", "750 ml", "l", 0.75, r"^vino .*tinto", r"espumante|caja|tetra|bag in box|blanco|rosado|cocinar"),
    ("cerveza", "Cerveza", "1 litro", "l", 1, r"^cerveza\b", r"sin alcohol|bajo cero|lata|0,0|0\.0"),
    ("detergente", "Detergente", "750 ml", "l", 0.75, r"^detergente\b", r"maquina|repuesto|polvo|ropa|pisos|pastilla|baja esp|lavarropa"),
    ("lavandina", "Lavandina", "1 litro", "l", 1, r"^lavandina\b", r"gel|ropa color|aerosol|pastilla"),
    ("jabonropa", "Jabón en polvo", "800 g", "kg", 0.8, r"^jabon en polvo", r"mano|bebe|tocador"),
    ("shampoo", "Shampoo", "400 ml", "l", 0.4, r"^shampoo\b", r"perro|gato|mascota|seco|bebe|repuesto|sachet|kids|nino|2 en 1"),
    ("pasta", "Pasta dental", "90 g", "kg", 0.09, r"^(pasta|crema) dental", r"cepillo|enjuague|kit|nino|infantil|kids"),
]
UNITS = {"g": ("kg", 0.001), "gr": ("kg", 0.001), "grs": ("kg", 0.001), "grm": ("kg", 0.001), "kg": ("kg", 1), "kgr": ("kg", 1),
         "l": ("l", 1), "lt": ("l", 1), "lts": ("l", 1), "ltr": ("l", 1), "litro": ("l", 1), "ml": ("l", 0.001), "cc": ("l", 0.001),
         "cm3": ("l", 0.001), "mililitro": ("l", 0.001), "un": ("un", 1), "u": ("un", 1), "uni": ("un", 1), "unidad": ("un", 1), "unidades": ("un", 1)}


def size_of(qty, unit, name):
    """(amount, unit) of one package: from the file's own fields, else from the product's name."""
    u = UNITS.get(plain(unit).replace(".", ""))
    try:
        q = float(str(qty).replace(",", "."))
    except (TypeError, ValueError):
        q = 0
    if u and q > 0:
        return q * u[1], u[0]
    m = re.findall(r"(\d+(?:[.,]\d+)?)\s*(kg|kgr|grs|gr|g|lts|lt|l|ml|cc|un|u)\b", plain(name))
    if m:
        n, un = m[-1]
        u = UNITS.get(un)
        if u:
            return float(n.replace(",", ".")) * u[1], u[0]
    if re.search(r"\bdocena\b", plain(name)):
        return 12, "un"
    return None


# data stopped updating (Unicoop: last update June 2025)
SKIP = r"unicoop"
APP_NAMES = {"Cordiez": "Cordiez", "Josimar": "Josimar", "ModoMarket": "Modo Market", "Comodin": "Comodín", "Toledo": "Toledo",
             "Carrefour": "Carrefour", "Dia": "Día", "Jumbo": "Jumbo", "Vea": "Vea", "Disco": "Disco", "ChangoMas": "ChangoMás"}


def plain(s):
    s = (s or "").strip().lower()
    for a, b in zip("áéíóúüñ", "aeiouun"):
        s = s.replace(a, b)
    return s


def chain_of(name, kind="r"):
    p = plain(name)
    if not p or re.search(SKIP, p):
        return None
    if kind == "m":  # wholesalers (Precios Claros mayoristas): every one, marked as such
        return nice(name) + " (mayorista)", None
    for rx, app, shop in CHAINS:
        if re.search(rx, p):
            return app, shop
    return None


def nice(s):
    words = (s or "").strip().split()
    out = []
    for w in words:
        lw = w.lower()
        out.append(lw if out and len(lw) <= 2 and not any(c.isdigit() for c in lw) else lw[:1].upper() + lw[1:])
    return " ".join(out)


def read_small(path):
    raw = open(path, encoding="utf-8-sig", errors="replace").read().splitlines()
    return list(csv.DictReader([l for l in raw if l.count("|") >= 2], delimiter="|"))


# the file of each weekday always has the same address (if the catalogue page doesn't answer)
BY_DAY = "https://datos.produccion.gob.ar/dataset/6f47ec76-d1ce-4e34-a7e1-621fe9b1d0b5/resource/"
WEEKDAY_URL = [BY_DAY + "0a9069a9-06e8-4f98-874d-da5578693290/download/sepa_lunes.zip",
               BY_DAY + "9dc06241-cc83-44f4-8e25-c9b1636b8bc8/download/sepa_martes.zip",
               BY_DAY + "1e92cd42-4f94-4071-a165-62c4cb2ce23c/download/sepa_miercoles.zip",
               BY_DAY + "d076720f-a7f0-4af8-b1d6-1b99d5a90c14/download/sepa_jueves.zip",
               BY_DAY + "91bc072a-4726-44a1-85ec-4a8467aad27e/download/sepa_viernes.zip",
               BY_DAY + "b3c3da5d-213d-41e7-8d74-f23fda0a3c30/download/sepa_sabado.zip",
               BY_DAY + "f8e75128-515a-436e-bf8d-5c63a62f2005/download/sepa_domingo.zip"]


BY_DAY_MAY = "https://datos.produccion.gob.ar/dataset/e9ffbef0-c8a3-4d7d-9c50-ae55a2a8f98e/resource/"
WEEKDAY_URL_MAY = [BY_DAY_MAY + "14694559-88b5-4e4a-af83-a57527267828/download/sepa_lunes.zip",
                   BY_DAY_MAY + "92af1942-0135-45b4-a2da-e2c378156b8a/download/sepa_martes.zip",
                   BY_DAY_MAY + "b32aca87-3089-40b1-ac27-f1923edb2169/download/sepa_miercoles.zip",
                   BY_DAY_MAY + "28087a16-f71f-4b67-bddc-a64a988a4753/download/sepa_jueves.zip",
                   BY_DAY_MAY + "2cb1942b-418b-4450-b8aa-d110b52167d6/download/sepa_viernes.zip",
                   BY_DAY_MAY + "3b61177e-79cf-4aac-b298-5ff468763445/download/sepa_sabado.zip",
                   BY_DAY_MAY + "64feff09-3166-4cd6-a79d-86bf0629b1e5/download/sepa_domingo.zip"]


def newest_url(api=API, by_day=WEEKDAY_URL):
    for attempt in range(5):
        try:
            res = [(r.get("last_modified") or r.get("created") or "", r["url"])
                   for r in requests.get(api, headers=UA, timeout=60).json()["result"]["resources"] if r["url"].endswith(".zip")]
            res.sort(reverse=True)
            return res[0][1]
        except Exception as e:
            print("catalogue didn't answer, trying again:", str(e)[:120])
            time.sleep(30 * (attempt + 1))
    # today's file if it is out (after about 13:20 Argentina time), otherwise yesterday's
    now = time.gmtime(time.time() - 3 * 3600)
    wd = now.tm_wday if now.tm_hour >= 14 else (now.tm_wday - 1) % 7
    return by_day[wd]


def download(kind="r"):
    """kind r: supermarkets and other shops; m: wholesalers. Unpacks into WORK/<kind>/<n>/."""
    url = newest_url(API, WEEKDAY_URL) if kind == "r" else newest_url(API_MAY, WEEKDAY_URL_MAY)
    base = os.path.join(WORK, kind)
    shutil.rmtree(base, ignore_errors=True)
    os.makedirs(base)
    path = os.path.join(base, "sepa.zip")
    for attempt in range(5):
        try:
            with requests.get(url, headers=UA, timeout=(60, 900), stream=True) as r:
                r.raise_for_status()
                with open(path, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            break
        except Exception as e:
            print("download failed, trying again:", str(e)[:120])
            time.sleep(60 * (attempt + 1))
    print("downloaded", url, round(os.path.getsize(path) / 1e6), "MB")
    n = 0

    def unpack(z):
        nonlocal n
        for name in z.namelist():
            if name.lower().endswith(".zip"):
                unpack(zipfile.ZipFile(io.BytesIO(z.read(name))))
        files = {x.split("/")[-1].lower(): x for x in z.namelist()}
        if {"comercio.csv", "sucursales.csv", "productos.csv"} <= set(files):
            n += 1
            d = os.path.join(base, str(n))
            os.makedirs(d)
            for k in ("comercio.csv", "sucursales.csv", "productos.csv"):
                with z.open(files[k]) as src, open(os.path.join(d, k), "wb") as dst:
                    shutil.copyfileobj(src, dst)

    unpack(zipfile.ZipFile(path))
    os.remove(path)
    return n


def main():
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "/tmp/app-sepa"
    if "--local" in sys.argv:  # for testing: an already unpacked folder
        global WORK
        WORK = sys.argv[sys.argv.index("--local") + 1]
    else:
        shutil.rmtree(WORK, ignore_errors=True)
        print(download("r"), "files of shops")
        try:
            print(download("m"), "files of wholesalers")
        except Exception as e:  # the wholesalers' file is extra: without it the day still goes out
            print("wholesalers' file not available today:", str(e)[:150])
    # branches
    branches = []  # (dir, id_comercio, id_bandera, id_sucursal, chain index, prov, town, lat, lon)
    chains, chain_idx, dates = [], {}, []
    for d in sorted(glob.glob(os.path.join(WORK, "*", "*/"))):
        kind = os.path.basename(os.path.dirname(os.path.dirname(d)))
        com = read_small(os.path.join(d, "comercio.csv"))
        names = {(c["id_comercio"], c["id_bandera"]): c.get("comercio_bandera_nombre", "") for c in com}
        for c in com:
            m = re.search(r"\d{4}-\d{2}-\d{2}", c.get("comercio_ultima_actualizacion") or "")
            if m and kind == "r":
                dates.append(m.group(0))
        for s in read_small(os.path.join(d, "sucursales.csv")):
            ch = chain_of(names.get((s.get("id_comercio"), s.get("id_bandera")), ""), kind)
            if not ch:
                continue
            if ch[0] not in chain_idx:
                chain_idx[ch[0]] = len(chains)
                chains.append({"name": ch[0], "shop": ch[1]})
            p = (s.get("sucursales_provincia") or "").strip()
            if p not in PROV:
                p = PROV_TEXT.get(re.sub(r"[^a-z]", "", plain(p)), "")
            try:
                lat, lon = float(s.get("sucursales_latitud")), float(s.get("sucursales_longitud"))
                if not (-56 < lat < -21 and -74 < lon < -53):
                    lat = lon = None
            except (TypeError, ValueError):
                lat = lon = None
            branches.append([d, s["id_comercio"], s["id_bandera"], s["id_sucursal"], chain_idx[ch[0]], p,
                             nice(s.get("sucursales_localidad")), lat, lon])
    # branches without a province: the province of the nearest branch that has one
    known = [b for b in branches if b[5] and b[7] is not None]
    for b in branches:
        if not b[5] and b[7] is not None and known:
            near = min(known, key=lambda k: (k[7] - b[7]) ** 2 + ((k[8] - b[8]) * math.cos(math.radians(b[7]))) ** 2)
            b[5] = near[5]
    # still none (no coordinates): the province of other branches in a town of the same name
    town_prov = defaultdict(lambda: defaultdict(int))
    for b in branches:
        if b[5] and b[6]:
            town_prov[plain(b[6])][b[5]] += 1
    for b in branches:
        if not b[5] and b[6] and plain(b[6]) in town_prov:
            t = town_prov[plain(b[6])]
            b[5] = max(t, key=t.get)
    lost = [b for b in branches if not b[5]]
    if lost:
        print(len(lost), "branches with no province, left out:", sorted({(chains[b[4]]["name"], b[6]) for b in lost})[:20])
    branches = [b for b in branches if b[5]]
    print(len(branches), "branches in", len({b[5] for b in branches}), "provinces,", len(chains), "chains")
    # the day of the data: the most common update date of the chains that updated recently
    day = max(set(dates), key=dates.count) if dates else time.strftime("%Y-%m-%d")

    db = duckdb.connect()
    db.execute("SET preserve_insertion_order=false")
    online_provs = {}  # chain index -> provinces, for chains known only from their website
    photos = {}  # barcode -> the store's own photo, from the full catalogues
    db.execute("CREATE TABLE br (dir VARCHAR, c VARCHAR, b VARCHAR, s VARCHAR, ch INTEGER, prov VARCHAR)")
    db.executemany("INSERT INTO br VALUES (?,?,?,?,?,?)", [b[:6] for b in branches])
    cols = ["id_comercio", "id_bandera", "id_sucursal", "id_producto", "productos_ean", "productos_descripcion",
            "productos_cantidad_presentacion", "productos_unidad_medida_presentacion", "productos_marca",
            "productos_precio_lista", "productos_precio_referencia", "productos_cantidad_referencia",
            "productos_unidad_medida_referencia", "productos_precio_unitario_promo1", "productos_leyenda_promo1",
            "productos_precio_unitario_promo2", "productos_leyenda_promo2"]
    files = sorted(glob.glob(os.path.join(WORK, "*", "*", "productos.csv")))
    db.execute(f"""CREATE TABLE raw AS
      SELECT regexp_replace(filename, '[^/]*$', '') AS dir, id_comercio AS c, id_bandera AS b, id_sucursal AS s,
             CAST(TRY_CAST(id_producto AS HUGEINT) AS VARCHAR) AS ean, productos_descripcion AS name, productos_marca AS brand,
             TRY_CAST(productos_precio_lista AS DOUBLE) AS price,
             productos_cantidad_presentacion AS pq, productos_unidad_medida_presentacion AS pu
      FROM read_csv({files!r}, delim='|', header=true, all_varchar=true, ignore_errors=true,
                    null_padding=true, filename=true, auto_detect=false,
                    columns={{{", ".join(f"'{c}': 'VARCHAR'" for c in cols)}}})""")
    print("rows", db.execute("SELECT count(*) FROM raw").fetchone()[0])
    db.execute("""CREATE TABLE pr AS
      SELECT r.ean, br.prov, br.ch, median(r.price) AS price, count(*) AS n
      FROM raw r JOIN br ON r.dir = br.dir AND r.c = br.c AND r.b = br.b AND r.s = br.s
      WHERE r.price > 0 AND r.price < 50000000 AND length(r.ean) >= 8
            AND NOT (length(r.ean) = 13 AND r.ean LIKE '2%')
      GROUP BY 1, 2, 3""")
    # full online catalogues of chains the government file doesn't have (catalogo_app.py): their price in the
    # provinces where they have branches, for products the chain didn't already report there
    cat_path = sys.argv[sys.argv.index("--catalogo") + 1] if "--catalogo" in sys.argv else ""
    try:
        cat = json.load(gzip.open(cat_path, "rt", encoding="utf-8")) if cat_path and os.path.getsize(cat_path) > 0 else {}
    except (OSError, ValueError) as e:
        print("no full catalogue today:", str(e)[:100])
        cat = {}
    if cat:
        added = 0
        shop_provs = defaultdict(set)  # online shop -> provinces where Precios Claros has its branches
        for b in branches:
            if chains[b[4]]["shop"]:
                shop_provs[chains[b[4]]["shop"]].add(b[5])
        for shop, v in cat.get("shops", {}).items():
            provinces = v["provinces"] if v.get("provinces") else sorted(shop_provs.get(shop, ()))
            same = [i for i, c in enumerate(chains) if c["shop"] == shop]
            name = APP_NAMES.get(shop, shop)
            if name not in chain_idx:
                chain_idx[name] = len(chains)
                chains.append({"name": name, "shop": shop})
            ci = chain_idx[name]
            same = sorted(set(same) | {ci})
            rows = [(e, p[0]) for e, p in v["products"].items() if p[0] and p[0] > 0]
            for prov in provinces:
                # only products none of this chain's branches (any format) reported in the province
                have = {r[0] for r in db.execute(f"SELECT ean FROM pr WHERE prov = ? AND ch IN ({','.join(map(str, same))})", [prov]).fetchall()}
                new = [(e, prov, ci, price, 0) for e, price in rows if e not in have]
                if new:
                    db.executemany("INSERT INTO pr VALUES (?,?,?,?,?)", new)
                    added += len(new)
            # names of products that only the catalogue has
            db.executemany("INSERT INTO raw (ean, name, brand, price) VALUES (?,?,?,?)",
                           [(e, p[1], p[2], p[0]) for e, p in v["products"].items()])
            for e, p in v["products"].items():
                if len(p) > 3 and p[3] and e not in photos:
                    photos[e] = p[3]
            if v.get("provinces"):
                online_provs[ci] = v["provinces"]
        print("full online catalogues:", added, "prices added", f"({cat.get('date')})")
    # a price far from the same product's price everywhere else is a wrong unit or a typo
    db.execute("""CREATE TABLE nat AS SELECT ean, median(price) AS m FROM pr GROUP BY 1""")
    db.execute("""DELETE FROM pr USING nat WHERE pr.ean = nat.ean AND (pr.price > 3 * nat.m OR pr.price < nat.m / 3)""")

    # check against our own online prices of the same chains
    online = defaultdict(dict)
    ours = sorted(glob.glob(os.path.join(ROOT, "data", "*.csv.gz")))[-1:]
    ours += [p for p in glob.glob(os.path.join(ROOT, "data-extra", "*.csv.gz")) if os.path.basename(p) == os.path.basename(ours[0])]
    for p in ours:
        for r in csv.DictReader(gzip.open(p, "rt", encoding="utf-8")):
            try:
                e = str(int(float(r["ean"])))
                v = float(r["price"])
            except (TypeError, ValueError):
                continue
            if r.get("available") == "True" and v > 0:
                try:
                    lp = float(r.get("list_price") or 0)
                except ValueError:
                    lp = 0
                # shelf price: the list price when it is believable (Jumbo, Vea and Disco list prices are not)
                shelf = lp if r["shop"] not in ("Jumbo", "Vea", "Disco") and v <= lp <= v * 3 else v
                online[r["shop"]][e] = shelf
    control, drop = {}, set()
    for i, c in enumerate(chains):
        if not c["shop"] or c["shop"] not in online:
            continue
        rows = db.execute("SELECT ean, median(price) FROM pr WHERE ch = ? GROUP BY 1", [i]).fetchall()
        ratios = [p / online[c["shop"]][e] for e, p in rows if e in online[c["shop"]]]
        if not ratios:
            continue
        med = statistics.median(ratios)
        near = sum(1 for x in ratios if 0.85 <= x <= 1.18) / len(ratios)
        ok = len(ratios) >= 30 and 0.85 <= med <= 1.2 and near >= 0.5
        control[c["name"]] = {"shared_products": len(ratios), "median_ratio": round(med, 3), "within_15pct": round(near, 3), "used": ok}
        if not ok and len(ratios) >= 30:
            drop.add(i)
    if drop:
        db.execute(f"DELETE FROM pr WHERE ch IN ({','.join(map(str, drop))})")
    print("check against our online prices:", json.dumps(control, ensure_ascii=False))

    # app files
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(os.path.join(out, "n"))
    compra_files(db, out, chains)
    shards = defaultdict(lambda: defaultdict(list))
    for ean, prov, ch, price, n in db.execute("SELECT ean, prov, ch, price, n FROM pr ORDER BY price").fetchall():
        shards[(prov, ean[-2:])][ean].append([ch, round(price), n])
    for (prov, nn), d in shards.items():
        os.makedirs(os.path.join(out, "p", prov), exist_ok=True)
        json.dump(d, open(os.path.join(out, "p", prov, nn + ".json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    sizes, kn = {}, {}
    for ean, name, pq, pu in db.execute("SELECT ean, mode(name), mode(pq), mode(pu) FROM raw GROUP BY ean").fetchall():
        sz = size_of(pq, pu, name)
        if sz:
            sizes[ean], kn[ean] = sz, name
    kind_files(out, sizes, kn, db.execute("SELECT ean, prov, ch, price FROM pr").fetchall())
    in_app = set()
    try:
        in_app = {r[0] for r in json.load(open(os.path.join(ROOT, "app", "data", "index.json"), encoding="utf-8"))}
    except (OSError, ValueError):
        pass
    nm, search = defaultdict(dict), []
    for ean, name, brand, n in db.execute("""SELECT r.ean, mode(r.name), mode(r.brand), t.n FROM raw r
                                             JOIN (SELECT ean, sum(n) AS n FROM pr GROUP BY 1) t ON r.ean = t.ean
                                             GROUP BY r.ean, t.n ORDER BY t.n DESC""").fetchall():
        if ean not in in_app:
            b = nice(brand) if brand and plain(brand) not in ("sin marca", "") else ""
            nm[ean[-2:]][ean] = [nice(name), b] + ([photos[ean]] if ean in photos else [])
            search.append([ean, nice(name), b])
    # for searching by name: every product that is only in this file, most branches first
    json.dump(search, open(os.path.join(out, "s.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    for nn, d in nm.items():
        json.dump(d, open(os.path.join(out, "n", nn + ".json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    used = {r[0] for r in db.execute("SELECT DISTINCT ch FROM pr").fetchall()}
    provs = {}
    for code, name in PROV.items():
        bs = [b for b in branches if b[5] == code and b[4] in used]
        per = defaultdict(int)
        for b in bs:
            per[b[4]] += 1
        for ci, ps in online_provs.items():
            if code in ps and ci in used and not per.get(ci):
                per[ci] = 1
        if not per:
            continue
        towns = sorted({b[6] for b in bs if b[6]})
        provs[code] = {"name": name, "branches": sum(per.values()), "chains": {str(k): v for k, v in sorted(per.items(), key=lambda x: -x[1])}, "towns": towns}
    products = db.execute("SELECT count(DISTINCT ean) FROM pr").fetchone()[0]
    meta = {"date": day, "chains": chains, "prov": provs, "products": products,
            "compra": [[i[0], i[1], i[2]] for i in COMPRA],
            "source": "Precios Claros (SEPA), Secretaría de Comercio, precio de lista típico de las sucursales de cada cadena en la provincia"}
    json.dump(meta, open(os.path.join(out, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    json.dump({"date": day, "check": control, "dropped": [chains[i]["name"] for i in drop]},
              open(os.path.join(out, "control.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    # saved every day for the index: the basket's barcodes
    basket = {r["ean"] for r in csv.DictReader(open(os.path.join(ROOT, "basket.csv"), encoding="utf-8")) if r["ean"]}
    os.makedirs(os.path.join(ROOT, "data-sepa"), exist_ok=True)
    with gzip.open(os.path.join(ROOT, "data-sepa", f"{day}.csv.gz"), "wt", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["date", "chain", "province", "ean", "shelf_price_median", "branches"])
        for ean, prov, ch, price, n in db.execute("SELECT ean, prov, ch, price, n FROM pr ORDER BY ch, prov, ean").fetchall():
            if ean in basket:
                w.writerow([day, chains[ch]["name"], prov, ean, round(price, 2), n])
    print(f"{day}: {products} products, {sum(p['branches'] for p in provs.values())} branches in {len(provs)} provinces; "
          f"La Pampa: {provs.get('AR-L', {}).get('branches', 0)} branches")
    if "--local" not in sys.argv:
        shutil.rmtree(WORK, ignore_errors=True)



FLAVOURS = [("cola", r"\b(coca|pepsi|cola)\b"), ("lima", r"\b(lima|limon|7 ?up|sprite|seven)"), ("naranja", r"\b(naranja|mirinda|fanta|crush)"),
            ("pomelo", r"\bpomelo"), ("tonica", r"\btonica"), ("manzana", r"\bmanzana"), ("pera", r"\bpera\b"),
            ("frutilla", r"\bfrutilla"), ("durazno", r"\bdurazno"), ("anana", r"\banana\b"), ("multifruta", r"\b(multifruta|frutos rojos|tropical)"),
            ("chocolate", r"\b(chocolate|choco|cacao)"), ("vainilla", r"\bvainilla"), ("dulce", r"\bdulce de leche"),
            ("tinto", r"\b(tinto|malbec|cabernet|merlot|syrah|blend)"), ("blanco", r"\b(blanco|chardonnay|torrontes|sauvignon)"),
            ("rubia", r"\b(rubia|lager|golden)"), ("negra", r"\b(negra|stout|porter)"), ("roja", r"\b(roja|red|ipa)\b")]

def kind_files(out, sizes, names, prices):
    """For products added by hand in "Armá tu compra", so they can also be barato / medio / caro: products of the same
    kind (first word of the name: gaseosa, panales, jabon...) and about the same size (within a 25% step) form a group.
    k/<prov>/<nn>.json {group: {chain: [[price, barcode, amount, name] x3 (cheapest, middle, 80%), by price per unit]}}
    g/<nn>.json {barcode: [group, amount, nn of the k file]} (nn = last 2 digits of the barcode for g, a hash for k).
    sizes {ean: (amount, unit)}, names {ean: name}, prices: (ean, prov, chain, price)."""
    group = {}
    for ean, (q, u) in sizes.items():
        nm = plain(names.get(ean, ""))
        w = re.findall(r"[a-z]{3,}", nm)
        if q > 0 and w:
            # flavour and diet/regular, so a cola is compared with colas and a zero with zeros
            fl = next((f for f, rx in FLAVOURS if re.search(rx, nm)), "")
            light = "0" if re.search(r"\b(zero|light|diet|sin azucar|0%|descremad)", nm) else ""
            group[ean] = f"{w[0]}|{fl}{light}|{u}|{round(math.log(q) / math.log(1.25))}"
    per = defaultdict(lambda: defaultdict(list))
    for ean, prov, ch, price in prices:
        if ean in group and price > 0:
            per[(prov, group[ean])][ch].append((price / sizes[ean][0], round(price), ean, round(sizes[ean][0], 3)))
    shard = lambda g: "%02d" % (zlib.crc32(g.encode()) % 100)
    files, used = defaultdict(dict), set()
    for (prov, g), chs in per.items():
        if len({x[2] for lst in chs.values() for x in lst}) < 2:
            continue  # only one product of this kind: nothing to choose between
        d = {}
        for ch, lst in chs.items():
            lst.sort()
            pick = lambda f: lst[min(len(lst) - 1, int(round(f * (len(lst) - 1))))]
            d[str(ch)] = [[x[1], x[2], x[3], nice(names.get(x[2], ""))[:48]] for x in (lst[0], pick(0.5), pick(0.8))]
        files[(prov, shard(g))][g] = d
        used.add(g)
    for (prov, nn), d in files.items():
        os.makedirs(os.path.join(out, "k", prov), exist_ok=True)
        json.dump(d, open(os.path.join(out, "k", prov, nn + ".json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    gm = defaultdict(dict)
    for ean, g in group.items():
        if g in used:
            gm[ean[-2:]][ean] = [g, round(sizes[ean][0], 3), shard(g)]
    os.makedirs(os.path.join(out, "g"), exist_ok=True)
    for nn, d in gm.items():
        json.dump(d, open(os.path.join(out, "g", nn + ".json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("kinds for added products:", len(used), "groups,", sum(len(d) for d in gm.values()), "products")

def compra_files(db, out, chains):
    """c/<prov>.json for "Armá tu compra": for each everyday product, in each chain of the province, three picks among
    that chain's own products of that kind, by price for the usual size: barato (the cheapest), medio (the middle
    one) and caro (one of the dearest, 80% of the way up). {item: {chain: [[price for the usual size, barcode, name], x3]}}"""
    os.makedirs(os.path.join(out, "c"), exist_ok=True)
    per_prov = defaultdict(lambda: defaultdict(dict))
    for iid, label, size_txt, unit, std, rx, ex in COMPRA:
        rows = db.execute("""SELECT br.prov, br.ch, r.ean, mode(r.name), median(r.price), mode(r.pq), mode(r.pu)
              FROM raw r JOIN br ON r.dir = br.dir AND r.c = br.c AND r.b = br.b AND r.s = br.s
              WHERE r.price > 0 AND regexp_matches(strip_accents(lower(r.name)), ?)
                    AND NOT regexp_matches(strip_accents(lower(r.name)), ?)
              GROUP BY 1, 2, 3""", [rx, ex]).fetchall()
        items = []
        for prov, ch, ean, name, price, pq, pu in rows:
            sz = size_of(pq, pu, name)
            # only packages close to the usual size, so a small bottle isn't compared with a big one
            if not sz or sz[1] != unit or not (std * 0.4 <= sz[0] <= std * 2.5):
                continue
            items.append((prov, ch, ean, nice(name), price / sz[0] * std, std / sz[0]))
        if not items:
            continue
        mid = statistics.median(x[4] for x in items)
        items = [x for x in items if mid / 4 <= x[4] <= mid * 4]  # a wrong size in the file, not a real price
        groups = defaultdict(list)
        for prov, ch, ean, name, p, r in items:
            groups[(prov, ch)].append((p, ean, name, r))
        for (prov, ch), g in groups.items():
            g.sort()
            pick = lambda f: g[min(len(g) - 1, int(round(f * (len(g) - 1))))]
            # 4th value: packs of this product that make the usual size (2 = two 500 g packs make 1 kg), so the app can say "2 ×"
            per_prov[prov][iid][str(ch)] = [[round(x[0]), x[1], x[2], round(x[3], 3)] for x in (g[0], pick(0.5), pick(0.8))]
    for prov, d in per_prov.items():
        json.dump(d, open(os.path.join(out, "c", prov + ".json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    print("compra:", {p: len(d) for p, d in sorted(per_prov.items())})


if __name__ == "__main__":
    main()
