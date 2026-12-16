/// Ideas portal DP-I-134: group today's packable late orders by nearby ship-to stops, so Sam prints one pick list per truck run.
/// GET /holidayrush/api/sales/groups?asOf=2026-12-11&limitKm=50.
/// The picks come from LateOrders.DecideJSON's warehouse-wide allocation, so grouping never moves stock between orders.
/// stop_groups.py is the CSV reference; setup/check_stop_groups.py compares the two group by group.
Class HolidayRush.StopGroups
{

ClassMethod GroupJSON(asOf As %String, loc As %String = "LOC-WARE-001", limitKm As %Numeric = 50) As %String [ Language = python ]
{
import json, iris
from collections import Counter
from itertools import combinations
from math import asin, cos, isfinite, radians, sin, sqrt

limit = float(limitKm)
if not (isfinite(limit) and 0 <= limit <= 1000):
    raise ValueError("limitKm must be a number from 0 to 1000")
report = json.loads(iris.cls("HolidayRush.LateOrders").DecideJSON(asOf, loc))
work = [o for o in report["orders"] if any(line["action"] == "pack" for line in o["lines"])]
ship_to = {str(r[0]): str(r[1]) for r in iris.sql.exec("SELECT uid, shipToLocationId FROM SC_Data.SalesOrder")}
coords = {}
for uid, text in iris.sql.exec("SELECT uid, coordinates FROM SC_Data.Location WHERE coordinates IS NOT NULL"):
    lat, lon = (float(s) for s in str(text).split(","))
    if isfinite(lat) and isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180:
        coords[str(uid)] = (radians(lat), radians(lon))
stops = {ship_to[o["order"]] for o in work}
missing = sorted(s for s in stops if s not in coords)
if missing:
    raise ValueError("no coordinates for " + ", ".join(missing))

def km(a, b):
    (y, x), (v, u) = a, b
    h = sin((y - v) / 2) ** 2 + cos(y) * cos(v) * sin((x - u) / 2) ** 2
    return 12742 * asin(sqrt(min(1, h)))

dist = {(i, j): km(coords[i], coords[j]) for i in stops for j in stops}
# Complete linkage, same as the reference: the limit holds for every pair in a group, not just neighbours.
groups = [(s,) for s in sorted(stops)]
while len(groups) > 1:
    gap, left, right = min((max(dist[i, j] for i in a for j in b), a, b) for a, b in combinations(groups, 2))
    if gap > limit:
        break
    groups.remove(left)
    groups.remove(right)
    groups.append(tuple(sorted(left + right)))
    groups.sort()

out = []
for g in groups:
    batch = [o for o in work if ship_to[o["order"]] in g]
    qty = Counter()
    for o in batch:
        for line in o["lines"]:
            if line["action"] == "pack":
                for p in line.get("picks", []):
                    qty[p["part"], p["lot"]] += p["quantity"]
    out.append({
        "stops": list(g),
        "diameterKm": round(max(dist[a, b] for a in g for b in g), 3),
        "orders": [o["order"] for o in batch],
        "units": sum(qty.values()),
        "picks": [{"part": p, "lot": l, "quantity": q} for (p, l), q in sorted(qty.items())],
    })
out.sort(key=lambda g: (-g["units"], g["stops"]))
return json.dumps({"asOf": report["asOf"], "limitKm": limit, "groups": out})
}

}
