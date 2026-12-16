Class HolidayRush.Desk Extends %CSP.REST
{

Parameter CONTENTTYPE = "application/json";
Parameter CHARSET = "utf-8";
Parameter SNAPSHOT = "2026-12-11";
/// The replay clock the README uses for the humidity rule, UTC.
Parameter DAMP = "2026-12-15 13:00:00";

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
<Route Url="/sales/late" Method="GET" Call="Late"/>
<Route Url="/sales/groups" Method="GET" Call="Groups"/>
<Route Url="/supplier/scorecard" Method="GET" Call="Supplier"/>
<Route Url="/lot/plan" Method="GET" Call="Lots"/>
<Route Url="/lot/next" Method="GET" Call="NextLot"/>
<Route Url="/humidity/alerts" Method="GET" Call="Humidity"/>
<Route Url="/overview" Method="GET" Call="Overview"/>
</Routes>
}

/// Allocate the full warehouse before filtering any order. The web role never runs SQL.
ClassMethod Install() As %Boolean
{
    set n("2026-12-08")=42, n("2026-12-11")=93, n("2026-12-20")=212
    set day=""
    for {
        set day=$order(n(day)) quit:day=""
        set raw=##class(HolidayRush.LateOrders).DecideJSON(day,"LOC-WARE-001")
        set report={}.%FromJSON(raw)
        if (report.asOf'=day)||(report.lateOrders'=n(day))||(report.orders.%Size()'=n(day)) {
            throw ##class(%Exception.General).%New("Bad allocation "_day)
        }
        set ^HolidayRushDesk(day)=raw
    }
    try { do ..Snapshots() } catch e { write !,e.DisplayString() return 0 }
    new $namespace
    set $namespace="%SYS"
    set sc=##class(Security.Roles).Create("HolidayRush_Desk","Read the late order snapshot","%DB_SC:R,%DB_IRISLIB:R,%DB_IRISLOCALDATA:R,%DB_IRISTEMP:RW","")
    if $$$ISERR(sc) { do $system.Status.DisplayError(sc) quit 0 }
    set p("NameSpace")="SC",p("AutheEnabled")=64,p("Enabled")=1
    set p("MatchRoles")=":HolidayRush_Desk",p("DispatchClass")="HolidayRush.Desk"
    set sc=##class(Security.Applications).Create("/holidayrush/api",.p)
    if $$$ISERR(sc) { do $system.Status.DisplayError(sc) quit 0 }
    kill p
    set p("NameSpace")="SC",p("AutheEnabled")=64,p("Enabled")=1
    set p("CSPZENEnabled")=0,p("Recurse")=0,p("ServeFiles")=1
    set p("Path")="/usr/irissys/csp/holidayrush/"
    set sc=##class(Security.Applications).Create("/holidayrush/ui",.p)
    if $$$ISERR(sc) { do $system.Status.DisplayError(sc) quit 0 }
    quit 1
}

/// The other four screens, worked out once here by the same classes the full install serves them from.
ClassMethod Snapshots()
{
    set asOf=..#SNAPSHOT, wh="LOC-WARE-001"
    // LoadCsv would also rebuild a cube this image never builds, so the replay rows go in directly.
    set file=##class(%Stream.FileCharacter).%New(), rows=0
    $$$ThrowOnError(file.LinkToFile("/opt/desk/humidity_LOC-WARE-001.csv"))
    do file.ReadLine()
    while 'file.AtEnd {
        set line=$zstrip(file.ReadLine(),"<>W",$char(13))
        continue:line=""
        do ##class(HolidayRush.HumidityReading).Upsert($piece(line,",",1),$piece(line,",",2),"observed",$piece(line,",",3),$piece(line,",",4),$piece(line,",",5),$extract($piece(line,",",6,*),1,120),"replay")
        set rows=rows+1
    }
    set hum=##class(HolidayRush.HumidityAlerts).Run(..#DAMP,wh,"zone","","","","","replay")
    if (rows'=1776)||(hum.opened'=1)||(hum.open.%Size()'=1) throw ##class(%Exception.General).%New("Bad humidity replay")
    do ##class(HolidayRush.HumidityAlerts).Series(wh,..#DAMP,"zone",hum.rule.zoneC,hum.rule.horizonHours,"replay",.series)
    set h0=##class(HolidayRush.HumidityAlerts).Hour(..#DAMP), hum.hours=[]
    for h=h0-24:1:h0+96 {
        if $data(series(h),v) do hum.hours.%Push({"at":(##class(HolidayRush.HumidityAlerts).HourTs(h)),"rh":(+v)})
    }
    if hum.hours.%Size()'=121 throw ##class(%Exception.General).%New("Gaps in the humidity replay")
    set ^HolidayRushDesk("humidity")=hum.%ToJSON()

    set alerts=##class(HolidayRush.SupplierAlerts).Run(asOf)
    set sup={"asOf":(asOf),"promise":"committedTimeOfArrival","onTimeWithinHours":(##class(HolidayRush.SupplierKpi).#ONTIMEHOURS)}
    set sup.suppliers=##class(HolidayRush.SupplierKpi).Scorecard(asOf), sup.open=alerts.open
    if (sup.suppliers.%Size()'=6)||(sup.open.%Size()'=6) throw ##class(%Exception.General).%New("Bad scorecard")
    set ^HolidayRushDesk("supplier")=sup.%ToJSON()

    set plan=[], ok=0
    set rs=##class(%SQL.Statement).%ExecDirect(,"SELECT DISTINCT %EXACT(productId) AS productId FROM SC_Data.ProductInventory WHERE siteLocationId = ? ORDER BY 1",wh)
    while rs.%Next() {
        set lot=##class(HolidayRush.LotApi).Pick(rs.productId,asOf,wh), row={"item":(rs.productId),"lot":(lot)}
        if lot="" { set row.reason=##class(HolidayRush.LotApi).WhyNone(rs.productId,asOf,wh) } else { set ok=ok+1 }
        do plan.%Push(row)
    }
    if (ok'=16)||(plan.%Size()'=16) throw ##class(%Exception.General).%New("Bad lot plan")
    set ^HolidayRushDesk("lots")={"asOf":(asOf),"location":(wh),"minDaysLeft":(##class(HolidayRush.LotApi).#MINDAYSLEFT),"items":(plan.%Size()),"shippable":(ok),"plan":(plan)}.%ToJSON()

    set raw=##class(HolidayRush.StopGroups).GroupJSON(asOf,wh,50)
    set groups={}.%FromJSON(raw), groups.alone={}, groups.cities={}
    if groups.groups.%Size()'=7 throw ##class(%Exception.General).%New("Bad stop groups")
    // The same orders with every stop packed on its own, so the page can say what sharing a list saves.
    set it={}.%FromJSON(##class(HolidayRush.StopGroups).GroupJSON(asOf,wh,0)).groups.%GetIterator()
    while it.%GetNext(,.g) {
        if g.stops.%Size()'=1 throw ##class(%Exception.General).%New("Two stops in one place")
        set stop=g.stops.%Get(0)
        set rs=##class(%SQL.Statement).%ExecDirect(,"SELECT city FROM SC_Data.Location WHERE uid = ?",stop)
        if 'rs.%Next()||(rs.city="") throw ##class(%Exception.General).%New("No city for "_stop)
        do groups.alone.%Set(stop,g.picks.%Size()), groups.cities.%Set(stop,rs.city)
    }
    set ^HolidayRushDesk("groups")=groups.%ToJSON()

    set view={"asOf":(asOf),"warehouse":(wh)}
    set view.lots=##class(HolidayRush.Overview).Lots(asOf), view.sales=##class(HolidayRush.Overview).Sales(asOf)
    set view.poRisk=##class(HolidayRush.Overview).PoRisk(asOf), view.issues=##class(HolidayRush.Overview).Issues()
    if view.issues.%Size()'=7 throw ##class(%Exception.General).%New("Bad issue list")
    set ^HolidayRushDesk("overview")=view.%ToJSON()
}

/// A snapshot answers for its own date only, so another asOf is refused instead of quietly ignored.
ClassMethod Send(key As %String, asOf As %String = {..#SNAPSHOT}) As %Status
{
    set raw=$get(^HolidayRushDesk(key)), fixed=0
    // The full install takes these; here they would change nothing, so say so.
    for p="limitKm","location","feed","basis","limit","minHours","horizon","zoneC" { set:$data(%request.Data(p)) fixed=1 }
    if fixed||($data(%request.Data("asOf",1),v)&&(v'=asOf)) {
        set %response.Status="400 Bad Request"
        write {"error":("This demo holds one snapshot, asOf="_asOf_", and takes no other settings")}.%ToJSON()
    } elseif raw="" {
        set %response.Status="503 Service Unavailable"
        write {"error":"Snapshot unavailable"}.%ToJSON()
    } else {
        write raw
    }
    quit $$$OK
}

ClassMethod Supplier() As %Status
{
    quit ..Send("supplier")
}

ClassMethod Lots() As %Status
{
    quit ..Send("lots")
}

ClassMethod Groups() As %Status
{
    quit ..Send("groups")
}

ClassMethod Overview() As %Status
{
    quit ..Send("overview")
}

ClassMethod Humidity() As %Status
{
    quit ..Send("humidity",..#DAMP)
}

/// GET /lot/next?item=PART006, the Task 2 answer for one item.
ClassMethod NextLot() As %Status
{
    set item=$get(%request.Data("item",1)), raw=$get(^HolidayRushDesk("lots"))
    if (item="")||$data(%request.Data("location"))||($data(%request.Data("asOf",1),v)&&(v'=..#SNAPSHOT)) {
        set %response.Status="400 Bad Request"
        write {"error":("item is required; this demo holds one snapshot, asOf="_..#SNAPSHOT_", and takes no other settings")}.%ToJSON()
        quit $$$OK
    }
    if raw="" {
        set %response.Status="503 Service Unavailable"
        write {"error":"Snapshot unavailable"}.%ToJSON()
        quit $$$OK
    }
    set all={}.%FromJSON(raw), out={"item":(item),"asOf":(all.asOf),"minDaysLeft":(all.minDaysLeft),"lot":"","reason":"no lots"}
    set it=all.plan.%GetIterator()
    while it.%GetNext(,.row) {
        continue:row.item'=item
        set out.lot=row.lot
        if row.lot="" { set out.reason=row.reason } else { do out.%Remove("reason") }
        quit
    }
    write out.%ToJSON()
    quit $$$OK
}

ClassMethod Late() As %Status
{
    set day=$get(%request.Data("asOf",1),"2026-12-11")
    if (day'="2026-12-08")&&(day'="2026-12-11")&&(day'="2026-12-20") {
        set %response.Status="400 Bad Request"
        write {"error":"Choose 2026-12-08, 2026-12-11 or 2026-12-20"}.%ToJSON()
        quit $$$OK
    }
    set raw=$get(^HolidayRushDesk(day))
    if raw="" {
        set %response.Status="503 Service Unavailable"
        write {"error":"Snapshot unavailable"}.%ToJSON()
        quit $$$OK
    }
    set id=$get(%request.Data("order",1))
    if id="" { write raw quit $$$OK }
    set report={}.%FromJSON(raw), rows=report.orders, found=0
    for i=0:1:rows.%Size()-1 {
        set row=rows.%Get(i)
        if row.order=id { set found=1 quit }
    }
    if found { write {"asOf":(day),"order":(row)}.%ToJSON() quit $$$OK }
    set %response.Status="404 Not Found"
    write {"error":"Order absent from this late list"}.%ToJSON()
    quit $$$OK
}

}
