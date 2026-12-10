"""Compare /holidayrush/api/lot/plan with the pure-Python rule on the same CSV.

Runs several as-of dates, including ones that put a lot exactly on day 21/22,
so the boundary is exercised and not just the contest snapshot date.

    python check_api.py --csv dataset/productInventory.csv --base http://localhost:52773
"""
import argparse, base64, csv, json, sys, urllib.request
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lot_selection import lots_from_inventory_rows, next_shippable_lot  # noqa: E402


def fetch(base, auth, as_of, location):
    q = f"asOf={as_of}&" if as_of else ""
    req = urllib.request.Request(f"{base}/holidayrush/api/lot/plan?{q}location={location}")
    req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
    with urllib.request.urlopen(req) as r:
        return {row["item"]: (row["lot"] or {}).get("lotId") for row in json.load(r)["plan"]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--base", default="http://localhost:52773")
    ap.add_argument("--auth", default="superuser:SYS")
    ap.add_argument("--location", default="LOC-WARE-001")
    a = ap.parse_args()
    with open(a.csv, newline="", encoding="utf-8-sig") as f:
        lots = list(lots_from_inventory_rows(csv.DictReader(f), a.location))
    skus = sorted({l.sku for l in lots})
    # snapshot date, today-ish, and for a few lots the dates that put them on day 21 and day 22
    dates = {date(2026, 12, 11), date(2026, 12, 3)}
    for l in sorted(lots, key=lambda l: l.expires_on)[:6]:
        d = l.expires_on.date()
        dates |= {d - timedelta(days=21), d - timedelta(days=22)}
    bad = 0
    for as_of in sorted(dates):
        api = fetch(a.base, a.auth, as_of.isoformat(), a.location)
        ref = {s: (lambda x: x.lot_id if x else None)(next_shippable_lot(lots, s, as_of)) for s in skus}
        diff = [s for s in skus if api.get(s) != ref[s]]
        bad += len(diff)
        print(f"{as_of} skus={len(skus)} shippable={sum(v is not None for v in ref.values())} mismatch={len(diff)} {diff[:5]}")
    # no asOf must mean the snapshot, whatever day the judges run this
    snap = fetch(a.base, a.auth, "2026-12-11", a.location)
    default = fetch(a.base, a.auth, None, a.location)
    same = default == snap
    print(f"no asOf == asOf=2026-12-11: {same}")
    bad += 0 if same else 1
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
