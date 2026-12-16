Class HolidayRush.Desk Extends %CSP.REST
{

Parameter CONTENTTYPE = "application/json";
Parameter CHARSET = "utf-8";

XData UrlMap [ XMLNamespace = "http://www.intersystems.com/urlmap" ]
{
<Routes>
<Route Url="/sales/late" Method="GET" Call="Late"/>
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
