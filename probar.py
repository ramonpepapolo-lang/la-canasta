# Probe: which Argentine supermarkets have a public VTEX catalog (the same kind the daily collection uses)
import requests
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
C = ["https://www.hiperlibertad.com.ar", "https://www.josimar.com.ar", "https://atomoconviene.com", "https://www.atomoconviene.com",
     "https://www.supermami.com.ar", "https://www.dinoonline.com.ar", "https://www.lacoopeencasa.coop", "https://supermercado.laanonimaonline.com",
     "https://www.makro.com.ar", "https://tienda.makro.com.ar", "https://www.kilbelonline.com", "https://www.lagallega.com.ar",
     "https://www.vital.com.ar", "https://www.yaguar.com.ar", "https://www.diarco.com.ar", "https://maxiconsumo.com",
     "https://www.carrefour.com.ar", "https://www.masonline.com.ar", "https://diaonline.supermercadosdia.com.ar",
     "https://www.superlagallega.com.ar", "https://www.elabastecedor.com.ar", "https://www.supermercadosbecerra.com.ar",
     "https://www.cooperativaobrera.coop", "https://www.hipermaxi.com.ar", "https://www.superdia.com.ar", "https://www.modomarket.com",
     "https://www.lareinaonline.com.ar", "https://www.comodin.com.ar", "https://www.supercanal.com.ar", "https://www.carrefourmaxi.com.ar"]
for b in C:
    try:
        r = requests.get(b + "/api/catalog_system/pub/products/search?ft=leche&_from=0&_to=9", headers={"User-Agent": UA}, timeout=25)
        try: d = r.json()
        except Exception: d = None
        if isinstance(d, list) and d:
            it = d[0]["items"][0]; o = it["sellers"][0]["commertialOffer"]
            print(f"VTEX OK | {b} | {len(d)} | {it.get('ean')} | {o.get('Price')} | {o.get('ListPrice')} | {o.get('IsAvailable')} | {(it.get('nameComplete') or '')[:50]}")
        else:
            h = requests.get(b, headers={"User-Agent": UA}, timeout=25)
            print(f"NO VTEX | {b} | api {r.status_code} | home {h.status_code} | {len(h.text)} bytes | {h.url}")
    except Exception as e:
        print(f"ERROR | {b} | {str(e)[:120]}")
