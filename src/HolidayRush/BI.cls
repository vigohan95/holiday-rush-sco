/// The native IRIS BI side of Task 4: five pivots on our four cubes, a KPI listing the open
/// issues, and one dashboard, "HolidayRush/Warehouse LOC-WARE-001". Compiling this class
/// imports them into the SC namespace's BI library (User Portal, Analyzer), so they ship with
/// the code instead of being clicked together by hand. Every cell can be drilled to its rows:
/// shipments, lots, sales orders or humidity readings.
Class HolidayRush.BI Extends %DeepSee.UserLibrary.Container [ DependsOn = (HolidayRush.SupplierDeliveryCube, HolidayRush.InventoryCube, HolidayRush.SalesOrderCube, HolidayRush.HumidityCube, HolidayRush.OpenIssuesKPI) ]
{

XData Contents [ XMLNamespace = "http://www.intersystems.com/deepsee/library" ]
{
<items>
<pivot name="Supplier scorecard" folderName="HolidayRush" title="On-time delivery by supplier" cubeName="HolidayRushSupplierDelivery" shared="true" public="true" showEmptyRows="false" listing="Shipments">
  <rowLevel spec="[Supplier].[H1].[Supplier].Members" text="Supplier"/>
  <measure spec="[Measures].[OnTimeRate]" text="On time"/>
  <measure spec="[Measures].[Shipments]" text="Shipments"/>
  <measure spec="[Measures].[DaysLate]" text="Days late (sum)"/>
  <measure spec="[Measures].[WorstDaysLate]" text="Worst days late"/>
</pivot>
<pivot name="Shipments by status" folderName="HolidayRush" title="Shipments by delivery status" cubeName="HolidayRushSupplierDelivery" shared="true" public="true" showEmptyRows="false" listing="Shipments">
  <rowLevel spec="[Supplier].[H1].[Supplier].Members" text="Supplier"/>
  <columnLevel spec="[DeliveryStatus].[H1].[Status].Members" text="Status"/>
  <measure spec="[Measures].[Shipments]" text="Shipments"/>
</pivot>
<pivot name="Inventory by shelf state" folderName="HolidayRush" title="Lots by shelf state (21-day rule)" cubeName="HolidayRushInventory" shared="true" public="true" showEmptyRows="false" listing="Lots" rowTotals="true">
  <rowLevel spec="[Shelf].[H1].[Shelf].Members" text="Shelf state"/>
  <measure spec="[Measures].[Lots]" text="Lots"/>
  <measure spec="[Measures].[Units]" text="Units"/>
</pivot>
<pivot name="Late sales orders" folderName="HolidayRush" title="Late sales orders by customer" cubeName="HolidayRushSalesOrders" shared="true" public="true" showEmptyRows="false" listing="Orders" rowTotals="true">
  <rowLevel spec="[Customer].[H1].[Customer].Members" text="Customer"/>
  <measure spec="[Measures].[Orders]" text="Orders"/>
  <measure spec="[Measures].[OrderValue]" text="Order value"/>
  <filter spec="[ShipState].[H1].[ShipState].&amp;[Late]" text="Late"/>
</pivot>
<pivot name="Damp hours by week" folderName="HolidayRush" title="Replayed hours by humidity band, per week" cubeName="HolidayRushHumidity" shared="true" public="true" showEmptyRows="false" listing="Readings">
  <rowLevel spec="[Observed].[H1].[Week].Members" text="Week"/>
  <columnLevel spec="[Band].[H1].[Band].Members" text="Band"/>
  <measure spec="[Measures].[Hours]" text="Hours"/>
  <filter spec="[Feed].[H1].[Feed].&amp;[replay]" text="replay"/>
</pivot>
<dashboard name="Warehouse LOC-WARE-001" folderName="HolidayRush" title="Holiday Rush: warehouse LOC-WARE-001 as of 2026-12-11" shared="true" public="true" snapTo="true" snapGrid="true" gridRows="12" gridCols="12" canResize="true" canModify="true" showTitleBar="true">
  <widget name="Suppliers" type="pivot" subtype="pivot" title="Supplier on-time rate (8 h band)" dataSource="HolidayRush/Supplier scorecard.pivot" homeRowL="0" homeColL="0" colSpanL="6" rowSpanL="4" showToolbar="true"/>
  <widget name="Status" type="pivot" subtype="barChartStacked" title="Shipments by status" dataSource="HolidayRush/Shipments by status.pivot" homeRowL="0" homeColL="6" colSpanL="6" rowSpanL="4" showToolbar="true"/>
  <widget name="Shelf" type="pivot" subtype="pivot" title="Inventory: what can ship" dataSource="HolidayRush/Inventory by shelf state.pivot" homeRowL="4" homeColL="0" colSpanL="4" rowSpanL="4" showToolbar="true"/>
  <widget name="Late" type="pivot" subtype="pivot" title="Late sales orders" dataSource="HolidayRush/Late sales orders.pivot" homeRowL="4" homeColL="4" colSpanL="4" rowSpanL="4" showToolbar="true"/>
  <widget name="Damp" type="pivot" subtype="columnChartStacked" title="Humidity replay (Open-Meteo data, CC BY 4.0): hours per band" dataSource="HolidayRush/Damp hours by week.pivot" homeRowL="4" homeColL="8" colSpanL="4" rowSpanL="4" showToolbar="true">
    <!-- Open-Meteo's licence asks for a link to them next to their data; a title is plain text, so the link is a toolbar button on the chart itself -->
    <control name="WeatherCredit" action="newWindow" target="" targetProperty="https://open-meteo.com/" location="widget" type="auto" label="Weather data by Open-Meteo.com" title="Open-Meteo.com, CC BY 4.0, shifted +364 days"/>
  </widget>
  <widget name="Issues" type="pivot" subtype="pivot" title="Open HolidayRush issues" dataSource="HolidayRushOpenIssues.kpi" homeRowL="8" homeColL="0" colSpanL="12" rowSpanL="4" showToolbar="true"/>
</dashboard>
</items>
}

}
