"""Task 1 reference: on-time delivery by supplier, from the contest CSVs alone.

Same definitions as HolidayRush.SupplierKpi so the IRIS numbers can be checked
against something that never touched IRIS:

- "Promised" is the shipment's committedTimeOfArrival (CommittedDeliveryDate).
- A delivered shipment is on time when it arrives no more than 8 hours after the
  promise. 8 hours is the band SCO's own SupplyShipmentCube uses for OnTime, so
  our rate agrees with the stock cube on delivered shipments.
- Time travel: a shipment counts only if it shipped on or before the as-of date,
  and counts as delivered only if it arrived on or before that date. Otherwise it
  is still in transit; in transit past the promised date is "overdue".
- Days late are calendar days between promised and actual (or as-of, if overdue).
- A purchase order is "affected" when any of its lines rode on a late or overdue
  shipment; its value comes from purchaseOrders.OrderValue.
"""
import csv
from decimal import ROUND_HALF_UP, Decimal
from collections import defaultdict
from datetime import date, datetime, timedelta

ON_TIME_HOURS = 8
RECENT_DAYS = 14


def _r(x, places):
    """Half-up, like IRIS $FNUMBER; Python round() would give 2.12 for 2.125."""
    return float(Decimal(repr(x)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _ts(s):
    s = (s or "").strip()
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S") if s else None


def _rows(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def status(committed, actual, shipped, as_of):
    """One of OnTime, Late, Overdue, OnTrack, NotShipped."""
    if shipped is None or shipped.date() > as_of:
        return "NotShipped"
    if actual is not None and actual.date() <= as_of:
        return "Late" if (actual - committed) > timedelta(hours=ON_TIME_HOURS) else "OnTime"
    return "Overdue" if committed.date() < as_of else "OnTrack"


def days_late(st, committed, actual, as_of):
    if st == "Late":
        return (actual.date() - committed.date()).days
    if st == "Overdue":
        return (as_of - committed.date()).days
    return 0


def scorecard(dataset, as_of=date(2026, 12, 11)):
    sup = {r["ID"]: r for r in _rows(f"{dataset}/suppliers.csv")}
    po_value = {r["ID"]: float(r["OrderValue"] or 0) for r in _rows(f"{dataset}/purchaseOrders.csv")}
    po_of = defaultdict(set)
    for r in _rows(f"{dataset}/supplyShipmentLines.csv"):
        po_of[r["ShipmentId"]].add(r["OrderId"])

    acc = defaultdict(lambda: {"delivered": 0, "onTime": 0, "lateDays": [], "overdue": 0,
                               "recentDelivered": 0, "recentOnTime": 0, "pos": set()})
    for r in _rows(f"{dataset}/supplyShipments.csv"):
        committed, actual, shipped = _ts(r["CommittedDeliveryDate"]), _ts(r["DeliveryDate"]), _ts(r["ShipDate"])
        st = status(committed, actual, shipped, as_of)
        a = acc[r["SupplierId"]]
        if st in ("OnTime", "Late"):
            a["delivered"] += 1
            a["onTime"] += st == "OnTime"
            if (as_of - committed.date()).days < RECENT_DAYS:
                a["recentDelivered"] += 1
                a["recentOnTime"] += st == "OnTime"
        if st == "Late":
            a["lateDays"].append(days_late(st, committed, actual, as_of))
        if st == "Overdue":
            a["overdue"] += 1
        if st in ("Late", "Overdue"):
            a["pos"] |= po_of[r["ID"]]

    out = []
    for sid, a in acc.items():
        pct = lambda n, d: _r(100.0 * n / d, 1) if d else None
        out.append({
            "supplier": sid, "name": sup[sid]["Name"], "type": sup[sid]["Type"],
            "delivered": a["delivered"], "onTime": a["onTime"],
            "onTimePct": pct(a["onTime"], a["delivered"]),
            "recentOnTimePct": pct(a["recentOnTime"], a["recentDelivered"]),
            "avgDaysLate": _r(sum(a["lateDays"]) / len(a["lateDays"]), 2) if a["lateDays"] else 0,
            "worstDaysLate": max(a["lateDays"], default=0),
            "overdueInTransit": a["overdue"],
            "posAffected": len(a["pos"]),
            "poValueAffected": _r(sum(po_value.get(p, 0) for p in a["pos"]), 2),
        })
    out.sort(key=lambda x: (x["onTimePct"] is None, x["onTimePct"], x["supplier"]))
    return out


def lead_stats(days):
    """count, mean, median, p90 (nearest rank) and max of whole-day lead times."""
    if not days:
        return {"receipts": 0, "avgDays": None, "medianDays": None, "p90Days": None, "maxDays": None}
    d = sorted(days)
    n = len(d)
    mid = d[n // 2] if n % 2 else (d[n // 2 - 1] + d[n // 2]) / 2
    return {"receipts": n, "avgDays": _r(sum(d) / n, 2), "medianDays": mid,
            "p90Days": d[-(-9 * n // 10) - 1], "maxDays": d[-1]}


def lead_times(dataset, as_of=date(2026, 12, 11)):
    """Order-to-receipt lead time per supplier, the reference for HolidayRush.LeadTime.

    One receipt is one purchase order arriving on one shipment: calendar days from the
    PO's PlacedDate to the shipment's DeliveryDate. Only shipments that arrived on or
    before as_of count, so a later as-of never changes an earlier receipt.
    """
    placed = {r["ID"]: date.fromisoformat(r["PlacedDate"]) for r in _rows(f"{dataset}/purchaseOrders.csv")}
    arrived = {}
    for r in _rows(f"{dataset}/supplyShipments.csv"):
        a = _ts(r["DeliveryDate"])
        if a is not None and a.date() <= as_of:
            arrived[r["ID"]] = (r["SupplierId"], a.date())
    pairs = {(l["ShipmentId"], l["OrderId"]) for l in _rows(f"{dataset}/supplyShipmentLines.csv")
             if l["ShipmentId"] in arrived and l["OrderId"] in placed}
    by = defaultdict(list)
    for shp, po in pairs:
        sup, a = arrived[shp]
        by[sup].append((a - placed[po]).days)
    return [{"supplier": s, **lead_stats(by[s])} for s in sorted(by)]


MIN_SAMPLES = 5


def p90_risk(placed, promised, p90, n, min_n=MIN_SAMPLES):
    """None unless placed + the supplier's p90 lead time (the benchmark) lands after the promise.

    Landing on the promise day is fine. Under min_n receipts the p90 means little, so no call.
    It is tail risk from history, not a forecast for this PO.
    """
    if p90 is None or n < min_n:
        return None
    expected = placed + timedelta(days=p90)
    over = (expected - promised).days
    if over <= 0:
        return None
    return {"placed": placed.isoformat(), "promised": promised.isoformat(), "p90Days": p90, "n": n,
            "expected": expected.isoformat(), "daysOver": over,
            "reason": f"placed {placed} + p90 {p90}d (n={n}) = benchmark {expected}, {over}d after the promise {promised}"}


def po_risk(dataset, as_of=date(2026, 12, 11)):
    """Open purchase orders that need a look: due today or later with the supplier's p90 benchmark past the
    promise, or already past the promise (listed whatever the p90 said, marked alreadyLate).

    The reference for HolidayRush.LeadTime.AtRiskJSON. Open as of as_of: placed on or before it
    and no shipment carrying it arrived on or before it. The promise is the earliest
    CommittedDeliveryDate of its shipments already on the road by as_of; before any ship,
    the PO's own RequestedDeliveryDate. p90 and n are that supplier's lead times as of as_of.
    """
    stats = {r["supplier"]: r for r in lead_times(dataset, as_of)}
    ships = {r["ID"]: r for r in _rows(f"{dataset}/supplyShipments.csv")}
    of = defaultdict(list)
    for l in _rows(f"{dataset}/supplyShipmentLines.csv"):
        if l["ShipmentId"] in ships:
            of[l["OrderId"]].append(ships[l["ShipmentId"]])
    out = []
    for po in _rows(f"{dataset}/purchaseOrders.csv"):
        placed = date.fromisoformat(po["PlacedDate"][:10])
        if placed > as_of:
            continue
        mine = of[po["ID"]]
        if any(_ts(s["DeliveryDate"]) and _ts(s["DeliveryDate"]).date() <= as_of for s in mine):
            continue
        rolling = [_ts(s["CommittedDeliveryDate"]).date() for s in mine
                   if _ts(s["ShipDate"]) and _ts(s["ShipDate"]).date() <= as_of and _ts(s["CommittedDeliveryDate"])]
        promised, src = (min(rolling), "committed") if rolling else (date.fromisoformat(po["RequestedDeliveryDate"][:10]), "requested")
        st = stats.get(po["SupplierId"], {})
        p90, n = st.get("p90Days"), st.get("receipts", 0)
        past = max((as_of - promised).days, 0)
        if not past and not p90_risk(placed, promised, p90, n):
            continue
        bench = placed + timedelta(days=p90) if p90 is not None and n >= MIN_SAMPLES else None
        r = {"placed": placed.isoformat(), "promised": promised.isoformat(),
             "p90Days": p90 if bench else None, "n": n, "expected": bench.isoformat() if bench else None,
             "daysOver": (bench - promised).days if bench else None}
        # already overdue is a fact, not a p90 risk: say so; "requested" means no truck is on the road yet
        r["reason"] = (f"promised {promised}, {past}d ago, nothing received" + (", not shipped" if src == "requested" else "")
                       + (f" (p90 benchmark {bench}, n={n})" if bench else "") if past else
                       f"placed {placed} + p90 {p90}d (n={n}) = benchmark {bench}, {r['daysOver']}d after the promise {promised}")
        out.append({"po": po["ID"], "supplier": po["SupplierId"], "promiseFrom": src,
                    "alreadyLate": past > 0, "daysPastPromise": past, "value": _r(float(po["OrderValue"] or 0), 2), **r})
    # due today or later first (the ones a call can still save), worst margin first; then the overdue, oldest first
    out.sort(key=lambda r: (r["alreadyLate"], -(r["daysPastPromise"] or r["daysOver"]), r["supplier"], r["po"]))
    return out



def alert_reasons(row, risk_rows, threshold, overdue_min, risk_min):
    """What HolidayRush.SupplierAlerts.Breach finds for one scorecard row; {} means fine."""
    mine = [r for r in risk_rows if r["supplier"] == row["supplier"]]
    p90 = sum(not r["alreadyLate"] for r in mine)
    unshipped = sum(r["alreadyLate"] and r["promiseFrom"] == "requested" for r in mine)
    why = {}
    if row["onTimePct"] not in ("", None) and row["onTimePct"] < threshold:
        why["onTime"] = row["onTimePct"]
    if row["overdueInTransit"] >= overdue_min:
        why["overdue"] = row["overdueInTransit"]
    # in-transit loads are counted above; a PO past its promise with no truck yet is not, so it gets its own line
    if unshipped >= overdue_min:
        why["unshipped"] = unshipped
    if p90 >= risk_min:
        why["p90"] = p90
    return why


def decide(issue, why):
    """(action, issue state) for one run. An issue raised by p90 risk alone needs two clean runs in a
    row to close, so a count bobbing around riskMin doesn't close and reopen it every run."""
    if why:
        return ("open" if issue is None else "refresh"), {"p90Only": set(why) == {"p90"}, "cleanRuns": 0}
    if issue is None:
        return "none", None
    if issue["p90Only"] and issue["cleanRuns"] < 1:
        return "hold", {**issue, "cleanRuns": issue["cleanRuns"] + 1}
    return "close", None


if __name__ == "__main__":
    import json, sys
    d = sys.argv[1]
    a = date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date(2026, 12, 11)
    print(json.dumps(scorecard(d, a), indent=1))
