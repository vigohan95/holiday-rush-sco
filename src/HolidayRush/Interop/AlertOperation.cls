/// Runs the humidity alert (HolidayRush.HumidityAlerts, live feed) and reports what it did
/// to the SC_Data.Issue for that warehouse.
Class HolidayRush.Interop.AlertOperation Extends Ens.BusinessOperation
{

Parameter INVOCATION = "Queue";

Method Judge(req As HolidayRush.Interop.AlertRequest, Output resp As HolidayRush.Interop.AlertResponse) As %Status
{
    set sc = $$$OK
    try {
        set run = ##class(HolidayRush.HumidityAlerts).Run("", req.Location)
        set resp = ##class(HolidayRush.Interop.AlertResponse).%New()
        set resp.Opened = run.opened, resp.Refreshed = run.refreshed, resp.Closed = run.closed
        if run.episode '= "" set resp.SpellStart = run.episode.start, resp.SpellHours = run.episode.hours, resp.SpellPeak = run.episode.peak
    } catch e {
        set sc = e.AsStatus()
    }
    quit sc
}

XData MessageMap
{
<MapItems>
<MapItem MessageType="HolidayRush.Interop.AlertRequest"><Method>Judge</Method></MapItem>
</MapItems>
}

}
