import json, re, requests, concurrent.futures as cf
from urllib.parse import urljoin
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36", "Accept-Language": "es-AR,es;q=0.9"}
PATHS = ["", "contacto", "contacto/", "contactenos", "contactanos", "contactos", "empresa", "nosotros", "institucional", "quienes-somos", "contact", "trabaja-con-nosotros", "proveedores", "prensa"]
EM = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
BAD = ("example", "sentry", "wixpress", ".png", ".jpg", ".webp", ".gif", "@2x", "u003e", "domain.com", "email.com")
def cfdecode(h):
    k = int(h[:2], 16); return "".join(chr(int(h[i:i+2], 16) ^ k) for i in range(2, len(h), 2))
def site(d):
    out = {"d": d, "emails": [], "title": "", "ok": False}; seen = set()
    for p in PATHS:
        try: r = requests.get(urljoin("https://" + d + "/", p), headers=UA, timeout=15)
        except Exception as e:
            if p == "": out["err"] = str(e)[:80]; break
            continue
        if r.status_code != 200:
            if p == "": out["err"] = r.status_code
            continue
        out["ok"] = True; t = r.text
        if p == "":
            m = re.search(r"<title[^>]*>(.*?)</title>", t, re.S | re.I); out["title"] = (m.group(1).strip()[:70] if m else ""); out["url"] = r.url
        found = EM.findall(t) + [cfdecode(h) for h in re.findall(r'data-cfemail="([0-9a-f]+)"', t)] + [cfdecode(h) for h in re.findall(r"/cdn-cgi/l/email-protection#([0-9a-f]+)", t)]
        for e in found:
            e = e.strip(".").lower()
            if any(b in e for b in BAD) or e in seen: continue
            seen.add(e); out["emails"].append(e)
    return out
doms = [x.strip() for x in open("dominios.txt") if x.strip()]
with cf.ThreadPoolExecutor(12) as ex:
    for o in ex.map(site, doms): print("SITE " + json.dumps(o, ensure_ascii=False))
