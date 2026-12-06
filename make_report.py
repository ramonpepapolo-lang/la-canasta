# La Canasta: builds the monthly report numbers.
# Runs every day after compute_index.py. For every month it writes index/informes/YYYY-MM.json,
# which the page informe.html turns into the report. The current month is a draft until it ends.
#
# Monthly inflation, like INDEC: average of the month vs average of the month before
# (only when both months have at least 20 days of data).
# Always also given: "end to end" = last day of the month vs last day of the month before.
# When the month before is too short (November 2026, the first full month): "week" = each product's
# average price in the last 7 days of the month vs its average price on the same days of the month
# before (24-30 November vs 24-30 October). Same days of the week on both sides, so weekend promos
# do not bias it. Products are combined like the index: type, then group, then INDEC weights.
#
# Which price is the main number (decided with Ramon, 26 Nov 2026):
# - "average" months (a full month against a full month, like INDEC): the price people pay, promotions
#   open to everyone included, as INDEC does. Temporary sales are a small part of a whole month.
# - "week" (November 2026 only): the REGULAR price. A single week is fully exposed to one-off sales (the
#   last week of November 2026 is Black Friday, 27 Nov: ChangoMás cut 130 basket products by 25% on 24 Nov),
#   which INDEC, collecting across the whole month, barely sees. The price paid is shown right next to it.
# - Also always given: "sin frutas ni verduras" (fruit and vegetables left out, like INDEC's figures without
#   seasonal products), because our base week only had 3 vegetables and 2 fruits (onion fell 36% in November
#   with the new harvest and moved the whole index by about 1 point).

import calendar
import csv
import glob
import gzip
import json
import math
import os
from collections import defaultdict

MIN_DAYS = 20     # days of data a month needs to count as a full month
MAX_JUMP = 3.0    # same rule as the index: bigger jumps are treated as errors
TOP = 5           # how many products to show going up and going down
WEEK = 7          # days in each window of the "week" method
MIN_WEEK_DAYS = 5 # days with data each window needs
MIN_IN_STOCK = 4  # days in stock a product needs in each window to be compared
SEASONAL = {"frutas", "verduras"}  # left out of the "sin frutas ni verduras" figure


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def pct(new, old):
    return round((new / old - 1) * 100, 2) if old else None


daily = read_csv("index/daily.csv")
groups = read_csv("index/groups.csv")
basket = {(r["shop"], r["sku_id"]): r for r in read_csv("basket.csv")}
shops = [c[:-5] for c in daily[0] if c.endswith("_paid") and c != "index_paid"]
from precios_del_dia import rows as day_rows, kinds as price_kinds, EXTRA_FROM
SHOP_START = defaultdict(str)  # first day each shop counts ("" = from the start)
for (s_, _k), b_ in basket.items():
    SHOP_START[s_] = min(SHOP_START.get(s_, "9999"), (b_.get("from_date") or "").strip())
group_of, weight = {}, {}
for r in read_csv("weights.csv"):
    weight[r["group"]] = float(r["spending_2004_gba"]) if r["spending_2004_gba"] else None
    for t in r["basket_types"].split(";"):
        group_of[t] = r["group"]

by_month = defaultdict(list)
for r in daily:
    by_month[r["date"][:7]].append(r)
months = sorted(by_month)
all_dates = [r["date"] for r in daily]

group_at = defaultdict(dict)  # date -> group -> row
for g in groups:
    group_at[g["date"]][g["group"]] = g

# Prices left out after the daily review (same file the index uses)
EXCL_PAID, EXCL_REG = set(), set()
if os.path.exists("notas/excluir.csv"):
    for r in read_csv("notas/excluir.csv"):
        k = (r["date"].strip(), r["shop"].strip(), str(r["sku_id"]).strip())
        if r["kind"].strip() in ("paid", "both"):
            EXCL_PAID.add(k)
        if r["kind"].strip() in ("regular", "both"):
            EXCL_REG.add(k)

# Basket prices for every day (price paid, in stock only), and how many prices were collected
prices = defaultdict(dict)    # date -> (shop, sku) -> price
regular = defaultdict(dict)   # date -> (shop, sku) -> regular price (list price, or the price paid)
# The same, also on the days BEFORE a product's from_date: a product added on 1 Dec 2026 counts in December's
# month-against-month comparison, and its November prices are the "before" side (Ramon's OK, 6 Dec 2026).
# Used only to compare two windows (week_compare, last_price); the daily index and promo counts use the ones above.
prices_all = defaultdict(dict)
regular_all = defaultdict(dict)
collected = defaultdict(int)  # date -> number of prices saved that day
# The cheapest-supermarket ranking stays on the 4 Buenos Aires chains with barcodes and promotions (Coto's saved
# price has no promotions, Cordiez is in Córdoba, Vea has the same owner and prices as Jumbo).
RANK_SHOPS = ["Carrefour", "Jumbo", "ChangoMas", "Dia"]
ean_price = defaultdict(dict)  # date -> (barcode, shop) -> price paid, for products sold by the unit
ean_name = {}
for path in sorted(glob.glob("data/????-??-??.csv.gz")):
    date = os.path.basename(path)[:10]
    if True:
        for r in day_rows(date, all_extra=True):
            if date >= EXTRA_FROM or r["shop"] in ("Carrefour", "Jumbo", "ChangoMas", "Dia", "Coto"):
                collected[date] += 1  # data-extra/ shops only count as collected from 1 Dec 2026 (as published)
            if r["shop"] in ("Disco", "Toledo", "Josimar", "ModoMarket"):
                continue  # collected, never counted
            key = (r["shop"], str(r["sku_id"]))
            if (r["shop"] in RANK_SHOPS and r.get("ean") and r.get("available") == "True"
                    and (r.get("unit") or "").lower() == "un" and str(r.get("unit_multiplier")) in ("1", "1.0")):
                try:
                    pe = float(r["price"])
                except (TypeError, ValueError):
                    pe = 0.0
                if pe > 0:
                    ean_price[date][(r["ean"], r["shop"])] = pe
                    ean_name.setdefault(r["ean"], []).append(r["name"] or "")
            if key in basket:
                k_ = price_kinds(r)
                if "paid" in k_ and (date, key[0], key[1]) not in EXCL_PAID:
                    prices_all[date][key] = k_["paid"]
                if "regular" in k_ and (date, key[0], key[1]) not in EXCL_REG:
                    regular_all[date][key] = k_["regular"]
            if key in basket and (basket[key].get("from_date") or "").strip() <= date:
                # which price of each shop counts (Jumbo and Vea: no regular price; Coto: no price paid)
                k_ = price_kinds(r)
                if "paid" in k_ and (date, key[0], key[1]) not in EXCL_PAID:
                    prices[date][key] = k_["paid"]
                if "regular" in k_ and (date, key[0], key[1]) not in EXCL_REG:
                    regular[date][key] = k_["regular"]
                if k_ and date not in prices:
                    prices[date] = {}  # a day with data (even if only regular prices)


def last_price(key, upto, since):
    """Last in-stock price of a product between two dates (both included)."""
    for d in sorted(prices, reverse=True):
        if since <= d <= upto and key in prices_all[d]:
            return prices_all[d][key]
    return None


def mean(xs):
    return sum(xs) / len(xs)


def week_windows(m, prev_m, end_date):
    """The last WEEK days up to end_date, and the same days of the month before (only days with data)."""
    last = int(end_date[8:])
    py, pm = int(prev_m[:4]), int(prev_m[5:])
    days_prev = calendar.monthrange(py, pm)[1]
    nums = [d for d in range(last - WEEK + 1, last + 1) if d >= 1]
    now = [f"{m}-{d:02d}" for d in nums if f"{m}-{d:02d}" in prices]
    before = [f"{prev_m}-{d:02d}" for d in nums if d <= days_prev and f"{prev_m}-{d:02d}" in prices]
    return now, before


def week_compare(now_days, before_days, min_stock=MIN_IN_STOCK):
    """Each product: average price in one window vs the other. Returns products and the combined changes."""
    products = []
    reg_ratio = {}
    logs = {"paid": defaultdict(list), "regular": defaultdict(list)}  # kind -> (type, shop) -> logs
    for key, b in basket.items():
        if (b.get("from_date") or "").strip() > now_days[0]:
            continue  # added later: followed before its from_date, but not counted (same rule as the index)
        for kind, src in (("paid", prices_all), ("regular", regular_all)):
            pn = [src[d][key] for d in now_days if key in src[d]]
            pb = [src[d][key] for d in before_days if key in src[d]]
            if len(pn) < min_stock or len(pb) < min_stock:
                continue
            ratio = mean(pn) / mean(pb)
            if not (1 / MAX_JUMP <= ratio <= MAX_JUMP):
                continue
            logs[kind][(b["type_id"], key[0])].append(math.log(ratio))
            if kind == "regular":
                reg_ratio[key] = (ratio, mean(pb), mean(pn))
            if kind == "paid":
                products.append({"type": b["type_id"], "type_en": b["product_type"], "shop": key[0],
                                 "sku_id": key[1], "name": b["name"], "before": round(mean(pb), 2),
                                 "now": round(mean(pn), 2), "pct": pct(mean(pn), mean(pb))})

    def combine(kind, shop=None, only_group=None, no_seasonal=False):
        per_type = defaultdict(list)  # type -> [shop average]
        for (t, s), xs in logs[kind].items():
            if shop is None or s == shop:
                per_type[t].append(mean(xs))
        per_group = defaultdict(list)
        for t, xs in per_type.items():
            per_group[group_of[t]].append(mean(xs))
        if only_group:
            xs = per_group.get(only_group)
            return round((math.exp(mean(xs)) - 1) * 100, 2) if xs else None
        num = den = 0.0
        for g, xs in per_group.items():
            if weight.get(g) and not (no_seasonal and g in SEASONAL):
                num += weight[g] * mean(xs)
                den += weight[g]
        return round((math.exp(num / den) - 1) * 100, 2) if den else None

    for p_ in products:
        r_ = reg_ratio.get((p_["shop"], p_["sku_id"]))
        p_["regular_pct"] = round((r_[0] - 1) * 100, 2) if r_ else None
        if r_:
            p_["regular_before"], p_["regular_now"] = round(r_[1], 2), round(r_[2], 2)
    return products, combine


# 7-day average of the index up to each day (fewer days only at the very start), for the charts:
# each chain has weekly promotion cycles, so the daily line jumps; the average shows the trend.
avg7 = {}
for i, r in enumerate(daily):
    w_ = daily[max(0, i - 6):i + 1]
    avg7[r["date"]] = (round(sum(float(x["index_paid"]) for x in w_) / len(w_), 3),
                       round(sum(float(x["index_regular"]) for x in w_) / len(w_), 3))

os.makedirs("index/informes", exist_ok=True)
listing = []
for i, m in enumerate(months):
    rows = by_month[m]
    prev = by_month.get(months[i - 1], []) if i > 0 else []
    y, mo = int(m[:4]), int(m[5:])
    month_end = f"{m}-{calendar.monthrange(y, mo)[1]:02d}"
    complete = rows[-1]["date"] == month_end or any(d > month_end for d in all_dates)

    base = prev[-1] if prev else rows[0]   # last day of the month before (or the very first day)
    end = rows[-1]
    full = len(rows) >= MIN_DAYS and len(prev) >= MIN_DAYS

    headline = {
        "end_to_end_paid": pct(float(end["index_paid"]), float(base["index_paid"])),
        "end_to_end_regular": pct(float(end["index_regular"]), float(base["index_regular"])),
        "avg_paid": None, "avg_regular": None,
    }
    if full:
        avg = lambda rs, k: sum(float(r[k]) for r in rs) / len(rs)
        headline["avg_paid"] = pct(avg(rows, "index_paid"), avg(prev, "index_paid"))
        headline["avg_regular"] = pct(avg(rows, "index_regular"), avg(prev, "index_regular"))
        # without fruit and vegetables: every product's average price over the whole month vs the month before
        _p, _c = week_compare([r["date"] for r in rows if r["date"] in prices],
                              [r["date"] for r in prev if r["date"] in prices], min_stock=MIN_DAYS // 2)
        headline["avg_paid_core"] = _c("paid", no_seasonal=True)
        headline["avg_regular_core"] = _c("regular", no_seasonal=True)
    week_now, week_before = week_windows(m, months[i - 1], end["date"]) if prev else ([], [])
    use_week = (not full and len(week_now) >= MIN_WEEK_DAYS and len(week_before) >= MIN_WEEK_DAYS)
    if use_week:
        week_products, combine = week_compare(week_now, week_before)
        headline["week_paid"] = combine("paid")
        headline["week_regular"] = combine("regular")
        headline["week_paid_core"] = combine("paid", no_seasonal=True)
        headline["week_regular_core"] = combine("regular", no_seasonal=True)
        headline["week_now"] = [week_now[0], week_now[-1]]
        headline["week_before"] = [week_before[0], week_before[-1]]
    method = "average" if full else ("week" if use_week else "end_to_end")
    main_kind = "regular" if method == "week" else "paid"
    main = {"average": headline["avg_paid"], "week": headline.get("week_regular"),
            "end_to_end": headline["end_to_end_paid"]}[method]
    other = {"average": headline["avg_regular"], "week": headline.get("week_paid"),
             "end_to_end": headline["end_to_end_regular"]}[method]
    core = {"average": headline.get(f"avg_{main_kind}_core"), "week": headline.get(f"week_{main_kind}_core"),
            "end_to_end": None}[method]

    # each shop's own index (a shop added later only from the month it started; its first day = 100)
    shops_m = [s for s in shops if SHOP_START.get(s, "") <= end["date"]]
    if use_week:
        shop_changes = [{"shop": s, "pct": combine("paid", shop=s)} for s in shops_m]
    else:
        shop_changes = [{"shop": s, "pct": pct(float(end[f"{s}_paid"]), float(base[f"{s}_paid"] or 100))} for s in shops_m]

    group_changes = []
    for g, gr in group_at[end["date"]].items():
        b = group_at[base["date"]].get(g)
        if use_week:
            v = combine(main_kind, only_group=g)
            if v is not None:
                group_changes.append({"group": g, "in_headline": gr["in_headline_index"] == "yes", "pct": v})
        elif b:
            group_changes.append({"group": g, "in_headline": gr["in_headline_index"] == "yes",
                                  "pct": pct(float(gr["index_paid"]), float(b["index_paid"]))})
    group_changes.sort(key=lambda x: -x["pct"])

    # Each product: last price of this month vs last price of the month before
    month_start = f"{m}-01"
    prev_start = f"{months[i - 1]}-01" if i > 0 else month_start
    products = week_products if use_week else []
    for key, b in ([] if use_week else basket.items()):
        if key[0] not in shops:
            continue  # Coto is not in the index
        if (b.get("from_date") or "").strip() > month_start:
            continue  # only products that count this month
        now = last_price(key, end["date"], month_start)
        before = last_price(key, base["date"], prev_start) if prev else last_price(key, rows[0]["date"], month_start)
        if not now or not before or not (1 / MAX_JUMP <= now / before <= MAX_JUMP):
            continue
        products.append({"type": b["type_id"], "type_en": b["product_type"], "shop": key[0], "name": b["name"],
                         "before": before, "now": now, "pct": pct(now, before)})
    products.sort(key=lambda x: -x["pct"])
    up = [p for p in products if p["pct"] > 0]
    down = [p for p in products if p["pct"] < 0]
    # When the main number is the regular price (November 2026), the biggest rises and falls are by regular
    # price too: a promotion that ended is not a price rise (e.g. a toothpaste on promotion in October).
    # "before", "now" and "pct" then hold the regular prices; "paid_pct" keeps the price-paid change.
    if main_kind == "regular":
        reg_list = []
        for p_ in products:
            if p_.get("regular_pct") is None:
                continue  # Jumbo: no real list price
            q = dict(p_, paid_pct=p_["pct"], before=p_["regular_before"], now=p_["regular_now"], pct=p_["regular_pct"])
            reg_list.append(q)
        reg_list.sort(key=lambda x: -x["pct"])
        top_up_ = [p for p in reg_list if p["pct"] > 0][:TOP]
        top_down_ = sorted([p for p in reg_list if p["pct"] < 0], key=lambda x: x["pct"])[:TOP]
    else:
        top_up_, top_down_ = up[:TOP], sorted(down, key=lambda x: x["pct"])[:TOP]

    report = {
        "month": m, "complete": complete, "full_month": full, "method": method, "inflation": main,
        "main_kind": main_kind, "other_kind": "paid" if main_kind == "regular" else "regular",
        "inflation_other": other, "inflation_core": core,
        "base_date": base["date"], "end_date": end["date"], "days_of_data": len(rows),
        "prices_collected": sum(collected[r["date"]] for r in rows),
        "headline": headline, "shops": shop_changes, "groups": group_changes,
        "products_compared": len(products), "products_up": len(up), "products_down": len(down),
        "products_same": len(products) - len(up) - len(down),
        "top_up": top_up_, "top_down": top_down_, "top_kind": main_kind,
        "series": [{"date": r["date"], "paid": float(r["index_paid"]), "regular": float(r["index_regular"]),
                    "paid7": avg7[r["date"]][0], "regular7": avg7[r["date"]][1]}
                   for r in ([base] if prev else []) + rows],
    }
    # A month already published (sent to the press and subscribers) is FROZEN: its report never changes again,
    # even if a later daily review leaves out a price inside it (Ramon, 1 Dec 2026: November stays at -0.51%,
    # the number that was sent, although a review of 1 Dec would have made it -0.33%). Like INDEC, no revisions.
    frozen_path = f"notas/informes-publicados/{m}.json"
    if os.path.exists(frozen_path):
        report = json.load(open(frozen_path, encoding="utf-8"))
        main, method, main_kind = report["inflation"], report["method"], report["main_kind"]
        other, core = report["inflation_other"], report["inflation_core"]
    with open(f"index/informes/{m}.json", "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    listing.append({"month": m, "complete": complete, "days_of_data": len(rows),
                    "publishable": complete and len(rows) >= MIN_DAYS, "inflation": main, "method": method,
                    "main_kind": main_kind, "inflation_other": other, "inflation_core": core})

with open("index/informes/lista.json", "w", encoding="utf-8") as f:
    json.dump(listing, f, ensure_ascii=False, indent=1)
print("Monthly reports:", ", ".join(f"{x['month']} ({'ready' if x['publishable'] else 'draft'})" for x in listing))

# The website's 7-day box: last 7 days of data vs the 7 days before, with the same direct method
# as the "week" monthly figure (each product's average price, the whole current basket on both sides).
data_days = sorted(prices)
semana = {"ready": False, "days_of_data": len(data_days)}
if len(data_days) >= 2 * WEEK:
    now_w, before_w = data_days[-WEEK:], data_days[-2 * WEEK:-WEEK]
    w_products, w_combine = week_compare(now_w, before_w)
    semana = {"ready": True, "days_of_data": len(data_days), "now": [now_w[0], now_w[-1]],
              "before": [before_w[0], before_w[-1]], "paid": w_combine("paid"),
              "regular": w_combine("regular"), "products_compared": len(w_products)}
with open("index/semana.json", "w", encoding="utf-8") as f:
    json.dump(semana, f, ensure_ascii=False, indent=1)

# The "week" figure also goes into index/monthly.csv (column week_paid_pct), next to the other methods
monthly_path = "index/monthly.csv"
if os.path.exists(monthly_path):
    mrows = read_csv(monthly_path)
    week_by_month = {x["month"]: (x["inflation_other"] if x["main_kind"] == "regular" else x["inflation"])
                     for x in listing if x["method"] == "week"}
    for r in mrows:
        r["week_paid_pct"] = week_by_month.get(r["month"], "")
    with open(monthly_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(mrows[0].keys()))
        w.writeheader()
        w.writerows(mrows)


# ---------- Weekly reports and the supermarket ranking (index/semanas/) ----------
# Weeks are blocks of each month: days 1-7, 8-14, 15-21, 22-28 and 29 to the end of the month.
# Each week is compared with the same days one week earlier (so both sides have the same weekdays,
# and weekend promotions are on both sides). Same method as the 7-day box: each product's average
# price in each window, combined type -> group -> INDEC weights. These reports are never emailed.
from datetime import date as _date, timedelta as _td

MES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
       "noviembre", "diciembre"]
MONTH_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
            "November", "December"]
GROUP_ES = {"pan_cereales": "Pan y cereales", "carne_vacuna": "Carne vacuna", "carne_ave": "Pollo", "lacteos": "Lácteos y huevos",
            "aceites": "Aceites", "frutas": "Frutas", "verduras": "Verduras", "azucar": "Azúcar y dulces",
            "otros_alimentos": "Otros alimentos", "cafe_te_yerba": "Café, té y yerba",
            "aguas_gaseosas": "Aguas y gaseosas", "alcohol": "Bebidas alcohólicas", "limpieza": "Limpieza",
            "cuidado_personal": "Cuidado personal"}
GROUP_EN = {r["group"]: r["group_name"] for r in read_csv("weights.csv")}


def week_blocks(first, last):
    """All week blocks (start, end) that touch the days from first to last."""
    out, d = [], _date(first.year, first.month, 1)
    while d <= last:
        end_m = calendar.monthrange(d.year, d.month)[1]
        for a, b in ((1, 7), (8, 14), (15, 21), (22, 28), (29, end_m)):
            if a > end_m:
                continue
            s_, e_ = _date(d.year, d.month, a), _date(d.year, d.month, b)
            if e_ >= first and s_ <= last:
                out.append((s_, e_))
        d = _date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def label(s_, e_):
    if s_.month == e_.month:
        return (f"Semana del {s_.day} al {e_.day} de {MES[s_.month - 1]} de {s_.year}",
                f"Week of {s_.day} to {e_.day} {MONTH_EN[s_.month - 1]} {s_.year}")
    return (f"Semana del {s_.day} de {MES[s_.month - 1]} al {e_.day} de {MES[e_.month - 1]} de {e_.year}",
            f"Week of {s_.day} {MONTH_EN[s_.month - 1]} to {e_.day} {MONTH_EN[e_.month - 1]} {e_.year}")


def days_between(s_, e_):
    return [(s_ + _td(days=i)).isoformat() for i in range((e_ - s_).days + 1)]


def ranking(days):
    """The same products (same barcode, sold by the unit) at the 4 shops: total cost per shop.
    Each shop's price is its average over the days the product was in stock that week."""
    have = [d for d in days if d in ean_price]
    if not have:
        return None
    need = max(1, math.ceil(len(have) / 2))  # in stock at least half the days at every shop
    avg = {}
    for e in sorted({e for d in have for (e, _s) in ean_price[d]}):
        row = {}
        for s_ in RANK_SHOPS:
            ps = [ean_price[d][(e, s_)] for d in have if (e, s_) in ean_price[d]]
            if len(ps) >= need:
                row[s_] = mean(ps)
        if len(row) == 4 and max(row.values()) / min(row.values()) <= MAX_JUMP:
            avg[e] = row
    if not avg:
        return None
    total = {s_: sum(r[s_] for r in avg.values()) for s_ in RANK_SHOPS}
    low = min(total.values())
    shops_ = sorted(({"shop": s_, "total": round(total[s_], 2), "pct": round((total[s_] / low - 1) * 100, 2)}
                     for s_ in RANK_SHOPS), key=lambda x: x["total"])
    cheapest = {s_: sum(1 for r in avg.values() if r[s_] == min(r.values())) for s_ in RANK_SHOPS}
    gaps = sorted(avg.items(), key=lambda kv: (-round(max(kv[1].values()) / min(kv[1].values()), 9), kv[0]))[:3]
    examples = [{"ean": e, "name": min(set(ean_name.get(e, [e])) - {""} or {e}, key=lambda x: (len(x), x)),
                 "low_shop": min(r, key=r.get), "low": round(min(r.values()), 2),
                 "high_shop": max(r, key=r.get), "high": round(max(r.values()), 2),
                 "pct": round((max(r.values()) / min(r.values()) - 1) * 100, 1)} for e, r in gaps]
    return {"days": [have[0], have[-1]], "days_of_data": len(have), "n_products": len(avg),
            "shops": shops_, "cheapest_count": cheapest, "examples": examples}


def promo_count(days):
    """Average number of basket products on promotion per day (paid at least 1% under the list price).
    Jumbo is left out: it shows no real list price."""
    out = {}
    for s_ in [x for x in RANK_SHOPS if x != "Jumbo"]:
        per_day = [sum(1 for k, p in prices[d].items() if k[0] == s_ and k in regular[d] and p < regular[d][k] * 0.99)
                   for d in days if d in prices]
        out[s_] = round(mean(per_day), 1) if per_day else None
    return out


# LC_TEST_WEEK="YYYY-MM-DD,YYYY-MM-DD" builds one test week into LC_TEST_OUT instead (for checking the PDFs)
OUT = os.environ.get("LC_TEST_OUT", "index/semanas")
os.makedirs(OUT, exist_ok=True)
data_days = sorted(prices)
d_first, d_last = _date.fromisoformat(data_days[0]), _date.fromisoformat(data_days[-1])
_test = os.environ.get("LC_TEST_WEEK")
_blocks = ([tuple(_date.fromisoformat(x) for x in _test.split(","))] if _test else week_blocks(d_first, d_last))
daily_by = {r["date"]: r for r in daily}
weeks_list, rank_list = [], []
for s_, e_ in _blocks:
    wid = s_.isoformat()
    es_label, en_label = label(s_, e_)
    now_d = [d for d in days_between(s_, e_) if d in prices]
    rk = ranking(days_between(s_, e_))
    if rk:
        rank_list.append({"id": wid, "start": wid, "end": e_.isoformat(), "label_es": es_label, "label_en": en_label,
                          "complete": d_last >= e_, **rk})
    n = (e_ - s_).days + 1
    before_d = [d for d in days_between(s_ - _td(days=7), e_ - _td(days=7)) if d in prices]
    need_days = n - 2 if n == 7 else max(1, n - 1)
    min_stock = MIN_IN_STOCK if n == 7 else min(n, max(2, round(4 * n / 7)))
    if d_last < e_ or len(now_d) < need_days or len(before_d) < need_days:
        continue  # the week is not over yet, or there is not enough data to compare it
    w_products, w_combine = week_compare(now_d, before_d, min_stock)
    w_products.sort(key=lambda x: -x["pct"])
    up = [p for p in w_products if p["pct"] > 0]
    down = sorted([p for p in w_products if p["pct"] < 0], key=lambda x: x["pct"])
    groups_w = []
    for g in GROUP_EN:
        v = w_combine("paid", only_group=g)
        if v is not None:
            groups_w.append({"group": g, "name_es": GROUP_ES.get(g, GROUP_EN[g]), "name_en": GROUP_EN[g],
                             "in_headline": bool(weight.get(g)), "pct": v})
    groups_w.sort(key=lambda x: -x["pct"])
    rep = {"id": wid, "start": wid, "end": e_.isoformat(), "label_es": es_label, "label_en": en_label,
           "before_start": (s_ - _td(days=7)).isoformat(), "before_end": (e_ - _td(days=7)).isoformat(),
           "days_now": now_d, "days_before": before_d, "min_in_stock": min_stock,
           "paid": w_combine("paid"), "regular": w_combine("regular"),
           "shops": [{"shop": x, "pct": w_combine("paid", shop=x)} for x in RANK_SHOPS] +
                    [{"shop": x, "pct": w_combine("paid", shop=x)} for x in shops if x not in RANK_SHOPS
                     and w_combine("paid", shop=x) is not None],
           "groups": groups_w,
           "products_compared": len(w_products), "products_up": len(up), "products_down": len(down),
           "products_same": len(w_products) - len(up) - len(down),
           "top_up": up[:TOP], "top_down": down[:TOP],
           "promos_now": promo_count(now_d), "promos_before": promo_count(before_d),
           "series": [{"date": d, "paid": float(daily_by[d]["index_paid"]), "regular": float(daily_by[d]["index_regular"])}
                      for d in sorted(set(before_d) | set(now_d)) if d in daily_by],
           "ranking": rk}
    with open(f"{OUT}/{wid}.json", "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    weeks_list.append({"id": wid, "start": wid, "end": e_.isoformat(), "label_es": es_label, "label_en": en_label,
                       "paid": rep["paid"], "regular": rep["regular"]})
with open(f"{OUT}/lista.json", "w", encoding="utf-8") as f:
    json.dump(weeks_list[::-1], f, ensure_ascii=False, indent=1)
with open(f"{OUT}/ranking.json", "w", encoding="utf-8") as f:
    json.dump(rank_list[::-1], f, ensure_ascii=False, indent=1)
print(f"Weekly reports: {len(weeks_list)}; supermarket ranking: {len(rank_list)} weeks")
