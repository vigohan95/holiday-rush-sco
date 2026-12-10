/// Supplier delivery cube for Task 1. Built on SC_Data.SupplyShipment like SCO's
/// SupplyShipmentCube, but the delivery status is judged as of the snapshot date
/// (HolidayRush.SupplierKpi), so in-transit loads past their promise show up as
/// Overdue instead of being timed against the server clock.
/// [Measures].[OnTimeRate] is an AVG of a 1/0 flag that is empty for loads not yet
/// delivered, so it is the on-time share of delivered shipments at any level.
Class HolidayRush.SupplierDeliveryCube Extends %DeepSee.CubeDefinition [ DependsOn = HolidayRush.SupplierKpi, ProcedureBlock ]
{

XData Cube [ XMLNamespace = "http://www.intersystems.com/deepsee" ]
{
<cube name="HolidayRushSupplierDelivery" displayName="Supplier delivery (as of snapshot)"
  sourceClass="SC.Data.SupplyShipment" countMeasureName="Shipments" defaultListing="Shipments">
  <dimension name="Supplier" hasAll="true" allCaption="All suppliers">
    <hierarchy name="H1">
      <level name="Type" sourceExpression="##class(HolidayRush.SupplierKpi).SupplierType(%source.supplierId)" nullReplacement="Unknown"/>
      <level name="Supplier" sourceProperty="supplierId">
        <property name="Name" sourceExpression="##class(SC.Core.Util.CubeUtil).getSupplierName(%source.supplierId)" isName="true"/>
      </level>
    </hierarchy>
  </dimension>
  <dimension name="DeliveryStatus" hasAll="true" allCaption="All shipments">
    <hierarchy name="H1">
      <level name="Status" sourceExpression="##class(HolidayRush.SupplierKpi).Status(%source.committedTimeOfArrival,%source.actualTimeOfArrival,%source.actualShipDate)"/>
    </hierarchy>
  </dimension>
  <dimension name="Promised" type="time" sourceProperty="committedTimeOfArrival" hasAll="true">
    <hierarchy name="H1">
      <level name="Month" timeFunction="MonthYear"/>
      <level name="Week" timeFunction="WeekYear"/>
      <level name="Day" timeFunction="DayMonthYear"/>
    </hierarchy>
  </dimension>
  <dimension name="Carrier" hasAll="true">
    <hierarchy name="H1">
      <level name="Carrier" sourceExpression="##class(SC.Core.Util.CubeUtil).getCarrierName(%source.carrierId)" nullReplacement="Unknown"/>
    </hierarchy>
  </dimension>
  <measure name="OnTimeRate" sourceExpression="##class(HolidayRush.SupplierKpi).OnTimeFlag(%source.committedTimeOfArrival,%source.actualTimeOfArrival,%source.actualShipDate)" aggregate="AVG" type="number" formatString="#.#%"/>
  <measure name="DaysLate" sourceExpression="##class(HolidayRush.SupplierKpi).DaysLate(%source.committedTimeOfArrival,%source.actualTimeOfArrival,%source.actualShipDate)" aggregate="SUM" type="integer"/>
  <measure name="WorstDaysLate" sourceExpression="##class(HolidayRush.SupplierKpi).DaysLate(%source.committedTimeOfArrival,%source.actualTimeOfArrival,%source.actualShipDate)" aggregate="MAX" type="integer"/>
  <listing name="Shipments" fieldList="uid,supplierId,carrierId,actualShipDate,committedTimeOfArrival,actualTimeOfArrival,status"/>
</cube>
}

Parameter DOMAIN;

}
