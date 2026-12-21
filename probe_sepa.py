# Looks inside today's Precios Claros (SEPA) file and writes a summary: chains, branches by province, products.
import csv, io, json, sys, time, zipfile, collections, requests
API = "https://datos.produccion.gob.ar/api/3/action/package_show?id=sepa-precios"
UA = {"User-Agent": "Mozilla/5.0 (La Canasta; lacanastaindex.com)"}
out = {}
pkg = requests.get(API, headers=UA, timeout=60).json()["result"]
res = [(r.get("last_modified") or r.get("created") or "", r["name"], r["url"]) for r in pkg["resources"] if r["url"].endswith(".zip")]
res.sort(reverse=True)
out["resources"] = res[:8]
url = res[0][2]
t = time.time()
data = requests.get(url, headers=UA, timeout=900).content
out["download"] = {"url": url, "mb": round(len(data) / 1e6, 1), "s": round(time.time() - t)}
outer = zipfile.ZipFile(io.BytesIO(data))
out["outer"] = [(i.filename, round(i.file_size / 1e6, 1)) for i in outer.infolist()][:400]
chains = {}
prov = collections.Counter(); prov_chain = collections.defaultdict(collections.Counter)
eans = set(); rows = 0; cols = {}; samples = {}
def read(z, name):
    raw = z.read(name).decode("utf-8-sig", "replace").splitlines()
    raw = [l for l in raw if l.count("|") >= 2]
    return list(csv.DictReader(raw, delimiter="|"))
def walk(z, depth=0):
    global rows
    names = z.namelist()
    for n in names:
        if n.lower().endswith(".zip"):
            try:
                walk(zipfile.ZipFile(io.BytesIO(z.read(n))), depth + 1)
            except Exception as e:
                out.setdefault("bad", []).append((n, str(e)[:80]))
    files = {n.split("/")[-1].lower(): n for n in names}
    if "comercio.csv" in files and "productos.csv" in files:
        com = read(z, files["comercio.csv"]); suc = read(z, files["sucursales.csv"]) if "sucursales.csv" in files else []
        for k in ("comercio.csv", "sucursales.csv", "productos.csv"):
            if k in files and k not in cols:
                r = read(z, files[k])[:2]; cols[k] = list(r[0].keys()) if r else []; samples[k] = r
        bmap = {c.get("id_bandera"): c.get("comercio_bandera_nombre") for c in com}
        for s in suc:
            b = bmap.get(s.get("id_bandera"), "?"); p = s.get("sucursales_provincia", "?")
            prov[p] += 1; prov_chain[p][b] += 1
        n = 0
        for r in read(z, files["productos.csv"]):
            n += 1
            if r.get("productos_ean") == "1" or len(r.get("id_producto", "")) >= 8:
                eans.add(r.get("id_producto"))
        rows += n
        for c in com:
            chains[c.get("comercio_bandera_nombre")] = {"razon": c.get("comercio_razon_social"), "url": c.get("comercio_bandera_url"),
                                                       "upd": c.get("comercio_ultima_actualizacion"), "branches": sum(1 for s in suc if s.get("id_bandera") == c.get("id_bandera")), "rows_in_zip": n}
walk(outer)
out.update({"chains": chains, "n_chains": len(chains), "branches_by_province": dict(prov.most_common()),
            "chains_by_province": {p: dict(c.most_common()) for p, c in prov_chain.items()},
            "eans": len(eans), "rows": rows, "cols": cols, "samples": samples})
json.dump(out, open("sepa-probe.json", "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: out[k] for k in ("download", "n_chains", "eans", "rows", "branches_by_province")}, ensure_ascii=False))
