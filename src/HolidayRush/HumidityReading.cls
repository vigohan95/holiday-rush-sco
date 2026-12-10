/// One humidity reading for a location, observed or forecast, always in UTC.
/// Feed keeps the live weather apart from the replay dataset: the replay sits on the contest
/// calendar (Nov 2026 - Jan 2027), which overlaps real dates, and the two must never mix.
/// Re-fetching the same hour replaces the row (a newer forecast wins), so the feed can
/// run every hour without piling up duplicates.
Class HolidayRush.HumidityReading Extends %Persistent [ SqlTableName = HumidityReading ]
{

Property LocationId As %String(MAXLEN = 64) [ Required ];

Property ObservedAt As %TimeStamp [ Required ];

/// observed | forecast
Property Kind As %String(VALUELIST = ",observed,forecast") [ Required ];

Property RelativeHumidity As %Numeric(SCALE = 1);

Property DewPointC As %Numeric(SCALE = 2);

Property TemperatureC As %Numeric(SCALE = 2);

/// Where it came from, e.g. "nws KCXY", "nws CTP/109,38", "open-meteo-archive 2025-12-19".
Property Source As %String(MAXLEN = 120);

Property FetchedAt As %TimeStamp;

/// live (weather API) | replay (CSV)
Property Feed As %String(VALUELIST = ",live,replay") [ InitialExpression = "live", Required ];

Index Hour On (LocationId, ObservedAt, Kind, Feed) [ Unique ];

/// Insert or replace the reading for (location, time, kind, feed). Returns 1 if a row was new.
ClassMethod Upsert(loc As %String, at As %String, kind As %String, rh As %Numeric, dew As %Numeric, temp As %Numeric, source As %String, feed As %String = "live") As %Boolean
{
    set r = ..HourOpen(loc, at, kind, feed), new = '$isobject(r)
    set:new r = ..%New()
    set r.LocationId = loc, r.ObservedAt = at, r.Kind = kind
    set r.RelativeHumidity = rh, r.DewPointC = dew, r.TemperatureC = temp
    set r.Source = source, r.Feed = feed, r.FetchedAt = $zdatetime($ztimestamp, 3)
    $$$ThrowOnError(r.%Save())
    quit new
}

Storage Default
{
<Data name="HumidityReadingDefaultData">
<Value name="1">
<Value>%%CLASSNAME</Value>
</Value>
<Value name="2">
<Value>LocationId</Value>
</Value>
<Value name="3">
<Value>ObservedAt</Value>
</Value>
<Value name="4">
<Value>Kind</Value>
</Value>
<Value name="5">
<Value>RelativeHumidity</Value>
</Value>
<Value name="6">
<Value>DewPointC</Value>
</Value>
<Value name="7">
<Value>TemperatureC</Value>
</Value>
<Value name="8">
<Value>Source</Value>
</Value>
<Value name="9">
<Value>FetchedAt</Value>
</Value>
<Value name="10">
<Value>Feed</Value>
</Value>
</Data>
<DataLocation>^HolidayRush.HumidityReadingD</DataLocation>
<DefaultData>HumidityReadingDefaultData</DefaultData>
<IdLocation>^HolidayRush.HumidityReadingD</IdLocation>
<IndexLocation>^HolidayRush.HumidityReadingI</IndexLocation>
<StreamLocation>^HolidayRush.HumidityReadingS</StreamLocation>
<Type>%Storage.Persistent</Type>
}

}
