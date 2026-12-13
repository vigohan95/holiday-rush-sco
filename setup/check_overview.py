"""Check the Task 4 overview (what the dashboard draws) against the contest CSVs alone.

    python3 setup/check_overview.py --dataset <csv dir> --base http://localhost:52773

Lot shelf counts and units, the expiring-lots KPI, the supplier on-time KPI, late sales
orders and revenue by product are recomputed here from the CSVs and must match exactly.
The live damp-hours KPI depends on today's weather, so it is only checked for being there.
Also: /overview needs the login, the static dashboard page does not.
"""
import argparse, base64, csv, json, os, sys, urllib.error, urllib.request
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from supplier_kpi import po_risk, scorecard  # noqa: E402

SNAPSHOT = date(2026, 12, 11)
WAREHOUSE = "LOC-WARE-001"


def rows(dataset, name):
    with open(os.path.join(dataset, name), newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def shelf(qty, expires):
    if qty <= 0:
        return "OutOfStock"
    days = (datetime.fromisoformat(expires).date() - SNAPSHOT).days
    return "Shippable" if days > 21 else "Within21Days" if days >= 0 else "Expired"


def reference(dataset):
    lots, units = defaultdict(int), defaultdict(Decimal)
    for r in rows(dataset, "productInventory.csv"):
        if r["LocationId"] != WAREHOUSE:
            continue
        s = shelf(Decimal(r["Quantity"]), r["ExpirationDate"])
        lots[s] += 1
        units[s] += Decimal(r["Quantity"])
    orders = rows(dataset, "salesOrders.csv")
    late = [o for o in orders if o["Status"].upper() in ("OPEN", "PARTIALSHIP")
            and o["CommittedShipDate"] and datetime.fromisoformat(o["CommittedShipDate"]).date() < SNAPSHOT]
    placed = {o["ID"] for o in orders if datetime.fromisoformat(o["PlacedDate"]).date() <= SNAPSHOT}
    rev = defaultdict(Decimal)
    for line in rows(dataset, "salesOrderLines.csv"):
        if line["OrderId"] in placed:
            rev[line["ProductId"]] += Decimal(line["Value"])
    sup = scorecard(dataset, SNAPSHOT)
    risk = po_risk(dataset, SNAPSHOT)
    return {
        "lots": dict(lots), "units": {k: float(v) for k, v in units.items()},
        "expiringKpi": (lots["Within21Days"] + lots["Expired"], lots["Shippable"] + lots["Within21Days"] + lots["Expired"]),
        "onTimeKpi": (sum(r["onTime"] for r in sup), sum(r["delivered"] for r in sup)),
        "lateOrders": len(late), "lateValue": float(sum(Decimal(o["OrderValue"]) for o in late)),
        "poRisk": (sum(not r["alreadyLate"] for r in risk), sum(r["alreadyLate"] for r in risk),
                   round(float(sum(Decimal(str(r["value"])) for r in risk if not r["alreadyLate"])), 2),
                   [r["po"] for r in risk if not r["alreadyLate"]][:5]),
        "revenue": float(sum(rev.values())), "byProduct": {k: float(v) for k, v in rev.items()},
    }


def get(url, auth=None):
    req = urllib.request.Request(url)
    if auth:
        req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--base", default="http://localhost:52773")
    ap.add_argument("--auth", default="superuser:SYS")
    a = ap.parse_args()
    bad = 0

    def same(what, got, want):
        nonlocal bad
        ok = got == want
        bad += not ok
        print(f"   {'ok ' if ok else 'BAD'} {what}: overview {got}  reference {want}")

    same("overview without login", get(a.base + "/holidayrush/api/overview")[0], 401)
    same("dashboard page without login", get(a.base + "/holidayrush/ui/dashboard.html")[0], 200)
    code, body = get(a.base + "/holidayrush/api/overview?asOf=" + SNAPSHOT.isoformat(), a.auth)
    if code != 200:
        sys.exit(f"overview returned {code}: {body[:300]}")
    d = json.loads(body)
    ref = reference(a.dataset)
    kpi = {k["name"]: k for k in d["kpis"]}
    # the live damp-hours KPI needs the first weather pull to have landed, so it is reported, not required
    for name in ("HolidayRushSupplierOnTime", "HolidayRushExpiringLots"):
        same(f"{name} read from SCO", "error" not in kpi.get(name, {"error": 1}), True)
    same("expiring lots KPI raw/base", (kpi["HolidayRushExpiringLots"].get("raw"), kpi["HolidayRushExpiringLots"].get("base")), ref["expiringKpi"])
    same("on-time KPI raw/base", (kpi["HolidayRushSupplierOnTime"].get("raw"), kpi["HolidayRushSupplierOnTime"].get("base")), ref["onTimeKpi"])
    for s in ("Shippable", "Within21Days", "Expired", "OutOfStock"):
        same(f"lots {s}", (d["lots"]["lots"][s], d["lots"]["units"][s]), (ref["lots"].get(s, 0), ref["units"].get(s, 0)))
    same("late sales orders", (d["sales"]["lateOrders"], d["sales"]["lateValue"]), (ref["lateOrders"], round(ref["lateValue"], 2)))
    same("booked order value to date", d["sales"]["revenue"], round(ref["revenue"], 2))
    same("revenue by product", {p["item"]: p["revenue"] for p in d["sales"]["byProduct"]},
         {k: round(v, 2) for k, v in ref["byProduct"].items()})
    pr = d["poRisk"]
    same("POs due today or later at p90 risk (count, already late, value, worst 5)", (pr["count"], pr["alreadyLate"], pr["value"], [r["po"] for r in pr["worst"]]), ref["poRisk"])
    damp = kpi.get("HolidayRushDampHours", {})
    print(f"   live damp-hours KPI: {damp.get('raw')} of {damp.get('base')}" if "error" not in damp else f"   live damp-hours KPI not available yet: {damp.get('error')}")
    lp = d["weather"].get("lastPull") or {}
    print(f"   weather: last NWS pull {lp.get('atUtc', 'none')} ok={lp.get('ok')}; open issues {len(d['issues'])}")
    if bad:
        sys.exit(f"{bad} overview checks failed")
    print("   overview checks all passed")


if __name__ == "__main__":
    main()
