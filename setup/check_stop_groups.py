"""Compare /holidayrush/api/sales/groups with stop_groups.py on the same CSVs, group by group.

    python3 setup/check_stop_groups.py --dataset <csv dir> --base http://localhost:52773

Every group (stops, diameter, orders, units, picks) has to match at 45 and 50 km on three as-of dates,
and bad limits have to come back 400.
"""
import argparse, base64, csv, json, sys, urllib.error, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from late_orders import from_csv  # noqa: E402
from stop_groups import group_orders, parse_coords  # noqa: E402


def fetch(base, auth, path):
    req = urllib.request.Request(f"{base}/holidayrush/api/{path}")
    req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--base", default="http://localhost:52773")
    ap.add_argument("--auth", default="sam:holiday")
    a = ap.parse_args()

    def rows(name):
        with (Path(a.dataset) / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    coords = {r["ID"]: parse_coords(r["Coordinates"]) for r in rows("locations") if r.get("Coordinates")}
    ship_to = {r["ID"]: r["ShipTo"] for r in rows("salesOrders")}
    bad = 0
    for d in ["2026-12-08", "2026-12-11", "2026-12-20"]:
        report = json.loads(json.dumps(from_csv(a.dataset, d)))
        for limit in (45, 50):
            ref = group_orders(report, ship_to, coords, limit)
            status, api = fetch(a.base, a.auth, f"sales/groups?asOf={d}&limitKm={limit}")
            same = status == 200 and api["asOf"] == ref["asOf"] and float(api["limitKm"]) == limit \
                and api["groups"] == ref["groups"]
            if not same and api:
                for g, h in zip(ref["groups"], api["groups"]):
                    if g != h:
                        print("    csv", json.dumps(g)[:300], "| iris", json.dumps(h)[:300])
                        break
            bad += not same
            n = len(api["groups"]) if api else "-"
            orders = sum(len(g["orders"]) for g in api["groups"]) if api else "-"
            print(f"{'ok ' if same else 'BAD'} {d} {limit} km: {n} groups, {orders} orders")
    for q in ("limitKm=-1", "limitKm=abc", "limitKm=nan", "asOf=2026-13-40"):
        status, _ = fetch(a.base, a.auth, "sales/groups?" + q)
        bad += status != 400
        print(f"{'ok ' if status == 400 else 'BAD'} {q} -> {status}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
