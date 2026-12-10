/// Sales orders as of the snapshot, so the native dashboard can drill from "93 late orders"
/// down to the orders themselves. Late uses the same rule as Overview.Sales: still Open or
/// PartialShip and committed to ship before the as-of day. SCO's own SalesOrderCube judges
/// lateness against the server clock, which is why this one exists.
Class HolidayRush.SalesOrderCube Extends %DeepSee.CubeDefinition [ DependsOn = HolidayRush.Overview, ProcedureBlock ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="HolidayRushSalesOrders" displayName="Sales orders by ship state (as of snapshot)"
  sourceClass="SC.Data.SalesOrder" countMeasureName="Orders" defaultListing="Orders">
  <dimension name="ShipState" hasAll="true" allCaption="All orders">
    <hierarchy name="H1">
      <level name="ShipState" sourceExpression="##class(HolidayRush.Overview).OrderState(%source.orderStatus,%source.committedShipDate)"/>
    </hierarchy>
  </dimension>
  <dimension name="Customer" hasAll="true">
    <hierarchy name="H1"><level name="Customer" sourceProperty="customerId" nullReplacement="Unknown"/></hierarchy>
  </dimension>
  <dimension name="Status" hasAll="true">
    <hierarchy name="H1"><level name="Status" sourceExpression="$zconvert(%source.orderStatus,&quot;U&quot;)" nullReplacement="Unknown"/></hierarchy>
  </dimension>
  <dimension name="ShipBy" type="time" sourceProperty="committedShipDate" hasAll="true">
    <hierarchy name="H1">
      <level name="Month" timeFunction="MonthYear"/>
      <level name="Week" timeFunction="WeekYear"/>
      <level name="Day" timeFunction="DayMonthYear"/>
    </hierarchy>
  </dimension>
  <measure name="OrderValue" sourceProperty="orderValue" aggregate="SUM" type="number" formatString="$#,###.##"/>
  <listing name="Orders" fieldList="uid,customerId,orderStatus,committedShipDate,orderValue" orderBy="committedShipDate,uid"/>
</cube>
}

Parameter DOMAIN;

ClassMethod Refresh() As %Status
{
    quit ##class(%DeepSee.Utils).%BuildCube("HolidayRushSalesOrders", 0, 0)
}

}
