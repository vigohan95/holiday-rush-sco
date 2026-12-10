/// What one api.weather.gov pull stored.
Class HolidayRush.Interop.FetchResponse Extends Ens.Response
{

Property Location As %String;

Property Station As %String;

Property Grid As %String;

Property Observed As %Integer;

Property Forecast As %Integer;

/// Readings that were not in the table before this pull.
Property New As %Integer;

}
