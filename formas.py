import re, requests, json
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36", "Accept-Language": "es-AR,es;q=0.9"}
SITES = {"Josimar": ["www.josimar.com.ar"], "Modo Market": ["www.modomarket.com"], "Cañuelas": ["www.molinocanuelas.com.ar"], "Nucete": ["www.nucete.com.ar", "nucete.com"],
         "Inalpa": ["inalpa.com.ar"], "Dos Hermanos": ["www.doshermanos.com.ar", "doshermanos.com.ar"], "Granja del Sol": ["www.granjadelsol.com.ar"], "Celusal": ["www.celusal.com.ar", "celusal.com.ar"]}
PATHS = ["contacto", "contacto/", "contactenos", "contactanos", "contact", "institucional/contacto", "pages/contacto", "", ]
for name, doms in SITES.items():
    res = []
    for d in doms:
        for p in PATHS:
            u = f"https://{d}/{p}"
            try: r = requests.get(u, headers=UA, timeout=15)
            except Exception as e: res.append((u, "ERR")); break
            t = r.text.lower()
            forms = t.count("<form"); fields = len(re.findall(r'<(?:input|textarea)[^>]+name="(?:[^"]*(?:mail|mensaje|message|consulta|nombre|name)[^"]*)"', t))
            wa = re.findall(r'wa\.me/\d+|api\.whatsapp\.com/send\?phone=\d+', t)[:2]
            res.append((r.url, r.status_code, forms, fields, wa))
    print("FORM " + json.dumps({"name": name, "res": res}, ensure_ascii=False))
