/// Puts the weather feed into the namespace's running production.
///
/// SC already runs SCO's own production (SC.Core.BP.SCDefaultProduction) and a namespace
/// runs one production at a time, so a separate HolidayRush.Production would mean stopping
/// SCO's. The three items are added to SCO's production instead, idempotently; an SCO
/// upgrade that rewrites that class drops them, and re-running setup/install_api.sh puts them back.
Class HolidayRush.Interop.Install
{

Parameter SERVICE = "HolidayRush Weather Service";

ClassMethod Production(interval As %Integer = 3600) As %Status
{
    set sc = $$$OK
    try {
        set name = ##class(Ens.Director).GetActiveProductionName()
        set:name="" name = $get(^Ens.AutoStart)
        if name = "" { set sc = $$$ERROR($$$GeneralError, "no production configured in "_$namespace) quit }
        set prod = ##class(Ens.Config.Production).%OpenId(name, , .sc)
        quit:$$$ISERR(sc)
        set changed = 0
        set changed = changed + ..Item(prod, "HolidayRush NWS Weather", "HolidayRush.Interop.NWSOperation", "")
        set changed = changed + ..Item(prod, "HolidayRush Humidity Alerts", "HolidayRush.Interop.AlertOperation", "")
        set changed = changed + ..Item(prod, ..#SERVICE, "HolidayRush.Interop.WeatherService", $listbuild($listbuild("CallInterval", interval, "Adapter")))
        if changed {
            $$$ThrowOnError(prod.%Save())
            $$$ThrowOnError(prod.SaveToClass())
        }
        if ##class(Ens.Director).IsProductionRunning() {
            $$$ThrowOnError(##class(Ens.Director).UpdateProduction(60))
        }
    } catch e {
        set sc = e.AsStatus()
    }
    quit sc
}

/// Adds the item if no item of that name exists. Returns 1 when it added one.
ClassMethod Item(prod As Ens.Config.Production, name As %String, class As %String, settings As %List) As %Boolean [ Private ]
{
    for i = 1:1:prod.Items.Count() { return:prod.Items.GetAt(i).Name=name 0 }
    set item = ##class(Ens.Config.Item).%New()
    set item.Name = name, item.ClassName = class, item.PoolSize = 1, item.Enabled = 1, item.Category = "HolidayRush"
    for i = 1:1:$listlength(settings) {
        set s = $list(settings, i), st = ##class(Ens.Config.Setting).%New()
        set st.Name = $list(s, 1), st.Value = $list(s, 2), st.Target = $list(s, 3)
        do item.Settings.Insert(st)
    }
    do prod.Items.Insert(item)
    quit 1
}

/// True when the weather service is enabled in the production that is running now,
/// i.e. it is the one pulling every hour (HumidityTask then stands down).
ClassMethod ServiceRunning() As %Boolean
{
    quit:'##class(Ens.Director).IsProductionRunning() 0
    quit +##class(Ens.Director).IsItemEnabled(..#SERVICE)
}

}
