/// The open issues our KPIs raised (supplier and humidity), as an IRIS BI KPI so the native
/// dashboard can list them next to the cubes. Same filter as Overview.Issues.
Class HolidayRush.OpenIssuesKPI Extends %DeepSee.KPI
{

XData KPI [ XMLNamespace = "http://www.intersystems.com/deepsee/kpi" ]
{
<kpi name="HolidayRushOpenIssues" displayName="Open HolidayRush issues" sourceType="sql"
 sql="SELECT uid, triggerObjectId AS Kpi, impactedObjectType || ' ' || impactedObjectId AS Target, severity AS Severity, urgency AS Urgency, description AS Description FROM SC_Data.Issue WHERE triggerType = 'KPI' AND triggerObjectId %STARTSWITH 'HolidayRush' AND LOWER(status) &lt;&gt; 'closed' ORDER BY severity, urgency, triggerObjectId, impactedObjectId">
<property name="Kpi" columnNo="2"/>
<property name="Target" columnNo="3"/>
<property name="Severity" columnNo="4"/>
<property name="Urgency" columnNo="5"/>
<property name="Description" columnNo="6"/>
</kpi>
}

}
