/// Task 1: on-time delivery by supplier.
/// "Promised" is committedTimeOfArrival. A delivered shipment is on time when it
/// lands at most 8 hours after the promise, the same band SCO's stock
/// SupplyShipmentCube uses, so our rate matches the product on delivered loads.
/// The stock cube fills a missing arrival with the server clock; Sam's "today" is
/// the 12-11 snapshot, so here everything is judged against an explicit as-of date
/// (default ^HolidayRush("asOf"), else 2026-12-11).
Class HolidayRush.SupplierKpi
{

Parameter ONTIMEHOURS = 8;

Parameter RECENTDAYS = 14;

ClassMethod DefaultAsOf() As %String
{
    quit $get(^HolidayRush("asOf"), "2026-12-11")
}

/// OnTime, Late, Overdue (in transit past the promise), OnTrack or NotShipped, as of a date.
ClassMethod Status(committed As %String, actual As %String, shipped As %String, asOf As %String = "") As %String
{
    set:asOf="" asOf = ..DefaultAsOf()
    set asOfH = $zdateh(asOf, 3)
    if (shipped = "") || (+$zdatetimeh(shipped, 3) > asOfH) quit "NotShipped"
    if (actual '= "") && (+$zdatetimeh(actual, 3) <= asOfH) {
        quit $select(..HoursBetween(committed, actual) > ..#ONTIMEHOURS: "Late", 1: "OnTime")
    }
    quit $select(+$zdatetimeh(committed, 3) < asOfH: "Overdue", 1: "OnTrack")
}

/// Calendar days late: promise to arrival, or promise to as-of while still in transit.
ClassMethod DaysLate(committed As %String, actual As %String, shipped As %String, asOf As %String = "") As %Integer
{
    set:asOf="" asOf = ..DefaultAsOf()
    set st = ..Status(committed, actual, shipped, asOf)
    if st = "Late" quit $zdatetimeh(actual, 3) - $zdatetimeh(committed, 3)
    if st = "Overdue" quit $zdateh(asOf, 3) - $zdatetimeh(committed, 3)
    quit 0
}

/// 1 on time, 0 late, "" when not delivered yet, so an AVG measure is the on-time rate.
ClassMethod OnTimeFlag(committed As %String, actual As %String, shipped As %String) As %String
{
    set st = ..Status(committed, actual, shipped)
    quit $case(st, "OnTime": 1, "Late": 0, : "")
}

ClassMethod HoursBetween(from As %String, to As %String) As %Numeric
{
    set a = $zdatetimeh(from, 3), b = $zdatetimeh(to, 3)
    quit (($piece(b, ",") - $piece(a, ",")) * 86400 + $piece(b, ",", 2) - $piece(a, ",", 2)) / 3600
}

/// Per-supplier card, worst on-time rate first. A purchase order is affected when any of
/// its lines rode on a late or overdue shipment.
ClassMethod Scorecard(asOf As %String = "") As %DynamicArray
{
    set:asOf="" asOf = ..DefaultAsOf()
    set asOfH = $zdateh(asOf, 3)
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT s.uid, s.supplierId, s.committedTimeOfArrival AS c,"
        _" s.actualTimeOfArrival AS a, s.actualShipDate AS sh FROM SC_Data.SupplyShipment s")
    while rs.%Next() {
        set sid = rs.supplierId, st = ..Status(rs.c, rs.a, rs.sh, asOf)
        continue:(st = "NotShipped")||(st = "OnTrack")
        if (st = "OnTime") || (st = "Late") {
            set acc(sid, "delivered") = $get(acc(sid, "delivered")) + 1
            set acc(sid, "onTime") = $get(acc(sid, "onTime")) + (st = "OnTime")
            if (asOfH - $zdatetimeh(rs.c, 3)) < ..#RECENTDAYS {
                set acc(sid, "recentDelivered") = $get(acc(sid, "recentDelivered")) + 1
                set acc(sid, "recentOnTime") = $get(acc(sid, "recentOnTime")) + (st = "OnTime")
            }
        }
        if st = "Late" {
            set d = ..DaysLate(rs.c, rs.a, rs.sh, asOf)
            set acc(sid, "late") = $get(acc(sid, "late")) + 1, acc(sid, "lateDays") = $get(acc(sid, "lateDays")) + d
            set:d>$get(acc(sid, "worst")) acc(sid, "worst") = d
        }
        set:st="Overdue" acc(sid, "overdue") = $get(acc(sid, "overdue")) + 1
        set acc(sid) = ""
        continue:st="OnTime"
        set lines = ##class(%SQL.Statement).%ExecDirect(, "SELECT DISTINCT %EXACT(purchaseOrderId) AS purchaseOrderId FROM SC_Data.SupplyShipmentLine WHERE supplyShipmentId = ?", rs.uid)
        while lines.%Next() { set po(sid, lines.purchaseOrderId) = "" }
    }
    set rows = []
    set sid = ""
    for {
        set sid = $order(acc(sid)) quit:sid=""
        set n = 0, value = 0, p = ""
        for { set p = $order(po(sid, p)) quit:p=""  set n = n + 1, value = value + ..OrderValue(p) }
        set sup = ##class(%SQL.Statement).%ExecDirect(, "SELECT name, type FROM SC_Data.Supplier WHERE uid = ?", sid)
        do sup.%Next()
        set del = +$get(acc(sid, "delivered")), rd = +$get(acc(sid, "recentDelivered")), late = +$get(acc(sid, "late"))
        do rows.%Push({
            "supplier": (sid), "name": (sup.name), "type": (sup.type),
            "delivered": (del), "onTime": (+$get(acc(sid, "onTime"))),
            "onTimePct": ($select(del: +$fnumber(100 * $get(acc(sid, "onTime")) / del, "", 1), 1: "")),
            "recentOnTimePct": ($select(rd: +$fnumber(100 * $get(acc(sid, "recentOnTime")) / rd, "", 1), 1: "")),
            "avgDaysLate": ($select(late: +$fnumber($get(acc(sid, "lateDays")) / late, "", 2), 1: 0)),
            "worstDaysLate": (+$get(acc(sid, "worst"))),
            "overdueInTransit": (+$get(acc(sid, "overdue"))),
            "posAffected": (n), "poValueAffected": (+$fnumber(value, "", 2))})
    }
    quit ..SortByOnTime(rows)
}

/// strategic / operational / commodity, for the cube's Supplier hierarchy.
ClassMethod SupplierType(supplierId As %String) As %String
{
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT type FROM SC_Data.Supplier WHERE uid = ?", supplierId)
    quit $select(rs.%Next(): rs.type, 1: "")
}

ClassMethod OrderValue(poId As %String) As %Numeric
{
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT orderValue FROM SC_Data.PurchaseOrder WHERE uid = ?", poId)
    quit $select(rs.%Next(): +rs.orderValue, 1: 0)
}

ClassMethod SortByOnTime(rows As %DynamicArray) As %DynamicArray
{
    set it = rows.%GetIterator()
    while it.%GetNext(.i, .r) { set k($select(r.onTimePct = "": 999, 1: +r.onTimePct), r.supplier) = r }
    set out = [], a = ""
    for { set a = $order(k(a)) quit:a=""  set b = "" for { set b = $order(k(a, b)) quit:b=""  do out.%Push(k(a, b)) } }
    quit out
}

}
