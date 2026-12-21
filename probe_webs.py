# Tests which supermarket websites can be read automatically (any common shop platform). Result: probe-webs.json
import json, re, requests
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
      "Accept": "application/json, text/html;q=0.9", "Accept-Language": "es-AR,es;q=0.9"}
SITES = {
 "Libertad": "https://www.hiperlibertad.com.ar", "Atomo": "https://atomoconviene.com", "SuperMami": "https://www.dinoonline.com.ar",
 "LaAnonima": "https://supermercado.laanonimaonline.com", "CoopObrera": "https://www.lacoopeencasa.coop", "Vital": "https://www.vital.com.ar",
 "Maxiconsumo": "https://maxiconsumo.com", "Diarco": "https://www.diarco.com.ar", "Makro": "https://www.makro.com.ar",
 "LaGallega": "https://www.lagallega.com.ar", "Yaguar": "https://www.yaguar.com.ar", "Nini": "https://www.nini.com.ar",
 "Comodin": "https://www.comodinencasa.com.ar", "GomezPardo": "https://www.gomezpardo.com.ar", "Pinguino": "https://www.pinguino.com.ar",
 "Becerra": "https://www.supermercadosbecerra.com.ar", "ElAbastecedor": "https://www.elabastecedor.com.ar",
 "Arcoiris": "https://www.arcoirisonline.com.ar", "MasOnlineChango": "https://www.masonline.com.ar", "Hiperchango": "https://www.hiperchango.com.ar",
 "Aiello": "https://www.superaiello.com.ar", "Damesco": "https://www.damesco.com.ar", "Granjas": "https://www.granjaonline.com.ar",
 "Carrefour": "https://www.carrefour.com.ar", "Mariano": "https://www.marianomax.com.ar", "CaliforniaSup": "https://www.californiasupermercados.com.ar",
 "Unicoop": "https://www.unicoop.com.ar", "Topsy": "https://www.topsy.com.ar", "Cordiez": "https://www.cordiez.com.ar",
 "Josimar": "https://www.josimar.com.ar", "Rosental": "https://www.rosental.com.ar", "SuperA": "https://www.supera.com.ar",
}
TRIES = {
 "vtex": "/api/catalog_system/pub/products/search?ft=leche&_from=0&_to=49",
 "vtex_io": "/api/io/_v/api/intelligent-search/product_search/?query=leche&count=50",
 "woo": "/wp-json/wc/store/v1/products?search=leche&per_page=50",
 "shopify": "/products.json?limit=50",
 "tiendanube": "/search/?q=leche",
}
out = {}
for name, base in SITES.items():
    r = {"base": base}
    try:
        h = requests.get(base, headers=UA, timeout=20)
        t = h.text.lower()
        r["home"] = h.status_code
        r["hints"] = [k for k in ("vtex", "magento", "woocommerce", "shopify", "tiendanube", "prestashop", "cloudflare", "__next", "angular", "react") if k in t][:6]
        r["final"] = h.url
    except Exception as e:
        r["home"] = str(e)[:70]
    for k, path in TRIES.items():
        try:
            x = requests.get(base + path, headers=UA, timeout=20)
            ok = x.status_code in (200, 206)
            info = {"status": x.status_code}
            if ok:
                try:
                    d = x.json()
                    if k == "vtex" and isinstance(d, list):
                        info.update(n=len(d), eans=sum(1 for p in d for i in p.get("items", []) if i.get("ean")),
                                    sample=[(p.get("productName"), p["items"][0]["sellers"][0]["commertialOffer"].get("Price")) for p in d[:2]])
                    elif k == "vtex_io" and isinstance(d, dict):
                        ps = d.get("products", [])
                        info.update(n=len(ps), total=d.get("recordsFiltered"), eans=sum(1 for p in ps for i in p.get("items", []) if i.get("ean")),
                                    sample=[p.get("productName") for p in ps[:2]])
                    elif k == "woo" and isinstance(d, list):
                        info.update(n=len(d), sample=[(p.get("name"), (p.get("prices") or {}).get("price"), p.get("sku")) for p in d[:3]])
                    elif k == "shopify" and isinstance(d, dict):
                        ps = d.get("products", [])
                        info.update(n=len(ps), barcodes=sum(1 for p in ps for v in p.get("variants", []) if v.get("barcode")), sample=[p.get("title") for p in ps[:2]])
                    else:
                        info["json"] = str(d)[:120]
                except ValueError:
                    info["html"] = len(x.text)
                    info["ean_like"] = len(set(re.findall(r"\b779\d{10}\b", x.text)))
            r[k] = info
        except Exception as e:
            r[k] = str(e)[:60]
    out[name] = r
    print(name, json.dumps(r, ensure_ascii=False)[:600])
json.dump(out, open("probe-webs.json", "w"), ensure_ascii=False, indent=1)
