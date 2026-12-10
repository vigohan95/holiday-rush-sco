Class HolidayRush.Interop.AlertResponse Extends Ens.Response
{

Property Opened As %Integer;

Property Refreshed As %Integer;

Property Closed As %Integer;

/// Start of the damp spell the open issue is about (ODBC UTC), empty when none.
Property SpellStart As %String;

Property SpellHours As %Integer;

Property SpellPeak As %Numeric;

}
