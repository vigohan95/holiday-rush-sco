"""Check the native IRIS BI dashboard against the contest CSVs alone.

    python3 setup/check_bi.py --dataset <csv dir> --base http://localhost:52773

Goes through IRIS BI's own REST API (/api/deepsee/v1/SC), the same engine the User Portal
uses: the dashboard is listed, each of its five pivots runs, every pivot cell that has a
CSV counterpart matches it, a drillthrough from "late orders" returns the 93 orders
themselves, and the open-issues KPI lists the supplier issues.
"""
import argparse, base64, json, os, re, sys, urllib.error, urllib.request
from collections import defaultdict
from datetime import datetime
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import humidity  # noqa: E402
from check_overview import SNAPSHOT, WAREHOUSE, rows, shelf  # noqa: E402
from supplier_kpi import _ts, days_late, status  # noqa: E402

DASHBOARD = "HolidayRush/Warehouse LOC-WARE-001"
MEASURES = {"Shipments", "Hours"}


class Bi:
    def __init__(self, base, auth):
        self.url = base.rstrip("/") + "/api/deepsee/v1/SC"
        self.auth = "Basic " + base64.b64encode(auth.encode()).decode()

    def post(self, path, body):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": self.auth, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                d = json.load(r)
        except urllib.error.HTTPError as e:
            sys.exit(f"{path} returned {e.code}: {e.read()[:300]}")
        err = (d.get("Info") or {}).get("Error")
        if err:
            sys.exit(f"{path} {body}: {err}")
        return d["Result"]

    def pivot(self, name):
        """{row label: [cell values]} plus the column labels."""
        r = self.post("/Data/PivotExecute", {"PIVOT": f"HolidayRush/{name}.pivot"})
        # a crossjoin column is (member, measure) in either order; keep the member's name
        cols = [" ".join(m["Name"] for m in t["Members"] if m["Name"] not in MEASURES) or t["Members"][0]["Name"]
                for t in r["Axes"][0]["Tuples"]]
        rws = [" ".join(m["Name"] for m in t["Members"]) for t in r["Axes"][1]["Tuples"]]
        cells = [c.get("ValueLogical") for c in r["CellData"]]
        n = len(cols)
        # a duplicated or dropped tuple would otherwise shift every cell after it
        if len(set(cols)) != n or len(set(rws)) != len(rws) or len(cells) != n * len(rws):
            sys.exit(f"{name}: {len(rws)} rows x {n} columns but {len(cells)} cells, or repeated labels: {rws} {cols}")
        return cols, {rw: cells[i * n:(i + 1) * n] for i, rw in enumerate(rws)}


def num(v):
    return 0 if v in ("", None) else v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--base", default="http://localhost:52773")
    ap.add_argument("--auth", default="superuser:SYS")
    ap.add_argument("--supplier-issues", action="store_true",
                    help="also require the 6 supplier issues a default alert run on 12-11 opens")
    a = ap.parse_args()
    bi, bad = Bi(a.base, a.auth), 0

    def same(what, got, want):
        nonlocal bad
        ok = got == want
        bad += not ok
        if isinstance(want, (list, dict)) and len(want) > 10:
            got, want = f"{len(got)} rows", f"{len(want)} rows" + ("" if ok else ", not the same set")
        print(f"   {'ok ' if ok else 'BAD'} {what}: BI {got}  reference {want}")

    names = {d["fullName"] for d in bi.post("/Info/Dashboards", {})["Dashboards"]}
    same("dashboard in the BI library", DASHBOARD in names, True)

    # Task 1: shipments per supplier, on-time rate, days late, worst
    sup = {r["ID"]: r["Name"] for r in rows(a.dataset, "suppliers.csv")}
    acc = defaultdict(lambda: {"n": 0, "on": 0, "del": 0, "days": 0, "worst": 0, "st": defaultdict(int)})
    for r in rows(a.dataset, "supplyShipments.csv"):
        c, act, sh = _ts(r["CommittedDeliveryDate"]), _ts(r["DeliveryDate"]), _ts(r["ShipDate"])
        st = status(c, act, sh, SNAPSHOT)
        s = acc[sup[r["SupplierId"]]]
        s["n"] += 1
        s["st"][st] += 1
        if st in ("OnTime", "Late"):
            s["del"] += 1
            s["on"] += st == "OnTime"
        d = days_late(st, c, act, SNAPSHOT)
        s["days"] += d
        s["worst"] = max(s["worst"], d)
    _, piv = bi.pivot("Supplier scorecard")
    same("suppliers in scorecard", sorted(piv), sorted(acc))
    for name, s in sorted(acc.items()):
        rate, n, days, worst = piv.get(name, [None] * 4)
        same(f"{name}: on-time, shipments, days late, worst",
             (round(rate, 6), n, days, worst), (round(s["on"] / s["del"], 6), s["n"], s["days"], s["worst"]))
    cols, piv = bi.pivot("Shipments by status")
    # fixed, not taken from the pivot: a missing or extra all-zero column must fail
    same("status columns", sorted(cols), ["Late", "OnTime", "OnTrack", "Overdue"])
    got = {(rw, col): num(v) for rw, vals in piv.items() for col, v in zip(cols, vals)}
    want = {(name, col): s["st"].get(col, 0) for name, s in acc.items()
            for col in ("Late", "OnTime", "OnTrack", "Overdue")}
    same("shipments by supplier x status (24 cells)", got, want)

    # Task 2: lots and units by shelf state
    lots, units = defaultdict(int), defaultdict(Decimal)
    for r in rows(a.dataset, "productInventory.csv"):
        if r["LocationId"] == WAREHOUSE:
            k = shelf(Decimal(r["Quantity"]), r["ExpirationDate"])
            lots[k] += 1
            units[k] += Decimal(r["Quantity"])
    _, piv = bi.pivot("Inventory by shelf state")
    same("lots, units by shelf state", {k: (v[0], num(v[1])) for k, v in piv.items()},
         {k: (lots[k], float(units[k])) for k in lots})

    # Task 4: late sales orders, and drill from the pivot to the orders
    late = [o for o in rows(a.dataset, "salesOrders.csv") if o["Status"].upper() in ("OPEN", "PARTIALSHIP")
            and o["CommittedShipDate"] and datetime.fromisoformat(o["CommittedShipDate"]).date() < SNAPSHOT]
    by = defaultdict(lambda: [0, Decimal(0)])
    for o in late:
        by[o["CustomerId"]][0] += 1
        by[o["CustomerId"]][1] += Decimal(o["OrderValue"])
    _, piv = bi.pivot("Late sales orders")
    same("late orders by customer", {k: (v[0], round(v[1], 2)) for k, v in piv.items()},
         {k: (v[0], float(v[1])) for k, v in by.items()})
    same("late orders total", (sum(v[0] for v in piv.values()), round(sum(v[1] for v in piv.values()), 2)),
         (len(late), float(sum(Decimal(o["OrderValue"]) for o in late))))
    dr = bi.post("/Data/MDXDrillthrough", {"MDX": "DRILLTHROUGH SELECT FROM [HolidayRushSalesOrders] "
                                                  "WHERE [ShipState].[H1].[ShipState].&[Late]"})
    got = sorted(r["uid"] for r in dr["children"]) if "children" in dr else sorted(
        r.get("uid") for r in dr.get("Listing", []))
    same("drillthrough: the late orders themselves", got, sorted(o["ID"] for o in late))

    # Task 3: replay hours per humidity band, per week
    rd = humidity.load_csv(os.path.join(HERE, "..", "dataset", "humidity_LOC-WARE-001.csv"))
    damp = sum(humidity.zone_rh(r["dew"]) >= humidity.LIMIT for r in rd)
    cols, piv = bi.pivot("Damp hours by week")
    same("humidity band columns", sorted(cols), ["Damp", "Dry"])
    tot = defaultdict(int)
    for vals in piv.values():
        for col, v in zip(cols, vals):
            tot[col] += num(v)
    same("replay hours, damp hours", (sum(tot.values()), tot.get("Damp", 0)), (len(rd), damp))
    # per ISO week, so hours landing in the wrong week (the 2026-W53 / 2027-W01 turn above all) fail
    wk = defaultdict(lambda: {"Damp": 0, "Dry": 0})
    for r in rd:
        y, w, _ = r["at"].isocalendar()
        wk[(y, w)]["Damp" if humidity.zone_rh(r["dew"]) >= humidity.LIMIT else "Dry"] += 1

    def week(label):  # "W47 2026" / "2026W47" / "47-2026": a 4-digit year and a 1-2 digit week
        y = re.search(r"(?<!\d)(\d{4})(?!\d)", label)
        w = re.search(r"(?<!\d)(\d{1,2})(?!\d)", label.replace(y.group(1), " ") if y else label)
        return (int(y.group(1)), int(w.group(1))) if y and w else label

    same("replay hours per ISO week x band", {week(rw): {c: num(v) for c, v in zip(cols, vals)} for rw, vals in piv.items()},
         {k: dict(v) for k, v in wk.items()})

    # open issues, as an IRIS BI KPI
    series = bi.post("/Data/KPIExecute", {"KPI": "HolidayRushOpenIssues"})["Series"]
    got = sorted((s["seriesName"], s["Target"]) for s in series if s["Kpi"] == "HolidayRushSupplierOnTime")
    if a.supplier_issues:
        # every supplier is under the 80% target on 12-11 (worst 55.6%, best 67.0%)
        # uid is HR-<supplier>-20261211, with -2, -3 if an earlier one was closed that day
        same("open issues KPI: supplier issues", sorted((u.startswith(f"HR-{t.split()[-1]}-20261211"), t) for u, t in got),
             sorted((True, f"Supplier {sid}") for sid in sup))
    else:
        print(f"   open issues KPI: {len(series)} rows, supplier issues {got}")
    if bad:
        sys.exit(f"{bad} BI checks failed")
    print("   BI checks all passed")


if __name__ == "__main__":
    main()
