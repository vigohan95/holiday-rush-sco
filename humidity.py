"""Task 3 reference: when is the air damp enough to hurt soft goods, from readings alone.

Same rule as HolidayRush.HumidityAlerts, so the IRIS issues can be checked against
something that never touched IRIS.

Why not just "outdoor humidity is high": in a Harrisburg winter the outdoor relative
humidity sits at 85%+ for 3 hours or more every other day (32 times between Nov 20 and
Jan 31 in the replay data). Cold air holds little water; what reaches the drafty end of
the warehouse is that water, warmed up a little. So the default basis is the humidity
the outdoor air would have once it drifts into a cool drafty zone (default 10 C):

    zone RH = 100 * e(dew point) / e(zone temperature)     (Magnus, e in hPa)

At 10 C and a 70% limit that is 6 episodes in the same ten weeks, the winter storms.
basis="outdoor" keeps the plain outdoor reading for anyone who wants it.

An episode is a run of consecutive hours at or over the limit, at least min_hours long.
Several readings in one hour: the highest counts. Observed beats forecast for the same hour.
An alert is the first episode still going at as_of or starting within horizon_hours of it.
"""
import csv
import math
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

ZONE_C = 10.0
LIMIT = 70.0
MIN_HOURS = 3
HORIZON_HOURS = 72


def _r1(x):
    return float(Decimal(repr(x)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


def _e(t):
    return 6.112 * math.exp(17.62 * t / (243.12 + t))


def zone_rh(dew_c, zone_c=ZONE_C):
    """Relative humidity of outdoor air (given its dew point) once it sits at zone_c."""
    return _r1(min(100.0, 100.0 * _e(dew_c) / _e(zone_c)))


def hourly(readings, basis="zone", zone_c=ZONE_C):
    """readings: dicts with at (datetime, UTC), rh, dew, kind ('observed'|'forecast').
    Returns {hour: value}, one value per UTC hour."""
    best = {}
    for r in readings:
        if basis == "zone":
            if r.get("dew") is None:
                continue
            v = zone_rh(r["dew"], zone_c)
        else:
            if r.get("rh") is None:
                continue
            v = _r1(r["rh"])
        h = r["at"].replace(minute=0, second=0, microsecond=0)
        rank = 1 if r.get("kind", "observed") == "observed" else 0
        cur = best.get(h)
        if cur is None or (rank, v) > cur:
            best[h] = (rank, v)
    return {h: v for h, (rank, v) in best.items()}


def episodes(series, limit=LIMIT, min_hours=MIN_HOURS):
    """Runs of consecutive hours >= limit. A missing hour breaks the run."""
    out, run = [], []
    for h in sorted(series):
        if series[h] >= limit and (not run or h - run[-1] == timedelta(hours=1)):
            run.append(h)
            continue
        if len(run) >= min_hours:
            out.append(run)
        run = [h] if series[h] >= limit else []
    if len(run) >= min_hours:
        out.append(run)
    return [{"start": r[0], "end": r[-1], "hours": len(r), "peak": max(series[h] for h in r)} for r in out]


def alert(series, as_of, limit=LIMIT, min_hours=MIN_HOURS, horizon_hours=HORIZON_HOURS):
    """The episode Sam should hear about at as_of, or None."""
    last = as_of + timedelta(hours=horizon_hours)
    for ep in episodes(series, limit, min_hours):
        if ep["end"] >= as_of.replace(minute=0, second=0, microsecond=0) and ep["start"] <= last:
            ep = dict(ep)
            ep["ongoing"] = ep["start"] <= as_of
            ep["startsInHours"] = max(0, math.ceil((ep["start"] - as_of).total_seconds() / 3600))
            return ep
    return None


def load_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{"at": datetime.strptime(r["ObservedAtUtc"], "%Y-%m-%d %H:%M:%S"),
                 "rh": float(r["RelativeHumidity"]), "dew": float(r["DewPointC"]),
                 "kind": "observed"} for r in csv.DictReader(f)]


SENSITIVE = ("Cookies", "Candy", "Snacks")


def soft_goods(dataset, loc, day, categories=SENSITIVE):
    """Units of moisture-sensitive stock on hand at loc that haven't expired by the start of day."""
    with open(f"{dataset}/products.csv", newline="", encoding="utf-8-sig") as f:
        cat = {r["ID"]: r["Category"] for r in csv.DictReader(f)}
    cutoff = datetime.combine(day, datetime.min.time())
    units = 0.0
    with open(f"{dataset}/productInventory.csv", newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            q = float(r["Quantity"] or 0)
            exp = (r["ExpirationDate"] or "").strip()
            if r["LocationId"] != loc or q <= 0 or cat.get(r["ProductId"]) not in categories:
                continue
            if exp and datetime.strptime(exp, "%Y-%m-%d %H:%M:%S") <= cutoff:
                continue
            units += q
    return units
