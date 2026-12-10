"""Compare /holidayrush/api/supplier/scorecard and /supplier/leadtimes with supplier_kpi.py on the same CSVs.

Checks every field for every supplier on several as-of dates, not only the
12-11 snapshot, so the time-travel rules (not shipped yet / still in transit /
overdue) get exercised too.

    python3 setup/check_supplier.py --dataset ../dataset --base http://localhost:52773
"""
import argparse, base64, json, sys, urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from supplier_kpi import lead_times, po_risk, scorecard  # noqa: E402

FIELDS = ["delivered", "onTime", "onTimePct", "recentOnTimePct", "avgDaysLate",
          "worstDaysLate", "overdueInTransit", "posAffected", "poValueAffected"]


LEAD_FIELDS = ["receipts", "avgDays", "medianDays", "p90Days", "maxDays"]
RISK_FIELDS = ["po", "supplier", "promiseFrom", "alreadyLate", "daysPastPromise", "value", "placed", "promised", "p90Days", "n", "expected", "daysOver", "reason"]


def fetch(base, auth, as_of, route="scorecard", key="suppliers"):
    req = urllib.request.Request(f"{base}/holidayrush/api/supplier/{route}?asOf={as_of}")
    req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
    with urllib.request.urlopen(req) as r:
        return json.load(r)[key]


def num(v):
    return None if v in ("", None) else float(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--base", default="http://localhost:52773")
    ap.add_argument("--auth", default="superuser:SYS")
    a = ap.parse_args()
    dates = [date(2026, 11, 25), date(2026, 12, 1), date(2026, 12, 3), date(2026, 12, 11), date(2027, 1, 31)]
    bad = 0
    for d in dates:
        ref = {r["supplier"]: r for r in scorecard(a.dataset, d)}
        api = {r["supplier"]: r for r in fetch(a.base, a.auth, d.isoformat())}
        if set(ref) != set(api):
            print(d, "supplier sets differ", sorted(ref), sorted(api)); bad += 1; continue
        if [r["supplier"] for r in scorecard(a.dataset, d)] != [r["supplier"] for r in fetch(a.base, a.auth, d.isoformat())]:
            print(d, "order differs"); bad += 1
        for s in ref:
            for f in FIELDS:
                if num(ref[s][f]) != num(api[s][f]):
                    print(d, s, f, "python", ref[s][f], "iris", api[s][f]); bad += 1
        worst = min(ref.values(), key=lambda r: (r["onTimePct"] is None, r["onTimePct"] or 0))
        print(d, f"{len(ref)} suppliers, worst {worst['supplier']} {worst['onTimePct']}% on time,",
              f"{sum(r['overdueInTransit'] for r in ref.values())} overdue in transit")
        # lead times come from HolidayRush.LeadTime, an Embedded Python method
        lref = lead_times(a.dataset, d)
        lapi = fetch(a.base, a.auth, d.isoformat(), "leadtimes")
        if [r["supplier"] for r in lref] != [r["supplier"] for r in lapi]:
            print(d, "lead times: supplier lists differ", [r["supplier"] for r in lref], [r["supplier"] for r in lapi]); bad += 1
        else:
            for x, y in zip(lref, lapi):
                for f in LEAD_FIELDS:
                    if num(x[f]) != num(y[f]):
                        print(d, x["supplier"], "lead", f, "python", x[f], "iris", y[f]); bad += 1
        print(d, f"lead times: {sum(r['receipts'] for r in lref)} receipts across {len(lref)} suppliers")
        # p90 risk on open POs, also Embedded Python (HolidayRush.LeadTime.AtRiskJSON); order matters, it is worst first
        rref = po_risk(a.dataset, d)
        rapi = fetch(a.base, a.auth, d.isoformat(), "porisk", "pos")
        if len(rref) != len(rapi):
            print(d, "p90 risk: python", len(rref), "POs, iris", len(rapi)); bad += 1
        for x, y in zip(rref, rapi):
            for f in RISK_FIELDS:
                if (num(x[f]) != num(y[f])) if f in ("value", "p90Days", "n", "daysOver", "daysPastPromise") else (x[f] != y[f]):
                    print(d, x["po"], "risk", f, "python", x[f], "iris", y[f]); bad += 1
        print(d, f"p90 risk: {len(rref)} open POs flagged, {sum(r['alreadyLate'] for r in rref)} already past the promise")
    print("mismatches:", bad)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
