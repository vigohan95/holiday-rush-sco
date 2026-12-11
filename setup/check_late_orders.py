"""Compare /holidayrush/api/sales/late with late_orders.py on the same CSVs, order by order.

    python3 setup/check_late_orders.py --dataset <csv dir> --base http://localhost:52773

Every field of every late order has to match on three as-of dates. 12-11 is the snapshot;
on 12-20 more lots are inside the 21-day window, so split and wait show up too.
"""
import argparse, base64, json, sys, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from late_orders import from_csv  # noqa: E402


def fetch(base, auth, path):
    req = urllib.request.Request(f"{base}/holidayrush/api/{path}")
    req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--base", default="http://localhost:52773")
    ap.add_argument("--auth", default="sam:holiday")
    a = ap.parse_args()
    bad = 0
    for d in ["2026-12-08", "2026-12-11", "2026-12-20"]:
        ref = json.loads(json.dumps(from_csv(a.dataset, d)))
        api = fetch(a.base, a.auth, f"sales/late?asOf={d}")
        mine, theirs = {o["order"]: o for o in ref["orders"]}, {o["order"]: o for o in api["orders"]}
        diff = [k for k in sorted(set(mine) | set(theirs)) if mine.get(k) != theirs.get(k)]
        for k in diff[:5]:
            print("   ", k, "csv", json.dumps(mine.get(k))[:300], "| iris", json.dumps(theirs.get(k))[:300])
        same = not diff and [o["order"] for o in ref["orders"]] == [o["order"] for o in api["orders"]] \
            and {k: v for k, v in ref.items() if k != "orders"} == {k: v for k, v in api.items() if k != "orders"}
        adds_up = sum(api["counts"].values()) == api["lateOrders"] == len(api["orders"])
        bad += not (same and adds_up)
        print(f"{'ok ' if same and adds_up else 'BAD'} {d} {api['lateOrders']} late orders {json.dumps(api['counts'])}")
    late = fetch(a.base, a.auth, "sales/late")
    seen = fetch(a.base, a.auth, "overview")["sales"]["lateOrders"]
    ok = late["lateOrders"] == seen
    bad += not ok
    print(f"{'ok ' if ok else 'BAD'} default as-of: {late['lateOrders']} orders here, {seen} on the overview")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
