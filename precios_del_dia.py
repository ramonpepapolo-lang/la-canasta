# La Canasta: reads one day's prices the way the index uses them (used by compute_index.py, make_report.py
# and verify_index.py, so the three read exactly the same prices).
#
# Shops in the index and which price of each one counts (from 1 December 2026, Ramon's OK):
# - Carrefour, ChangoMás, Día, Cordiez: the price paid and the regular (list) price.
# - Jumbo and Vea (both Cencosud): only the price paid. Their list_price field is not a real list price
#   (Jumbo: the price without VAT times 100; Vea: same system), so it would carry their promotions.
# - Coto: only the regular price, the shelf price of store 200 (Coto's online store, in extra.stores).
#   The price Coto's search saves has no promotions, so Coto is left out of the price-paid index.
# Data: data/YYYY-MM-DD.csv.gz (Carrefour, Jumbo, ChangoMás, Día, Coto) and, from 1 December 2026,
# data-extra/YYYY-MM-DD.csv.gz (Cordiez and Vea; Disco and Toledo are collected there but never counted:
# Disco has the same owner as Jumbo and Vea, and 98% of Toledo's prices never change).

import csv
import gzip
import json
import os

EXTRA_FROM = "2026-12-01"
EXTRA_SHOPS = {"Cordiez", "Vea"}
NO_REGULAR = {"Jumbo", "Vea"}
NO_PAID = {"Coto"}
COTO_STORE = "200"


def _number(x):
    try:
        v = float(x)
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def rows(date, all_extra=False):
    """Every saved row of that day, with Cordiez and Vea from data-extra/ (all its shops with all_extra, for counting)."""
    with gzip.open(f"data/{date}.csv.gz", "rt", newline="", encoding="utf-8") as f:
        yield from csv.DictReader(f)
    p = f"data-extra/{date}.csv.gz"
    # Cordiez and Vea are read on every day that has their file (collected since 11 Nov 2026), so their November
    # prices can be the "before" side of December's month-against-month report (Ramon's OK, 6 Dec 2026).
    # They still only COUNT from their from_date in basket.csv (2026-12-01), like every other product.
    if os.path.exists(p):
        with gzip.open(p, "rt", newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if all_extra or r["shop"] in EXTRA_SHOPS:
                    yield r


def kinds(r):
    """The prices of an in-stock row that the index uses: {"paid": ..., "regular": ...} (either can be missing)."""
    if r.get("available") != "True":
        return {}
    if r["shop"] in NO_PAID:  # Coto
        try:
            v = _number((json.loads(r.get("extra") or "{}").get("stores") or {}).get(COTO_STORE))
        except ValueError:
            v = None
        return {"regular": v} if v else {}
    paid = _number(r.get("price"))
    if not paid:
        return {}
    if r["shop"] in NO_REGULAR:
        return {"paid": paid}
    return {"paid": paid, "regular": _number(r.get("list_price")) or paid}
