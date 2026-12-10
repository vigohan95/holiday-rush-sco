/// Task 3: one open issue per warehouse while damp air is on its way or already in.
///
/// Rule (same as humidity.py, which checks it from the CSV alone):
/// - basis "zone" (default): the humidity outdoor air reaches once it drifts into a cool,
///   drafty part of the warehouse, from the outdoor dew point and a zone temperature
///   (default 10 C). Plain outdoor RH is high nearly every other day in a Pennsylvania
///   winter, so alerting on it would train Sam to ignore the alert. basis "outdoor" is
///   still there for anyone who wants it.
/// - one value per UTC hour (highest reading in the hour; observed beats forecast);
/// - an episode is 3+ consecutive hours at or over the limit (default 70%);
/// - the alert is the first episode still going at as-of or starting within 72 hours.
///
/// The issue says when it starts, how long, how bad, and how many units of moisture-
/// sensitive stock (cookies, candy, snacks by default) sit in that warehouse right now.
/// Later runs refresh it; when no episode is left in the window it is closed with a note.
/// feed "live" reads the weather API rows; "replay" reads the CSV rows and keeps its own
/// issues (trigger HolidayRushHumidityReplay), so the hourly live task never closes a demo.
Class HolidayRush.HumidityAlerts
{

Parameter KPINAME = "HolidayRushHumidity";

Parameter ZONEC = 10;

Parameter LIMIT = 70;

Parameter MINHOURS = 3;

Parameter HORIZON = 72;

/// Product categories that go stale or sticky in damp air.
Parameter SENSITIVE = "Cookies,Candy,Snacks";

/// Hours of history read before as-of, so an episode that started earlier is seen whole.
Parameter LOOKBACK = 96;

/// asOf is ODBC UTC ("2026-12-15 13:00:00"); empty means now.
ClassMethod Run(asOf As %String = "", loc As %String = "LOC-WARE-001", basis As %String = "zone", limit As %Numeric = "", minHours As %Integer = "", horizon As %Integer = "", zoneC As %Numeric = "", feed As %String = "live") As %DynamicObject
{
    set kpi = ..Kpi(feed)
    set:asOf="" asOf = $zdatetime($ztimestamp, 3, 1)
    set:limit="" limit = ..#LIMIT
    set:minHours="" minHours = ..#MINHOURS
    set:horizon="" horizon = ..#HORIZON
    set:zoneC="" zoneC = ..#ZONEC
    set rule = {"feed": (feed), "basis": (basis), "limit": (+limit), "minHours": (+minHours), "horizonHours": (+horizon)}
    set:basis="zone" rule.zoneC = +zoneC
    set out = {"asOf": (asOf), "location": (loc), "rule": (rule), "readings": 0, "opened": 0, "refreshed": 0, "closed": 0}

    set n = ..Series(loc, asOf, basis, zoneC, horizon, feed, .series)
    set out.readings = n
    set ep = ..Next(.series, ..Hour(asOf), limit, minHours, horizon)
    set issue = ..OpenIssue(loc, kpi)
    if ep '= "" {
        set ep.softGoods = ..SoftGoods(loc, $extract(asOf, 1, 10))
        if issue = "" {
            set issue = ##class(SC.Data.Issue).%New()
            // the same spell can be closed and opened again (forecast wobbles), so uids carry a counter
            set issue.uid = "HR-HUM-"_loc_"-"_$translate($extract(ep.start, 1, 13), "- ")_"-"_$increment(^HolidayRush("humidityIssue"))
            set issue.triggerType = "KPI", issue.triggerObjectId = kpi
            set issue.impactedObjectType = "Location", issue.impactedObjectId = loc
            set issue.issueCategory = "Humidity", issue.status = "open"
            set out.opened = out.opened + 1
        } else {
            set out.refreshed = out.refreshed + 1
        }
        set issue.description = $extract(..Describe(ep, rule), 1, 128)
        set data = {"asOf": (asOf), "rule": (rule), "episode": (ep)}
        set issue.issueData = $extract(data.%ToJSON(), 1, 512)
        set issue.severity = $select((ep.peak >= 90) || (ep.hours >= 12): 2, 1: 3)
        set issue.urgency = $select(ep.ongoing: 1, ep.startsInHours <= 24: 2, 1: 3)
        $$$ThrowOnError(issue.%Save())
        set out.episode = ep
    } elseif issue '= "" {
        set issue.status = "closed", issue.closeTime = $zdatetime($ztimestamp, 3)
        set issue.resolutionType = "noLongerValid"
        set issue.resolutionNote = "No damp spell left within "_horizon_" h of "_asOf_" UTC ("_basis_" basis, "_limit_"% for "_minHours_"+ h)."
        $$$ThrowOnError(issue.%Save())
        set out.closed = out.closed + 1
    }
    set out.open = ..List(kpi)
    quit out
}

/// Fills series(hourIndex) = value for the window around asOf. Returns readings used.
ClassMethod Series(loc As %String, asOf As %String, basis As %String, zoneC As %Numeric, horizon As %Integer, feed As %String, Output series) As %Integer
{
    kill series
    set h0 = ..Hour(asOf)
    set from = ..HourTs(h0 - ..#LOOKBACK), to = ..HourTs(h0 + horizon + ..#LOOKBACK)
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT ObservedAt, Kind, RelativeHumidity, DewPointC FROM HolidayRush.HumidityReading "
        _"WHERE LocationId = ? AND Feed = ? AND ObservedAt >= ? AND ObservedAt < ?", loc, feed, from, to)
    set n = 0
    while rs.%Next() {
        if basis = "zone" {
            continue:rs.DewPointC=""
            set v = ..ZoneRh(rs.DewPointC, zoneC)
        } else {
            continue:rs.RelativeHumidity=""
            set v = $fnumber(rs.RelativeHumidity, "", 1)
        }
        set h = ..Hour(rs.ObservedAt), rank = (rs.Kind = "observed"), n = n + 1
        if '$data(series(h), cur) || (rank > $list(cur, 1)) || ((rank = $list(cur, 1)) && (v > $list(cur, 2))) {
            set series(h) = $listbuild(rank, v)
        }
    }
    set h = "" for { set h = $order(series(h)) quit:h=""  set series(h) = $list(series(h), 2) }
    quit n
}

/// First episode (>= minHours consecutive hours at or over limit) that is still going at
/// hour h0 or starts by h0 + horizon. Returns "" or {start,end,hours,peak,ongoing,startsInHours}.
ClassMethod Next(ByRef series, h0 As %Integer, limit As %Numeric, minHours As %Integer, horizon As %Integer) As %DynamicObject
{
    set found = "", runStart = "", prev = "", peak = 0
    set h = ""
    for {
        set h = $order(series(h))
        // close the current run when the next hour breaks it (or at the end)
        if (runStart '= "") && ((h = "") || (h - prev '= 1) || (series(h) < limit)) {
            set len = prev - runStart + 1
            if (len >= minHours) && (prev >= h0) && (runStart <= (h0 + horizon)) {
                set found = {"start": (..HourTs(runStart)), "end": (..HourTs(prev)), "hours": (len), "peak": (+peak),
                    "startsInHours": ($select(runStart > h0: runStart - h0, 1: 0))}
                do found.%Set("ongoing", (runStart <= h0), "boolean")
                quit
            }
            set runStart = "", peak = 0
        }
        quit:h=""
        if series(h) >= limit {
            set:runStart="" runStart = h
            set:series(h)>peak peak = series(h)
        }
        set prev = h
    }
    quit found
}

/// Relative humidity (%, 1 decimal) of air with this dew point once it sits at zoneC. Magnus.
ClassMethod ZoneRh(dew As %Numeric, zoneC As %Numeric) As %Numeric
{
    set v = 100 * $zexp(17.62 * dew / (243.12 + dew)) / $zexp(17.62 * zoneC / (243.12 + zoneC))
    quit $fnumber($select(v > 100: 100, 1: v), "", 1)
}

/// Damp / Dry for the cube, on the default zone rule; Unknown without a dew point.
ClassMethod Band(dew As %Numeric) As %String
{
    if dew = "" quit "Unknown"
    quit $select(..ZoneRh(dew, ..#ZONEC) >= ..#LIMIT: "Damp", 1: "Dry")
}

ClassMethod ZoneRhOrEmpty(dew As %Numeric) As %Numeric
{
    quit $select(dew = "": "", 1: ..ZoneRh(dew, ..#ZONEC))
}

/// Units of moisture-sensitive stock on hand at loc on date d (not yet expired).
ClassMethod SoftGoods(loc As %String, d As %String) As %DynamicObject
{
    set cats = $listfromstring(..#SENSITIVE)
    set out = {"categories": ($listtostring(cats, ", ")), "units": 0, "top": []}
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT %EXACT(p.uid) AS uid, %EXACT(p.name) AS name, %EXACT(p.productCategory) AS category, SUM(i.quantity) AS units FROM SC_Data.ProductInventory i "
        _"JOIN SC_Data.Product p ON p.uid = i.productId WHERE i.siteLocationId = ? AND i.quantity > 0 "
        _"AND (i.expirationDate IS NULL OR i.expirationDate > ?) GROUP BY %EXACT(p.uid), %EXACT(p.name), %EXACT(p.productCategory) ORDER BY units DESC, uid", loc, d)
    while rs.%Next() {
        continue:'$listfind(cats, rs.category)
        set out.units = out.units + rs.units
        do:out.top.%Size()<3 out.top.%Push({"item": (rs.uid), "name": (rs.name), "units": (+rs.units)})
    }
    quit out
}

/// e.g. "Damp air 70%+ in drafty zone (10C): Fri 12-18 00:00 EST, 12 h, peak 100%. In 64 h. 2,315 soft-goods units on hand"
ClassMethod Describe(ep As %DynamicObject, rule As %DynamicObject) As %String
{
    // December in Harrisburg is EST, UTC-5; times are shown the way Sam reads a clock
    set h = ..Hour(ep.start) - 5, d = h \ 24
    set when = $piece("Thu Fri Sat Sun Mon Tue Wed", " ", (d # 7) + 1)_" "_$extract($zdate(d, 3), 6, 10)_" "_$translate($justify(h # 24, 2), " ", 0)_":00 EST"
    set what = $select(rule.basis = "zone": "Damp air "_rule.limit_"%+ in drafty zone ("_rule.zoneC_"C)", 1: "Outdoor RH "_rule.limit_"%+")
    set lead = $select(ep.ongoing: "Now.", 1: "In "_ep.startsInHours_" h.")
    quit what_": "_when_", "_ep.hours_" h, peak "_ep.peak_"%. "_lead_" "_$fnumber(ep.softGoods.units, ",")_" soft-goods units on hand"
}

ClassMethod Kpi(feed As %String = "live") As %String
{
    quit ..#KPINAME_$select(feed = "replay": "Replay", 1: "")
}

ClassMethod OpenIssue(loc As %String, kpi As %String) As SC.Data.Issue
{
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT ID FROM SC_Data.Issue WHERE triggerType = 'KPI' AND triggerObjectId = ? "
        _"AND impactedObjectId = ? AND LOWER(status) <> 'closed' ORDER BY ID DESC", kpi, loc)
    quit $select(rs.%Next(): ##class(SC.Data.Issue).%OpenId(rs.ID), 1: "")
}

ClassMethod List(kpi As %String = {..#KPINAME}) As %DynamicArray
{
    set out = []
    set rs = ##class(%SQL.Statement).%ExecDirect(, "SELECT uid, impactedObjectId, severity, urgency, description FROM SC_Data.Issue "
        _"WHERE triggerType = 'KPI' AND triggerObjectId = ? AND LOWER(status) <> 'closed' ORDER BY urgency, severity", kpi)
    while rs.%Next() {
        do out.%Push({"uid": (rs.uid), "location": (rs.impactedObjectId), "severity": (+rs.severity), "urgency": (+rs.urgency), "description": (rs.description)})
    }
    quit out
}

/// Hours since $horolog day 0 for an ODBC timestamp.
ClassMethod Hour(ts As %String) As %Integer
{
    set h = $zdatetimeh(ts, 3, 1)
    quit ($piece(h, ",") * 24) + ($piece(h, ",", 2) \ 3600)
}

ClassMethod HourTs(h As %Integer) As %String
{
    quit $zdatetime((h \ 24)_","_((h # 24) * 3600), 3, 1)
}

}
