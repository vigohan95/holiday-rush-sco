/// Hourly humidity feed as a production item: Ens.InboundAdapter wakes it every CallInterval
/// seconds (3600 in the production; it also fires once when the item starts), it asks the
/// NWS operation for a pull and, only if that worked, the alert operation to re-judge.
/// A failed pull leaves the open issue as it was rather than judging on stale readings.
Class HolidayRush.Interop.WeatherService Extends Ens.BusinessService
{

Parameter ADAPTER = "Ens.InboundAdapter";

Property Location As %String [ InitialExpression = "LOC-WARE-001" ];

Property FetchTarget As Ens.DataType.ConfigName [ InitialExpression = "HolidayRush NWS Weather" ];

Property AlertTarget As Ens.DataType.ConfigName [ InitialExpression = "HolidayRush Humidity Alerts" ];

Parameter SETTINGS = "Location:Basic,FetchTarget:Basic:selector?context={Ens.ContextSearch/ProductionItems?targets=1&productionName=@productionId},AlertTarget:Basic:selector?context={Ens.ContextSearch/ProductionItems?targets=1&productionName=@productionId}";

Method OnProcessInput(pInput As %RegisteredObject, Output pOutput As %RegisteredObject) As %Status
{
    set req = ##class(HolidayRush.Interop.FetchRequest).%New()
    set req.Location = ..Location
    set sc = ..SendRequestSync(..FetchTarget, req, .fetched, 120)
    quit:$$$ISERR(sc) sc
    set ask = ##class(HolidayRush.Interop.AlertRequest).%New()
    set ask.Location = ..Location
    quit ..SendRequestSync(..AlertTarget, ask, .judged, 120)
}

}
