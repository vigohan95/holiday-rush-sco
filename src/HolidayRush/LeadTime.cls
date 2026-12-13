/// Supplier lead times, purchase order placed to shipment received, in Embedded Python.
/// One receipt is one purchase order arriving on one shipment: calendar days from the PO's
/// orderPlacedDate to the shipment's actualTimeOfArrival, counted only when it arrived on or before asOf.
/// supplier_kpi.lead_times() computes the same thing from the CSVs; setup/check_supplier.py
/// compares the two per supplier on several as-of dates.
Class HolidayRush.LeadTime
{

/// JSON array, one object per supplier: receipts, avgDays, medianDays, p90Days (nearest rank), maxDays.
ClassMethod BySupplierJSON(asOf As %String) As %String [ Language = python ]
{
import datetime, json, iris

def half_up(x):
    # IRIS $FNUMBER and the CSV reference both round half up; Python's round() doesn't
    from decimal import Decimal, ROUND_HALF_UP
    return float(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

cutoff = datetime.date.fromisoformat(asOf)
rows = iris.sql.exec(
    "SELECT DISTINCT %EXACT(s.supplierId), %EXACT(s.uid), %EXACT(l.purchaseOrderId),"
    " TO_CHAR(p.orderPlacedDate, 'YYYY-MM-DD'), TO_CHAR(s.actualTimeOfArrival, 'YYYY-MM-DD')"
    " FROM SC_Data.SupplyShipmentLine l"
    " JOIN SC_Data.SupplyShipment s ON s.uid = l.supplyShipmentId"
    " JOIN SC_Data.PurchaseOrder p ON p.uid = l.purchaseOrderId"
    " WHERE s.actualTimeOfArrival IS NOT NULL")
by = {}
for sup, _shp, _po, placed, arrived in rows:
    got = datetime.date.fromisoformat(arrived)
    if got > cutoff:
        continue
    by.setdefault(sup, []).append((got - datetime.date.fromisoformat(placed)).days)
out = []
for sup in sorted(by):
    d = sorted(by[sup])
    n = len(d)
    out.append({"supplier": sup, "receipts": n, "avgDays": half_up(sum(d) / n),
                "medianDays": d[n // 2] if n % 2 else (d[n // 2 - 1] + d[n // 2]) / 2,
                "p90Days": d[-(-9 * n // 10) - 1], "maxDays": d[-1]})
return json.dumps(out)
}

ClassMethod BySupplier(asOf As %String) As %DynamicArray
{
    quit [].%FromJSON(..BySupplierJSON(asOf))
}

/// Open purchase orders that need a look: due today or later with placed + the supplier's p90 lead time past the promise,
/// or already past the promise whatever the p90 said (alreadyLate). Those due today or later first, worst margin first.
/// Open: placed on or before asOf, nothing it rode on arrived by then. The promise is the earliest
/// committedTimeOfArrival of its shipments already on the road by asOf, else the PO's requestedDeliveryDate.
/// The p90 call needs at least minN receipts for the supplier.
/// supplier_kpi.po_risk() is the CSV reference.
ClassMethod AtRiskJSON(asOf As %String, minN As %Integer = 5) As %String [ Language = python ]
{
import datetime, json, iris
from decimal import Decimal, ROUND_HALF_UP

day = lambda v: datetime.date.fromisoformat(v) if v else None
cutoff = day(asOf)
stats = {r["supplier"]: r for r in json.loads(iris.cls("HolidayRush.LeadTime").BySupplierJSON(asOf))}
# DISTINCT folds strings to upper case in IRIS; %EXACT keeps the ids matching PurchaseOrder.uid
ships = {}
for po, shipped, arrived, committed, _uid in iris.sql.exec(
        "SELECT DISTINCT %EXACT(l.purchaseOrderId), TO_CHAR(s.actualShipDate, 'YYYY-MM-DD'),"
        " TO_CHAR(s.actualTimeOfArrival, 'YYYY-MM-DD'), TO_CHAR(s.committedTimeOfArrival, 'YYYY-MM-DD'), %EXACT(s.uid)"
        " FROM SC_Data.SupplyShipmentLine l JOIN SC_Data.SupplyShipment s ON s.uid = l.supplyShipmentId"):
    ships.setdefault(po, []).append((day(shipped), day(arrived), day(committed)))
out = []
for po, sup, placed, requested, value in iris.sql.exec(
        "SELECT uid, supplierId, TO_CHAR(orderPlacedDate, 'YYYY-MM-DD'), TO_CHAR(requestedDeliveryDate, 'YYYY-MM-DD'), orderValue"
        " FROM SC_Data.PurchaseOrder"):
    placed = day(placed)
    if placed is None or placed > cutoff:
        continue
    mine = ships.get(po, [])
    if any(a and a <= cutoff for _, a, _ in mine):
        continue
    rolling = [c for s, _, c in mine if s and s <= cutoff and c]
    promised, src = (min(rolling), "committed") if rolling else (day(requested), "requested")
    if promised is None:
        continue
    st = stats.get(sup) or {}
    n = st.get("receipts", 0)
    bench = placed + datetime.timedelta(days=st["p90Days"]) if st and n >= int(minN) else None
    over = (bench - promised).days if bench else None
    past = max((cutoff - promised).days, 0)
    # due today or later: listed only when the p90 benchmark is past the promise; already overdue: always listed
    if not past and not (over and over > 0):
        continue
    # an overdue PO is a fact, not a p90 risk; "requested" means no truck is on the road yet
    reason = (f"promised {promised}, {past}d ago, nothing received" + (", not shipped" if src == "requested" else "")
              + (f" (p90 benchmark {bench}, n={n})" if bench else "") if past else
              f"placed {placed} + p90 {st['p90Days']}d (n={n}) = benchmark {bench}, {over}d after the promise {promised}")
    out.append({"po": po, "supplier": sup, "promiseFrom": src, "alreadyLate": past > 0, "daysPastPromise": past,
                "value": float(Decimal(repr(float(value or 0))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                "placed": placed.isoformat(), "promised": promised.isoformat(), "p90Days": st["p90Days"] if bench else None,
                "n": n, "expected": bench.isoformat() if bench else None, "daysOver": over, "reason": reason})
out.sort(key=lambda r: (r["alreadyLate"], -(r["daysPastPromise"] or r["daysOver"]), r["supplier"], r["po"]))
return json.dumps(out)
}

ClassMethod AtRisk(asOf As %String) As %DynamicArray
{
    quit [].%FromJSON(..AtRiskJSON(asOf))
}

}
