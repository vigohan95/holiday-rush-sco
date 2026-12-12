/// Hourly fallback for the weather feed when the production is not running.
/// The normal path is the "HolidayRush Weather Service" item in SC's production
/// (HolidayRush.Interop.*), which shows each pull in the Message Viewer. This task stays
/// scheduled (setup/install_api.sh) and stands down while that item is enabled in a running
/// production, so there is always exactly one hourly pull and NWS is not hit twice.
Class HolidayRush.HumidityTask Extends %SYS.Task.Definition
{

Parameter TaskName = "HolidayRush humidity feed";

Property Location As %String [ InitialExpression = "LOC-WARE-001" ];

Method OnTask() As %Status
{
    set sc = $$$OK
    try {
        if ##class(HolidayRush.Interop.Install).ServiceRunning() {
            set ^HolidayRush("humidity", "lastRun") = $listbuild($zdatetime($ztimestamp, 3), "skipped: production weather service is running")
            quit
        }
        set fetched = ##class(HolidayRush.HumidityFeed).FetchNWS(..Location)
        // same as the production service: no re-judge on a pull that didn't happen
        if fetched.error '= "" {
            set ^HolidayRush("humidity", "lastRun") = $listbuild($zdatetime($ztimestamp, 3), fetched.%ToJSON(), "skipped: "_fetched.error)
            quit
        }
        set run = ##class(HolidayRush.HumidityAlerts).Run("", ..Location)
        set ^HolidayRush("humidity", "lastRun") = $listbuild($zdatetime($ztimestamp, 3), fetched.%ToJSON(), run.opened, run.refreshed, run.closed)
    } catch e {
        set sc = e.AsStatus()
    }
    quit sc
}

}
