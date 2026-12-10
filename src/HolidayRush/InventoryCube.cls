/// Inventory lots by shelf state as of the snapshot, for the "expiring inventory" KPI on the
/// dashboard (setup/kpis/expiring-lots.json). Shelf uses the Task 2 rule: a lot with more than
/// 21 calendar days left ships, 0-21 days is Within21Days, past expiry is Expired.
/// Built by setup/install_api.sh; rebuild after reloading inventory or changing ^HolidayRush("asOf").
Class HolidayRush.InventoryCube Extends %DeepSee.CubeDefinition [ DependsOn = HolidayRush.Overview, ProcedureBlock ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="HolidayRushInventory" displayName="Inventory lots by shelf state (as of snapshot)"
  sourceClass="SC.Data.ProductInventory" countMeasureName="Lots" defaultListing="Lots">
  <dimension name="Shelf" hasAll="true" allCaption="All lots">
    <hierarchy name="H1">
      <level name="Shelf" sourceExpression="##class(HolidayRush.Overview).Shelf(%source.quantity,%source.expirationDate)"/>
    </hierarchy>
  </dimension>
  <dimension name="Product" hasAll="true">
    <hierarchy name="H1"><level name="Product" sourceProperty="productId"/></hierarchy>
  </dimension>
  <dimension name="Location" hasAll="true">
    <hierarchy name="H1"><level name="Location" sourceProperty="siteLocationId"/></hierarchy>
  </dimension>
  <dimension name="Expires" type="time" sourceProperty="expirationDate" hasAll="true">
    <hierarchy name="H1">
      <level name="Month" timeFunction="MonthYear"/>
      <level name="Week" timeFunction="WeekYear"/>
    </hierarchy>
  </dimension>
  <measure name="Units" sourceProperty="quantity" aggregate="SUM" type="number"/>
  <listing name="Lots" fieldList="uid,productId,siteLocationId,quantity,expirationDate"/>
</cube>
}

Parameter DOMAIN;

ClassMethod Refresh() As %Status
{
    quit ##class(%DeepSee.Utils).%BuildCube("HolidayRushInventory", 0, 0)
}

}
