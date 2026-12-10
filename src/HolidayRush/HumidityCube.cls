/// Humidity readings as a cube, so the damp-hours KPI can live in SCO's own KPI list
/// (setup/kpis/humidity-damp-hours.json) next to the supplier one.
/// Band uses the same rule as HumidityAlerts: outdoor dew point carried into the 10 C
/// drafty zone, 70% or more is Damp. Rebuilt after every fetch and CSV load (Refresh).
Class HolidayRush.HumidityCube Extends %DeepSee.CubeDefinition [ DependsOn = HolidayRush.HumidityReading, ProcedureBlock ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="HolidayRushHumidity" displayName="Warehouse humidity (zone basis)"
  sourceClass="HolidayRush.HumidityReading" countMeasureName="Hours" defaultListing="Readings">
  <dimension name="Feed" hasAll="true">
    <hierarchy name="H1"><level name="Feed" sourceProperty="Feed"/></hierarchy>
  </dimension>
  <dimension name="Kind" hasAll="true">
    <hierarchy name="H1"><level name="Kind" sourceProperty="Kind"/></hierarchy>
  </dimension>
  <dimension name="Location" hasAll="true">
    <hierarchy name="H1"><level name="Location" sourceProperty="LocationId"/></hierarchy>
  </dimension>
  <dimension name="Band" hasAll="true">
    <hierarchy name="H1"><level name="Band" sourceExpression="##class(HolidayRush.HumidityAlerts).Band(%source.DewPointC)" nullReplacement="Unknown"/></hierarchy>
  </dimension>
  <dimension name="Observed" type="time" sourceProperty="ObservedAt" hasAll="true">
    <hierarchy name="H1">
      <level name="Week" timeFunction="WeekYear"/>
      <level name="Day" timeFunction="DayMonthYear"/>
    </hierarchy>
  </dimension>
  <measure name="ZoneRH" sourceExpression="##class(HolidayRush.HumidityAlerts).ZoneRhOrEmpty(%source.DewPointC)" aggregate="AVG" type="number" formatString="#.#"/>
  <measure name="PeakZoneRH" sourceExpression="##class(HolidayRush.HumidityAlerts).ZoneRhOrEmpty(%source.DewPointC)" aggregate="MAX" type="number" formatString="#.#"/>
  <measure name="OutdoorRH" sourceProperty="RelativeHumidity" aggregate="AVG" type="number" formatString="#.#"/>
  <listing name="Readings" fieldList="LocationId,ObservedAt,Kind,Feed,RelativeHumidity,DewPointC,TemperatureC,Source"/>
</cube>
}

Parameter DOMAIN;

/// Small table (a few thousand hours), so a full rebuild is quicker than keeping sync state.
ClassMethod Refresh() As %Status
{
    quit ##class(%DeepSee.Utils).%BuildCube("HolidayRushHumidity", 0, 0)
}

}
