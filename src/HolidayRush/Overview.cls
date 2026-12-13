/// Task 4: the warehouse on one screen. GET /holidayrush/api/overview returns everything the
/// dashboard (web/dashboard.html, served at /holidayrush/ui/) draws, so the page holds no numbers of its own.
///
/// The three headline numbers are read from SCO's Business KPI engine (the same call behind
/// /api/SC/scbi/v1/kpi/values), not recomputed here, so the dashboard and SCO's KPI list can't
/// drift apart. Everything else comes from SC_Data, our issue tables and the production's
/// message headers, all judged as of the snapshot date (^HolidayRush("asOf"), else 2026-12-11).
Class HolidayRush.Overview
{

Parameter WAREHOUSE = "LOC-WARE-001";

/// Shippable, Within21Days, Expired or OutOfStock, the Task 2 rule on calendar days.
ClassMethod Shelf(qty As %Numeric, expires As %String, asOf As %String = "") As %String
{
    quit:+qty<=0 "OutOfStock"
    set:asOf="" asOf = ##class(HolidayRush.SupplierKpi).DefaultAsOf()
    set days = $piece($zdatetimeh(expires, 3), ",") - $zdateh(asOf, 3)
    quit $select(days > ##class(HolidayRush.LotApi).#MINDAYSLEFT: "Shippable", days >= 0: "Within21Days", 1: "Expired")
}

/// Late, DueLater, Done, or Unknown (unreadable ship-by date) for one sales order, the Overview.Sales rule (SalesOrderCube uses it).
ClassMethod OrderState(status As %String, shipBy As %String, asOf As %String = "") As %String
{
    quit:'$listfind($lb("OPEN","PARTIALSHIP"), $zconvert(status, "U")) "Done"
    set:asOf="" asOf = ##class(HolidayRush.SupplierKpi).DefaultAsOf()
    quit:shipBy="" "DueLater"
    ; a value $zdatetimeh can't read comes back "", which would compare as day 0 and count as late
    set day = $piece($zdatetimeh(shipBy, 3, , , , , , , , ""), ",")
    quit:day="" "Unknown"
    quit $select(day < $zdateh(asOf, 3): "Late", 1: "DueLater")
}

ClassMethod Data(asOf As %String = "") As %DynamicObject
{
    set:asOf="" asOf = ##class(HolidayRush.SupplierKpi).DefaultAsOf()
    set out = {"asOf": (asOf), "warehouse": (..#WAREHOUSE), "generatedUtc": ($zdatetime($ztimestamp, 3, 1))}
    set out.kpis = [
        (..Kpi("HolidayRushSupplierOnTime", "", "", "low")),
        (..Kpi("HolidayRushExpiringLots", "", "", "high")),
        (..Kpi("HolidayRushDampHours", "feed", "live", "high"))]
    set out.lots = ..Lots(asOf)
    set out.sales = ..Sales(asOf)
    set out.suppliers = ##class(HolidayRush.SupplierKpi).Scorecard(asOf)
    set out.poRisk = ..PoRisk(asOf)
    set out.issues = ..Issues()
    set out.weather = ..Weather()
    quit out
}

/// One SCO Business KPI value plus its thresholds. With expand/pick, the value of one member
/// (e.g. the live feed of the damp-hours KPI). worse is "low" or "high": which way is bad.
ClassMethod Kpi(name As %String, expand As %String, pick As %String, worse As %String) As %DynamicObject
{
    set out = {"name": (name), "worse": (worse)}
    try {
        set def = ##class(SC.Core.API.KPI.KpiApiImpl).GetKpiDefinitionByName(name)
        if '$isobject(def) { set out.error = "not registered in SCO" quit }
        set out.label = def.label, out.watching = +def.watchingThreshold, out.warning = +def.warningThreshold
        // GetKpiValue reads expandDimension from the request; give it its own so ours is untouched
        new %request
        set %request = ##class(%CSP.Request).%New()
        set:expand'="" %request.Data("expandDimension", 1) = expand
        // it also dumps %request to the current device (zw-style), which would land in our JSON
        set io = $io, null = "/dev/null"
        open null:"W":2
        use null
        try { set v = ##class(SC.Core.API.KPI.KpiApiImpl).GetKpiValue(name) } catch e2 { set err = e2 }
        use io
        close null
        throw:$isobject($get(err)) err
        set it = v.values.%GetIterator()
        while it.%GetNext(, .row) {
            continue:(pick'="")&&(row.label'=pick)
            set out.value = row.value, out.raw = row.details.rawValue, out.base = row.details.baseValue
            set:pick'="" out.member = pick
            quit
        }
        set:out.value="" out.error = "no value"_$select(pick'="": " for "_pick, 1: "")
    } catch e {
        set out.error = e.DisplayString()
    }
    quit out
}

ClassMethod Lots(asOf As %String) As %DynamicObject
{
    set loc = ..#WAREHOUSE
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT quantity, expirationDate FROM SC_Data.ProductInventory WHERE siteLocationId = ?", loc)
    while rs.%Next() {
        set s = ..Shelf(rs.quantity, rs.expirationDate, asOf)
        set n(s) = $get(n(s)) + 1, u(s) = $get(u(s)) + rs.quantity
    }
    set out = {"lots": {}, "units": {}}
    for s = "Shippable", "Within21Days", "Expired", "OutOfStock" {
        do out.lots.%Set(s, +$get(n(s))), out.units.%Set(s, +$get(u(s)))
    }
    set items = 0, ok = 0, blocked = []
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT DISTINCT %EXACT(productId) AS productId FROM SC_Data.ProductInventory WHERE siteLocationId = ? ORDER BY 1", loc)
    while rs.%Next() {
        set items = items + 1
        if ##class(HolidayRush.LotApi).Pick(rs.productId, asOf, loc) '= "" { set ok = ok + 1 continue }
        do blocked.%Push({"item": (rs.productId), "reason": (##class(HolidayRush.LotApi).WhyNone(rs.productId, asOf, loc))})
    }
    set out.items = items, out.itemsShippable = ok, out.itemsBlocked = blocked
    quit out
}

/// Late = still open or part-shipped and its committed ship date is before the as-of day.
/// Revenue is sales order line value for orders placed up to the as-of day.
ClassMethod Sales(asOf As %String) As %DynamicObject
{
    set out = {"lateOrders": 0, "lateValue": 0, "late": [], "revenue": 0, "byProduct": []}
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT uid, customerId, %EXACT(orderStatus) AS status, committedShipDate, orderValue FROM SC_Data.SalesOrder "
        _"WHERE UPPER(orderStatus) IN ('OPEN','PARTIALSHIP') AND committedShipDate < ? ORDER BY committedShipDate, uid", asOf)
    while rs.%Next() {
        set out.lateOrders = out.lateOrders + 1, out.lateValue = out.lateValue + rs.orderValue
        do:out.late.%Size()<5 out.late.%Push({"order": (rs.uid), "customer": (rs.customerId), "status": (rs.status),
            "shipBy": ($extract(rs.committedShipDate, 1, 10)), "daysLate": ($zdateh(asOf, 3) - $piece($zdatetimeh(rs.committedShipDate, 3), ",")), "value": (+rs.orderValue)})
    }
    set out.lateValue = +$fnumber(out.lateValue, "", 2)
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT %EXACT(l.productId) AS item, %EXACT(p.name) AS name, SUM(l.value) AS revenue, SUM(l.quantity) AS units "
        _"FROM SC_Data.SalesOrderLine l JOIN SC_Data.SalesOrder o ON o.uid = l.salesOrderId LEFT JOIN SC_Data.Product p ON p.uid = l.productId "
        _"WHERE o.orderPlacedDate < DATEADD('dd', 1, ?) GROUP BY %EXACT(l.productId), %EXACT(p.name) ORDER BY revenue DESC", asOf)
    while rs.%Next() {
        set out.revenue = out.revenue + rs.revenue
        do out.byProduct.%Push({"item": (rs.item), "name": (rs.name), "revenue": (+$fnumber(rs.revenue, "", 2)), "units": (+rs.units)})
    }
    set out.revenue = +$fnumber(out.revenue, "", 2)
    quit out
}

/// Open POs due today or later whose p90 benchmark is past the promise (count, value, worst 5),
/// plus how many open POs are already past their promise (kept in the JSON, not on the card: the in-transit
/// ones are the scorecard's overdue loads, so showing both would count them twice).
ClassMethod PoRisk(asOf As %String) As %DynamicObject
{
    set all = ##class(HolidayRush.LeadTime).AtRisk(asOf)
    set out = {"count": 0, "value": 0, "alreadyLate": 0, "worst": []}
    set it = all.%GetIterator()
    while it.%GetNext(, .r) {
        if r.alreadyLate { set out.alreadyLate = out.alreadyLate + 1 continue }
        set out.count = out.count + 1, out.value = out.value + r.value
        do:out.worst.%Size()<5 out.worst.%Push(r)
    }
    set out.value = +$fnumber(out.value, "", 2)
    quit out
}

/// Every open issue our KPIs raised, most severe first.
ClassMethod Issues() As %DynamicArray
{
    set out = []
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT uid, triggerObjectId, impactedObjectType, impactedObjectId, severity, urgency, description, recordCreatedTime "
        _"FROM SC_Data.Issue WHERE triggerType = 'KPI' AND triggerObjectId %STARTSWITH 'HolidayRush' AND LOWER(status) <> 'closed' "
        _"ORDER BY severity, urgency, triggerObjectId, impactedObjectId")
    while rs.%Next() {
        do out.%Push({"uid": (rs.uid), "kpi": (rs.triggerObjectId), "on": (rs.impactedObjectType_" "_rs.impactedObjectId),
            "severity": (+rs.severity), "urgency": (+rs.urgency), "opened": (rs.recordCreatedTime), "description": (rs.description)})
    }
    quit out
}

/// Last pull the production's NWS operation answered, and the last good one.
/// Ens.MessageHeader.TimeCreated is UTC.
ClassMethod Weather() As %DynamicObject
{
    set out = {"production": (##class(Ens.Director).GetActiveProductionName()),
        "productionRunning": (''##class(Ens.Director).IsProductionRunning()),
        "serviceRunning": (''##class(HolidayRush.Interop.Install).ServiceRunning())}
    set out.lastPull = ..Header(0)
    set out.lastGoodPull = ..Header(1)
    set task = $get(^HolidayRush("humidity", "lastRun"))
    set:task'="" out.fallbackTaskLastRun = {"atUtc": ($list(task, 1)), "result": ($extract($list(task, 2), 1, 120))}
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT MAX(ObservedAt) AS lastObs FROM HolidayRush.HumidityReading WHERE Feed = 'live' AND Kind = 'observed' AND LocationId = ?", ..#WAREHOUSE)
    set out.lastObservedUtc = $select(rs.%Next(): rs.lastObs, 1: "")
    quit out
}

/// Viewers have no SQL rights on Ens.MessageHeader, and dynamic SQL would hand them an empty result;
/// this fixed query only reads the weather operation's own replies, so it skips the privilege check.
/// The SQL is built here and takes no caller text, so the unchecked prepare can't be pointed elsewhere.
ClassMethod Header(goodOnly As %Boolean) As %DynamicObject [ Private ]
{
    set sql = "SELECT TOP 1 ID, TimeCreated, IsError, ErrorStatus, MessageBodyClassName, MessageBodyId FROM Ens.MessageHeader "
        _"WHERE SourceConfigName = 'HolidayRush NWS Weather' AND Type = 2"
        _$select(goodOnly: " AND IsError = 0 AND MessageBodyClassName = 'HolidayRush.Interop.FetchResponse'", 1: "")
        _" ORDER BY ID DESC"
    set st = ##class(%SQL.Statement).%New()
    $$$ThrowOnError(st.%Prepare(sql, 0))
    set rs = st.%Execute()
    if rs.%SQLCODE < 0 $$$ThrowStatus($$$ERROR($$$SQLError, rs.%SQLCODE, rs.%Message))
    set found = rs.%Next(.sc)
    $$$ThrowOnError(sc)
    if rs.%SQLCODE < 0 $$$ThrowStatus($$$ERROR($$$SQLError, rs.%SQLCODE, rs.%Message))
    quit $select(found: ..Pull(rs), 1: "")
}

ClassMethod Pull(rs) As %DynamicObject [ Private ]
{
    set p = {"header": (+rs.ID), "atUtc": (rs.TimeCreated), "ok": ('rs.IsError)}
    if rs.IsError set p.error = $system.Status.GetErrorText(rs.ErrorStatus)
    if rs.MessageBodyClassName = "HolidayRush.Interop.FetchResponse" {
        set b = ##class(HolidayRush.Interop.FetchResponse).%OpenId(rs.MessageBodyId)
        if $isobject(b) set p.station = b.Station, p.grid = b.Grid, p.observed = b.Observed, p.forecast = b.Forecast, p.new = b.New
    }
    quit p
}

}
