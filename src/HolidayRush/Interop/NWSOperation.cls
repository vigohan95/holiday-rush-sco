/// Outbound side of the weather feed: one FetchRequest, one pull from api.weather.gov
/// (HolidayRush.HumidityFeed.FetchNWS), humidity cube rebuilt. A failed call comes back
/// as an error status, so it lands in the Event Log and the message shows as errored.
Class HolidayRush.Interop.NWSOperation Extends Ens.BusinessOperation
{

Parameter INVOCATION = "Queue";

Method Fetch(req As HolidayRush.Interop.FetchRequest, Output resp As HolidayRush.Interop.FetchResponse) As %Status
{
    set sc = $$$OK
    try {
        set out = ##class(HolidayRush.HumidityFeed).FetchNWS(req.Location)
        if out.error '= "" { set sc = $$$ERROR($$$GeneralError, out.error) quit }
        set resp = ##class(HolidayRush.Interop.FetchResponse).%New()
        set resp.Location = req.Location, resp.Station = out.station, resp.Grid = out.grid
        set resp.Observed = out.observed, resp.Forecast = out.forecast, resp.New = out.new
        if 'out.cube $$$LOGWARNING("humidity cube rebuild failed after the pull")
    } catch e {
        set sc = e.AsStatus()
    }
    quit sc
}

XData MessageMap
{
<MapItems>
<MapItem MessageType="HolidayRush.Interop.FetchRequest"><Method>Fetch</Method></MapItem>
</MapItems>
}

}
