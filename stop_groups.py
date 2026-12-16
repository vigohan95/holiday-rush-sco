"""Group today's packable late orders by nearby ship-to stops (Ideas portal DP-I-134).

Plain-Python reference for the Embedded Python method that will run in IRIS.
The picks come from one warehouse-wide allocation, so grouping never moves stock
between orders: every order lands in exactly one group with the picks it already had.
"""
from collections import Counter
from itertools import combinations
from math import asin, cos, isfinite, radians, sin, sqrt


def km(a, b):
    (y, x), (v, u) = a, b
    h = sin((y - v) / 2) ** 2 + cos(y) * cos(v) * sin((x - u) / 2) ** 2
    return 12742 * asin(sqrt(min(1, h)))


def parse_coords(text):
    lat, lon = (float(s) for s in text.split(","))
    if not (isfinite(lat) and isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180):
        raise ValueError("bad coordinates " + text)
    return radians(lat), radians(lon)


def cluster(stops, dist, limit_km):
    # Complete linkage: a merge is allowed only if every pair of stops in the result stays within the limit,
    # so the limit is a promise about the whole truck run, not just about neighbours.
    groups = [(s,) for s in sorted(stops)]
    while len(groups) > 1:
        gap, left, right = min((max(dist[i, j] for i in a for j in b), a, b)
                               for a, b in combinations(groups, 2))
        if gap > limit_km:
            break
        groups.remove(left)
        groups.remove(right)
        groups.append(tuple(sorted(left + right)))
        groups.sort()
    return groups


def picks(orders):
    total = Counter()
    for o in orders:
        for line in o["lines"]:
            if line["action"] != "pack":
                continue
            for p in line.get("picks", []):
                total[p["part"], p["lot"]] += p["quantity"]
    return total


def group_orders(report, ship_to, coords, limit_km=50.0):
    """report: DecideJSON output; ship_to: order id -> location id; coords: location id -> (lat, lon) radians."""
    if not (isfinite(limit_km) and 0 <= limit_km <= 1000):
        raise ValueError("limit_km must be a number from 0 to 1000")
    work = [o for o in report["orders"] if any(line["action"] == "pack" for line in o["lines"])]
    stops = {ship_to[o["order"]] for o in work}
    missing = sorted(s for s in stops if s not in coords)
    if missing:
        raise ValueError("no coordinates for " + ", ".join(missing))
    dist = {(i, j): km(coords[i], coords[j]) for i in stops for j in stops}
    out = []
    for g in cluster(stops, dist, limit_km):
        batch = [o for o in work if ship_to[o["order"]] in g]
        qty = picks(batch)
        out.append({
            "stops": list(g),
            "diameterKm": round(max(dist[a, b] for a in g for b in g), 3),
            "orders": [o["order"] for o in batch],
            "units": sum(qty.values()),
            "picks": [{"part": p, "lot": l, "quantity": q} for (p, l), q in sorted(qty.items())],
        })
    out.sort(key=lambda g: (-g["units"], g["stops"]))
    return {"asOf": report["asOf"], "limitKm": limit_km, "groups": out}
