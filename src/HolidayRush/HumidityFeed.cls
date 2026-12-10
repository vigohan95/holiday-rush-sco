/// Task 3 data in: humidity for a warehouse from a weather source, into HolidayRush.HumidityReading.
///
/// Live source is the US National Weather Service API (api.weather.gov: free, no key, the
/// official forecast for the warehouse's grid square). For the coordinates on the SCO
/// Location record it reads the nearest station's recent observations and the hourly
/// forecast for the next ~6 days. The second way in is a CSV of readings (LoadCsv), used
/// for the replay dataset that matches the contest calendar.
///
/// Outbound HTTPS uses the TLS config HolidayRushTLS (created by setup). If the instance
/// can only reach the internet through a proxy, set ^HolidayRush("proxy")="host:port".
Class HolidayRush.HumidityFeed
{

Parameter TLS = "HolidayRushTLS";

Parameter AGENT = "HolidayRush-SCO-contest";

/// Pull observations and the hourly forecast for one location. Returns counts.
ClassMethod FetchNWS(loc As %String = "LOC-WARE-001") As %DynamicObject
{
    set out = {"location": (loc), "source": "api.weather.gov", "observed": 0, "forecast": 0, "new": 0}
    set coords = ..Coordinates(loc)
    if coords = "" { set out.error = "no coordinates on Location "_loc quit out }
    set point = ..Get("/points/"_coords)
    set grid = point.properties.gridId_"/"_point.properties.gridX_","_point.properties.gridY
    set stations = ..Get("/gridpoints/"_grid_"/stations?limit=1")
    set station = stations.features.%Get(0).properties.stationIdentifier
    set out.station = station, out.grid = grid

    set obs = ..Get("/stations/"_station_"/observations?limit=72")
    set it = obs.features.%GetIterator()
    while it.%GetNext(, .f) {
        set p = f.properties
        continue:((p.relativeHumidity.value="")&&(p.dewpoint.value=""))
        set new = ##class(HolidayRush.HumidityReading).Upsert(loc, ..Utc(p.timestamp), "observed",
            ..R(p.relativeHumidity.value, 1), ..R(p.dewpoint.value, 2), ..R(p.temperature.value, 2), "nws "_station)
        set out.observed = out.observed + 1, out.new = out.new + new
    }

    set fc = ..Get("/gridpoints/"_grid_"/forecast/hourly?units=si")
    set it = fc.properties.periods.%GetIterator()
    while it.%GetNext(, .p) {
        set new = ##class(HolidayRush.HumidityReading).Upsert(loc, ..Utc(p.startTime), "forecast",
            ..R(p.relativeHumidity.value, 1), ..R(p.dewpoint.value, 2), ..R(p.temperature, 2), "nws "_grid)
        set out.forecast = out.forecast + 1, out.new = out.new + new
    }
    set out.cube = ##class(HolidayRush.HumidityCube).Refresh()
    quit out
}

/// Load readings from CSV text: LocationId,ObservedAtUtc,RelativeHumidity,DewPointC,TemperatureC,Source
/// (the replay dataset's header). Every row is stored as observed, feed "replay".
ClassMethod LoadCsv(stream As %Stream.Object) As %DynamicObject
{
    set out = {"rows": 0, "new": 0, "skipped": 0}
    do stream.Rewind()
    set header = $zstrip(stream.ReadLine(), "<>W", $char(13,65279))
    if $piece(header, ",", 1, 2) '= "LocationId,ObservedAtUtc" { set out.error = "unexpected header: "_$extract(header, 1, 80) quit out }
    while 'stream.AtEnd {
        set line = $zstrip(stream.ReadLine(), "<>W", $char(13))
        continue:line=""
        set at = $piece(line, ",", 2)
        if $zdatetimeh(at, 3, 1, , , , , , , "") = "" { set out.skipped = out.skipped + 1 continue }
        set new = ##class(HolidayRush.HumidityReading).Upsert($piece(line, ",", 1), at, "observed",
            $piece(line, ",", 3), $piece(line, ",", 4), $piece(line, ",", 5), $extract($piece(line, ",", 6, *), 1, 120), "replay")
        set out.rows = out.rows + 1, out.new = out.new + new
    }
    set out.cube = ##class(HolidayRush.HumidityCube).Refresh()
    quit out
}

/// "lat,lon" from SC_Data.Location.coordinates ("40.264070, -76.795410"), 4 decimals as NWS wants.
ClassMethod Coordinates(loc As %String) As %String
{
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT coordinates FROM SC_Data.Location WHERE uid = ?", loc)
    quit:'rs.%Next() ""
    set c = $translate(rs.coordinates, " ")
    quit:$length(c, ",")'=2 ""
    quit $fnumber($piece(c, ","), "", 4)_","_$fnumber($piece(c, ",", 2), "", 4)
}

ClassMethod Get(path As %String) As %DynamicObject
{
    set req = ##class(%Net.HttpRequest).%New()
    set req.Server = "api.weather.gov", req.Https = 1, req.SSLConfiguration = ..#TLS, req.Timeout = 30
    set proxy = $get(^HolidayRush("proxy"))
    if proxy '= "" set req.ProxyServer = $piece(proxy, ":"), req.ProxyPort = $piece(proxy, ":", 2), req.ProxyHTTPS = 1, req.ProxyTunnel = 1
    // NWS rejects requests without a User-Agent
    set req.UserAgent = ..#AGENT
    do req.SetHeader("Accept", "application/geo+json")
    $$$ThrowOnError(req.Get(path))
    if req.HttpResponse.StatusCode '= 200 {
        $$$ThrowStatus($$$ERROR($$$GeneralError, "api.weather.gov "_path_" -> "_req.HttpResponse.StatusCode))
    }
    quit ##class(%DynamicObject).%FromJSON(req.HttpResponse.Data)
}

/// ISO 8601 with offset ("2026-12-04T00:00:00-05:00", "...+00:00", "...Z") -> ODBC UTC.
ClassMethod Utc(iso As %String) As %String
{
    set local = $translate($extract(iso, 1, 19), "T", " ")
    set off = $extract(iso, 20, *), secs = 0
    if (off '= "") && (off '= "Z") {
        set secs = ($extract(off, 2, 3) * 3600) + ($extract(off, 5, 6) * 60)
        set:$extract(off)="+" secs = -secs
    }
    set h = $zdatetimeh(local, 3, 1)
    set t = ($piece(h, ",") * 86400) + $piece(h, ",", 2) + secs
    quit $zdatetime((t \ 86400)_","_(t # 86400), 3, 1)
}

ClassMethod R(v, places As %Integer) As %String
{
    quit $select(v = "": "", 1: $fnumber(v, "", places))
}

}
