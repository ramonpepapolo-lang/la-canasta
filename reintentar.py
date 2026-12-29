# La Canasta: retry any supermarket that failed today (Ramon, 29 Dec 2026: "check constantly today and
# forever if anything like this happens ever"). Run by reintentar.yml every 20 minutes, 9:00 to 23:59
# Argentine time, after the daily run has saved today's prices.
#
#   python reintentar.py --check      prints the shops that are missing or low today (0 prices, or under 70%
#                                     of their normal count) and whose shop answers a test request again
#   python reintentar.py --merge-main BACKUP   after a fresh scrape_supermarkets.py run: puts back every
#                                     shop's rows from BACKUP except the retried shops, and keeps a retried
#                                     shop's new rows only if there are more of them than before
#
# Main shops (data/) are collected again with the full scrape_supermarkets.py, then merged; extra shops
# (data-extra/) with scrape_extra.py --only <shop>, which only adds that shop. Other shops are never touched.
import csv, datetime, glob, gzip, json, os, sys, urllib.request, uuid
from zoneinfo import ZoneInfo

MAIN = {"Jumbo": "https://www.jumbo.com.ar", "Carrefour": "https://www.carrefour.com.ar",
        "ChangoMas": "https://www.masonline.com.ar", "Dia": "https://diaonline.supermercadosdia.com.ar", "Coto": None}
EXTRA = {"Disco": "https://www.disco.com.ar", "Vea": "https://www.vea.com.ar",
         "Toledo": "https://www.toledodigital.com.ar", "Cordiez": "https://www.cordiez.com.ar",
         "Josimar": "https://www.josimar.com.ar", "ModoMarket": "https://www.modomarket.com",
         "Comodin": "https://www.comodinencasa.com.ar"}
IN_INDEX = {"Jumbo", "Carrefour", "ChangoMas", "Dia", "Coto", "Cordiez", "Vea"}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
today = datetime.datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).date().isoformat()


def counts(path):
    c = {}
    if os.path.exists(path):
        with gzip.open(path, "rt", newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                c[r["shop"]] = c.get(r["shop"], 0) + 1
    return c


def normal(folder):
    """Average count per shop over the last 7 saved days before today (only days the shop had prices)."""
    days = sorted(p for p in glob.glob(f"{folder}/20*.csv.gz") if os.path.basename(p)[:10] < today)[-7:]
    tot, n = {}, {}
    for p in days:
        for s, k in counts(p).items():
            tot[s] = tot.get(s, 0) + k; n[s] = n.get(s, 0) + 1
    return {s: tot[s] / n[s] for s in tot}


def answers(shop, base):
    try:
        if base is None:  # Coto: Constructor.io search
            url = (f"https://ac.cnstrc.com/search/leche?key=key_r6xzz4IAoTWcipni&c=ciojs-client-2.35.2"
                   f"&i={uuid.uuid4()}&s=1&num_results_per_page=5&page=1")
            d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30))
            return bool(d.get("response", {}).get("results"))
        url = f"{base}/api/catalog_system/pub/products/search?ft=leche&_from=0&_to=1"
        d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30))
        return isinstance(d, list) and len(d) > 0
    except Exception as e:
        print(f"{shop}: shop still not answering ({str(e)[:80]})")
        return False


def check():
    out = {"main": [], "extra": [], "in_index": False, "detail": []}
    for group, shops, folder in (("main", MAIN, "data"), ("extra", EXTRA, "data-extra")):
        path = f"{folder}/{today}.csv.gz"
        if not os.path.exists(path):
            continue
        now, avg = counts(path), normal(folder)
        for s, base in shops.items():
            # the main shops need the full ~40-minute collection, so they are retried once an hour, not every 20 minutes
            if group == "main" and datetime.datetime.now().minute >= 20 and os.environ.get("GITHUB_EVENT_NAME") == "schedule":
                continue
            if avg.get(s, 0) < 50:  # not normally collected (yet)
                continue
            k = now.get(s, 0)
            if k >= 0.7 * avg[s]:
                continue
            print(f"{s}: {k} prices today, normally {avg[s]:.0f}")
            if answers(s, base):
                out[group].append(s); out["detail"].append(f"{s} ({k} -> ?)")
                out["in_index"] |= s in IN_INDEX
    print(json.dumps(out))
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a") as f:
            f.write(f"main={' '.join(out['main'])}\nextra={' '.join(out['extra'])}\n"
                    f"in_index={'yes' if out['in_index'] else 'no'}\n"
                    f"any={'yes' if out['main'] or out['extra'] else 'no'}\n")


def merge_main(backup, shops):
    path = f"data/{today}.csv.gz"
    with gzip.open(backup, "rt", newline="", encoding="utf-8") as f:
        rd = csv.DictReader(f); cols = rd.fieldnames; old = list(rd)
    with gzip.open(path, "rt", newline="", encoding="utf-8") as f:
        new = list(csv.DictReader(f))
    rows = []
    for s in {r["shop"] for r in old} | {r["shop"] for r in new}:
        o = [r for r in old if r["shop"] == s]; n = [r for r in new if r["shop"] == s]
        use = n if (s in shops and len(n) > len(o)) else o
        print(f"{s}: kept {'NEW' if use is n and n else 'old'} rows ({len(use)}; before {len(o)})")
        rows += use
    with gzip.open(path + ".tmp", "wt", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    os.replace(path + ".tmp", path)


if __name__ == "__main__":
    if "--check" in sys.argv:
        check()
    elif "--merge-main" in sys.argv:
        i = sys.argv.index("--merge-main")
        merge_main(sys.argv[i + 1], sys.argv[i + 2:])
    elif "--report" in sys.argv:  # one line per retried shop: count now vs before, for the email
        before = json.loads(os.environ.get("BEFORE", "{}"))
        now = {**counts(f"data/{today}.csv.gz"), **counts(f"data-extra/{today}.csv.gz")}
        print("; ".join(f"{s}: {before.get(s, 0)} -> {now.get(s, 0)} precios" for s in sys.argv[sys.argv.index("--report") + 1:]))
    elif "--counts" in sys.argv:
        print(json.dumps({**counts(f"data/{today}.csv.gz"), **counts(f"data-extra/{today}.csv.gz")}))
