/// Task 2: which lot should ship next for an item.
/// A lot ships only if it is in stock and still has more than 21 calendar days
/// left on the as-of date; among those the earliest expiration wins (FEFO),
/// ties broken by lot uid so the answer is stable between calls.
Class HolidayRush.LotApi Extends %CSP.REST
{

Parameter CONTENTTYPE = "application/json";

Parameter CHARSET = "utf-8";

/// Days counted on the calendar, so a lot expiring at 00:01 on day 22 still ships.
Parameter MINDAYSLEFT = 21;

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
<Route Url="/lot/next" Method="GET" Call="NextLot"/>
<Route Url="/lot/plan" Method="GET" Call="Plan"/>
<Route Url="/supplier/scorecard" Method="GET" Call="SupplierScorecard"/>
<Route Url="/supplier/leadtimes" Method="GET" Call="SupplierLeadTimes"/>
<Route Url="/supplier/porisk" Method="GET" Call="SupplierPoRisk"/>
<Route Url="/supplier/alerts" Method="GET" Call="SupplierAlertList"/>
<Route Url="/supplier/alerts" Method="POST" Call="SupplierAlertRun"/>
<Route Url="/humidity/readings" Method="POST" Call="HumidityLoad"/>
<Route Url="/humidity/readings" Method="GET" Call="HumidityReadings"/>
<Route Url="/humidity/fetch" Method="POST" Call="HumidityFetch"/>
<Route Url="/humidity/alerts" Method="POST" Call="HumidityAlertRun"/>
<Route Url="/humidity/alerts" Method="GET" Call="HumidityAlertList"/>
<Route Url="/sales/late" Method="GET" Call="SalesLate"/>
<Route Url="/sales/groups" Method="GET" Call="SalesGroups"/>
<Route Url="/overview" Method="GET" Call="Overview"/>
</Routes>
}

/// GET /lot/next?item=PART006&asOf=2026-12-11&location=LOC-WARE-001
ClassMethod NextLot() As %Status
{
    set item = $get(%request.Data("item",1))
    if item = "" quit ..Fail(400, "item is required")
    set asOf = ..AsOf() if asOf = "" quit ..Fail(400, "asOf must be YYYY-MM-DD")
    set loc = $get(%request.Data("location",1))
    set lot = ..Pick(item, asOf, loc)
    set out = {"item": (item), "asOf": (asOf), "minDaysLeft": (..#MINDAYSLEFT), "lot": (lot)}
    if lot = "" set out.reason = ..WhyNone(item, asOf, loc)
    write out.%ToJSON()
    quit $$$OK
}

/// GET /lot/plan?asOf=2026-12-11 -> next lot for every item that has inventory.
ClassMethod Plan() As %Status
{
    set asOf = ..AsOf() if asOf = "" quit ..Fail(400, "asOf must be YYYY-MM-DD")
    set loc = $get(%request.Data("location",1))
    set items = [], shippable = 0
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT DISTINCT %EXACT(productId) AS productId FROM SC_Data.ProductInventory ORDER BY 1")
    while rs.%Next() {
        set lot = ..Pick(rs.productId, asOf, loc)
        set row = {"item": (rs.productId), "lot": (lot)}
        if lot = "" { set row.reason = ..WhyNone(rs.productId, asOf, loc) } else { set shippable = shippable + 1 }
        do items.%Push(row)
    }
    write {"asOf": (asOf), "minDaysLeft": (..#MINDAYSLEFT), "items": (items.%Size()), "shippable": (shippable), "plan": (items)}.%ToJSON()
    quit $$$OK
}

/// GET /supplier/scorecard?asOf=2026-12-11 -> Task 1, worst on-time rate first.
ClassMethod SupplierScorecard() As %Status
{
    set asOf = $select($get(%request.Data("asOf",1)) = "": ##class(HolidayRush.SupplierKpi).DefaultAsOf(), 1: ..AsOf())
    if asOf = "" quit ..Fail(400, "asOf must be YYYY-MM-DD")
    write {"asOf": (asOf), "promise": "committedTimeOfArrival", "onTimeWithinHours": (##class(HolidayRush.SupplierKpi).#ONTIMEHOURS),
           "suppliers": (##class(HolidayRush.SupplierKpi).Scorecard(asOf))}.%ToJSON()
    quit $$$OK
}

/// GET /supplier/leadtimes?asOf=2026-12-11 -> PO placed to received, per supplier (computed in Embedded Python).
ClassMethod SupplierLeadTimes() As %Status
{
    set asOf = $select($get(%request.Data("asOf",1)) = "": ##class(HolidayRush.SupplierKpi).DefaultAsOf(), 1: ..AsOf())
    if asOf = "" quit ..Fail(400, "asOf must be YYYY-MM-DD")
    write {"asOf": (asOf), "from": "PurchaseOrder.orderPlacedDate", "to": "SupplyShipment.actualTimeOfArrival",
           "suppliers": (##class(HolidayRush.LeadTime).BySupplier(asOf))}.%ToJSON()
    quit $$$OK
}

/// GET /supplier/porisk?asOf=2026-12-11 -> open POs whose supplier's p90 lead time lands after the promise (Embedded Python).
ClassMethod SupplierPoRisk() As %Status
{
    set asOf = $select($get(%request.Data("asOf",1)) = "": ##class(HolidayRush.SupplierKpi).DefaultAsOf(), 1: ..AsOf())
    if asOf = "" quit ..Fail(400, "asOf must be YYYY-MM-DD")
    set snap = ##class(HolidayRush.SupplierKpi).DefaultAsOf()
    write {"asOf": (asOf), "rule": "orderPlacedDate + supplier p90 lead time > promised arrival", "minReceipts": 5,
           "note": ($select(asOf ] snap: "after the "_snap_" data snapshot: a what-if, nothing past it is known", 1: "")),
           "pos": (##class(HolidayRush.LeadTime).AtRisk(asOf))}.%ToJSON()
    quit $$$OK
}

/// GET /sales/late?asOf=2026-12-11 -> every late sales order with a verdict (ship, reroute, split, wait, inTransit) and why.
ClassMethod SalesLate() As %Status
{
    set asOf = $select($get(%request.Data("asOf",1)) = "": ##class(HolidayRush.SupplierKpi).DefaultAsOf(), 1: ..AsOf())
    if asOf = "" quit ..Fail(400, "asOf must be YYYY-MM-DD")
    write ##class(HolidayRush.LateOrders).DecideJSON(asOf, ##class(HolidayRush.Overview).#WAREHOUSE)
    quit $$$OK
}

/// GET /sales/groups?asOf=2026-12-11&limitKm=50 -> packable late orders grouped by ship-to stops within limitKm of each other (DP-I-134).
ClassMethod SalesGroups() As %Status
{
    set asOf = $select($get(%request.Data("asOf",1)) = "": ##class(HolidayRush.SupplierKpi).DefaultAsOf(), 1: ..AsOf())
    if asOf = "" quit ..Fail(400, "asOf must be YYYY-MM-DD")
    set limit = $get(%request.Data("limitKm",1), 50)
    if '$isvalidnum(limit, "", 0, 1000) quit ..Fail(400, "limitKm must be a number from 0 to 1000")
    write ##class(HolidayRush.StopGroups).GroupJSON(asOf, ##class(HolidayRush.Overview).#WAREHOUSE, +limit)
    quit $$$OK
}

ClassMethod Pick(item As %String, asOf As %String, loc As %String = "") As %DynamicObject
{
    set sql = "SELECT TOP 1 uid, siteLocationId, quantity, quantityUom, expirationDate,"
        _" DATEDIFF('dd', ?, expirationDate) AS daysLeft FROM SC_Data.ProductInventory"
        _" WHERE productId = ? AND quantity > 0 AND DATEDIFF('dd', ?, expirationDate) > ?"
    set args = 4, args(1) = asOf, args(2) = item, args(3) = asOf, args(4) = ..#MINDAYSLEFT
    if loc '= "" set sql = sql_" AND siteLocationId = ?", args = 5, args(5) = loc
    set rs = ##class(%SQL.Statement).%ExecDirect(, sql_" ORDER BY expirationDate, uid", args...)
    quit:'rs.%Next() ""
    quit {"lotId": (rs.uid), "location": (rs.siteLocationId), "quantity": (+rs.quantity),
          "uom": (rs.quantityUom), "expires": (rs.expirationDate), "daysLeft": (+rs.daysLeft)}
}

/// Says why nothing ships, so a planner knows whether to reorder or just wait.
ClassMethod WhyNone(item As %String, asOf As %String, loc As %String = "") As %String
{
    set sql = "SELECT COUNT(*) AS lots, SUM(CASE WHEN quantity > 0 THEN 1 ELSE 0 END) AS inStock"
        _" FROM SC_Data.ProductInventory WHERE productId = ?"
    set args = 1, args(1) = item
    if loc '= "" set sql = sql_" AND siteLocationId = ?", args = 2, args(2) = loc
    set rs = ##class(%SQL.Statement).%ExecDirect(, sql, args...)
    do rs.%Next()
    quit $select(+rs.lots = 0: "no lots", +rs.inStock = 0: "out of stock", 1: "every in-stock lot is inside the "_..#MINDAYSLEFT_"-day window")
}

/// asOf defaults to the snapshot date; returns "" when it is not a valid ISO date.
/// POST /supplier/alerts?asOf=2026-12-11&threshold=80&overdueMin=1&riskMin=1 -> open, refresh or close
/// one issue per supplier. Safe to call on a schedule: a second run only refreshes.
ClassMethod SupplierAlertRun() As %Status
{
    set asOf = $select($get(%request.Data("asOf",1)) = "": ##class(HolidayRush.SupplierKpi).DefaultAsOf(), 1: ..AsOf())
    if asOf = "" quit ..Fail(400, "asOf must be YYYY-MM-DD")
    set t = $get(%request.Data("threshold",1)), o = $get(%request.Data("overdueMin",1))
    if (t '= "") && ('$isvalidnum(t, "", 0, 100)) quit ..Fail(400, "threshold must be 0-100")
    if (o '= "") && ('$isvalidnum(o, 0, 0)) quit ..Fail(400, "overdueMin must be a whole number")
    set k = $get(%request.Data("riskMin",1))
    if (k '= "") && ('$isvalidnum(k, 0, 0)) quit ..Fail(400, "riskMin must be a whole number")
    write ##class(HolidayRush.SupplierAlerts).Run(asOf, t, o, k).%ToJSON()
    quit $$$OK
}

/// GET /supplier/alerts -> open supplier issues, most severe first.
ClassMethod SupplierAlertList() As %Status
{
    write {"kpi": (##class(HolidayRush.SupplierAlerts).#KPINAME), "open": (##class(HolidayRush.SupplierAlerts).List())}.%ToJSON()
    quit $$$OK
}

/// POST /humidity/readings  body: CSV (LocationId,ObservedAtUtc,RelativeHumidity,DewPointC,TemperatureC,Source)
ClassMethod HumidityLoad() As %Status
{
    if '$isobject(%request.Content) quit ..Fail(400, "send the CSV as the request body")
    set out = ##class(HolidayRush.HumidityFeed).LoadCsv(%request.Content)
    if out.error '= "" quit ..Fail(400, out.error)
    write out.%ToJSON()
    quit $$$OK
}

/// POST /humidity/fetch?location=LOC-WARE-001 -> pull observations and hourly forecast from api.weather.gov now.
ClassMethod HumidityFetch() As %Status
{
    set loc = $get(%request.Data("location",1), "LOC-WARE-001")
    set err = ""
    try {
        set out = ##class(HolidayRush.HumidityFeed).FetchNWS(loc)
    } catch e {
        set err = e.DisplayString()
    }
    if err '= "" quit ..Fail(502, err)
    if out.error '= "" quit ..Fail(400, out.error)
    write out.%ToJSON()
    quit $$$OK
}

/// GET /humidity/readings?feed=live|replay&location=&from=&to=  (ODBC UTC) -> stored readings, oldest first.
ClassMethod HumidityReadings() As %Status
{
    set loc = $get(%request.Data("location",1), "LOC-WARE-001")
    set from = $get(%request.Data("from",1), "1900-01-01 00:00:00"), to = $get(%request.Data("to",1), "2999-01-01 00:00:00")
    set feed = $get(%request.Data("feed",1), "live"), rows = []
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT ObservedAt, Kind, RelativeHumidity, DewPointC, TemperatureC, Source FROM HolidayRush.HumidityReading "
        _"WHERE LocationId = ? AND Feed = ? AND ObservedAt >= ? AND ObservedAt <= ? ORDER BY ObservedAt, Kind", loc, feed, from, to)
    while rs.%Next() {
        do rows.%Push({"at": (rs.ObservedAt), "kind": (rs.Kind), "rh": ($select(rs.RelativeHumidity="":"",1:+rs.RelativeHumidity)),
            "dew": ($select(rs.DewPointC="":"",1:+rs.DewPointC)), "temp": ($select(rs.TemperatureC="":"",1:+rs.TemperatureC)), "source": (rs.Source)})
    }
    write {"location": (loc), "feed": (feed), "count": (rows.%Size()), "readings": (rows)}.%ToJSON()
    quit $$$OK
}

/// POST /humidity/alerts?asOf=2026-12-15 13:00:00&feed=live|replay&location=&basis=zone|outdoor&limit=&minHours=&horizon=&zoneC=
ClassMethod HumidityAlertRun() As %Status
{
    set asOf = $get(%request.Data("asOf",1))
    if (asOf '= "") && ($zdatetimeh(asOf, 3, 1, , , , , , , "") = "") quit ..Fail(400, "asOf must be YYYY-MM-DD HH:MM:SS (UTC)")
    set basis = $get(%request.Data("basis",1), "zone")
    if '$listfind($listbuild("zone","outdoor"), basis) quit ..Fail(400, "basis must be zone or outdoor")
    set limit = $get(%request.Data("limit",1)), minH = $get(%request.Data("minHours",1))
    set hor = $get(%request.Data("horizon",1)), zone = $get(%request.Data("zoneC",1))
    if (limit '= "") && ('$isvalidnum(limit, "", 0, 100)) quit ..Fail(400, "limit must be 0-100")
    if (minH '= "") && ('$isvalidnum(minH, 0, 1, 72)) quit ..Fail(400, "minHours must be 1-72")
    if (hor '= "") && ('$isvalidnum(hor, 0, 0, 240)) quit ..Fail(400, "horizon must be 0-240 hours")
    if (zone '= "") && ('$isvalidnum(zone, "", -10, 30)) quit ..Fail(400, "zoneC must be -10 to 30")
    set feed = $get(%request.Data("feed",1), "live")
    if '$listfind($listbuild("live","replay"), feed) quit ..Fail(400, "feed must be live or replay")
    set loc = $get(%request.Data("location",1), "LOC-WARE-001")
    write ##class(HolidayRush.HumidityAlerts).Run(asOf, loc, basis, limit, minH, hor, zone, feed).%ToJSON()
    quit $$$OK
}

/// GET /humidity/alerts?feed=live|replay -> open humidity issues.
ClassMethod HumidityAlertList() As %Status
{
    set kpi = ##class(HolidayRush.HumidityAlerts).Kpi($get(%request.Data("feed",1), "live"))
    write {"kpi": (kpi), "open": (##class(HolidayRush.HumidityAlerts).List(kpi))}.%ToJSON()
    quit $$$OK
}

/// GET /overview?asOf=2026-12-11 -> Task 4, everything the dashboard shows.
ClassMethod Overview() As %Status
{
    set asOf = $select($get(%request.Data("asOf",1)) = "": ##class(HolidayRush.SupplierKpi).DefaultAsOf(), 1: ..AsOf())
    if asOf = "" quit ..Fail(400, "asOf must be YYYY-MM-DD")
    // the KPI tiles come from cubes built for the snapshot day, so the rest of the screen stays on it too
    set snap = ##class(HolidayRush.SupplierKpi).DefaultAsOf()
    if asOf '= snap quit ..Fail(400, "the overview is built for the "_snap_" snapshot; other dates are on /lot, /supplier, /humidity and /sales/late")
    write ##class(HolidayRush.Overview).Data(asOf).%ToJSON()
    quit $$$OK
}

/// Reading needs HolidayRush_Viewer; anything that writes (alerts, weather pulls, loads)
/// also needs HolidayRush_Operator, which is what grants the HolidayRush_Write resource.
ClassMethod OnPreDispatch(pUrl As %String, pMethod As %String, ByRef pContinue As %Boolean) As %Status
{
    if (pMethod '= "GET") && '$system.Security.Check("HolidayRush_Write", "USE") {
        set pContinue = 0
        do ..Fail(403, "writing needs the HolidayRush_Operator role")
    }
    quit $$$OK
}

ClassMethod AsOf() As %String
{
    set v = $get(%request.Data("asOf",1))
    ; no date means the contest snapshot, not the server clock, so the answer doesn't change by review day
    quit:v="" ##class(HolidayRush.SupplierKpi).DefaultAsOf()
    set h = $zdateh(v, 3, , , , , , , "")
    quit $select(h = "": "", 1: $zdate(h, 3))
}

ClassMethod Fail(code As %Integer, msg As %String) As %Status
{
    set %response.Status = code_" "_$select(code=400:"Bad Request", code=403:"Forbidden", code=502:"Bad Gateway", 1:"Error")
    write {"error": (msg)}.%ToJSON()
    quit $$$OK
}

}
