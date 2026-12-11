/// What to do with each late sales order: ship, reroute, split, wait, or nothing because it is already on a truck.
/// GET /holidayrush/api/sales/late. Late is the Overview rule (Open or PartialShip, committed ship date before asOf).
/// Units already on a sales shipment are taken off first; what is left is exploded through SC_Data.BOM and
/// filled from shippable lots, earliest expiry first, oldest order first, so two orders never count the same stock.
/// A line that cannot be filled names the part, the stock that is on the shelf but not shippable, and the next inbound load.
/// The carrier call compares delivered loads on the order's lane: reroute only when the carrier that took the
/// first part is behind another by a two-proportion z of zMin or more.
/// late_orders.py is the CSV reference; setup/check_late_orders.py compares the two order by order.
Class HolidayRush.LateOrders
{

ClassMethod DecideJSON(asOf As %String, loc As %String = "LOC-WARE-001", minDays As %Integer = 21, zMin As %Numeric = 2.5) As %String [ Language = python ]
{
import datetime, json, math, iris
from collections import defaultdict

q = lambda sql, *a: [tuple(r) for r in iris.sql.exec(sql, *a)]
orders = q("SELECT uid, customerId, orderStatus, shipToLocationId, TO_CHAR(committedShipDate, 'YYYY-MM-DD'),"
           " TO_CHAR(committedDeliveryDate, 'YYYY-MM-DD'), orderValue FROM SC_Data.SalesOrder"
           " WHERE UPPER(orderStatus) IN ('OPEN', 'PARTIALSHIP')")
lines = q("SELECT salesOrderId, lineNumber, productId, quantity FROM SC_Data.SalesOrderLine")
shipments = q("SELECT uid, carrierId, destinationLocationId, TO_CHAR(actualShipDate, 'YYYY-MM-DD'),"
              " TO_CHAR(estimatedTimeOfArrival, 'YYYY-MM-DD'), TO_CHAR(actualTimeOfArrival, 'YYYY-MM-DD')"
              " FROM SC_Data.SalesShipment WHERE originLocationId = ?", loc)
ship_lines = q("SELECT salesShipmentId, salesOrderId, salesOrderLineNumber, quantityShipped FROM SC_Data.SalesShipmentLine")
bom = q("SELECT productId, itemId, quantity FROM SC_Data.BOM")
lots = q("SELECT uid, productId, quantity, TO_CHAR(expirationDate, 'YYYY-MM-DD HH24:MI:SS')"
         " FROM SC_Data.ProductInventory WHERE siteLocationId = ?", loc)
inbound = q("SELECT s.uid, s.supplierId, l.productId, l.quantityShipped, TO_CHAR(s.actualShipDate, 'YYYY-MM-DD'),"
            " TO_CHAR(s.estimatedTimeOfArrival, 'YYYY-MM-DD'), TO_CHAR(s.actualTimeOfArrival, 'YYYY-MM-DD')"
            " FROM SC_Data.SupplyShipmentLine l JOIN SC_Data.SupplyShipment s ON s.uid = l.supplyShipmentId"
            " WHERE s.destinationLocationId = ?", loc)
min_days, z_min = int(minDays), float(zMin)

day = lambda v: datetime.date.fromisoformat(str(v)[:10])
num = lambda x: int(float(x)) if float(x) == int(float(x)) else round(float(x), 4)
today = day(asOf)

late = sorted((o for o in orders if str(o[2]).upper() in ("OPEN", "PARTIALSHIP") and o[4] and day(o[4]) < today),
              key=lambda o: (str(o[4])[:10], o[0]))

# what already left the building, the order's own trucks, and how long each lane took per carrier
left_on = {}
lanes = defaultdict(list)
for uid, carrier, dest, shipped, eta, arrived in shipments:
    if not shipped or day(shipped) > today:
        continue
    here = bool(arrived) and day(arrived) <= today
    left_on[uid] = (str(shipped)[:10], uid, carrier, str(eta)[:10] if eta else None, here)
    if here:
        lanes[(dest, carrier)].append((day(arrived) - day(shipped)).days)
gone, trucks = defaultdict(float), defaultdict(set)
for shipment, order, line, qty in ship_lines:
    if shipment in left_on and float(qty or 0) > 0:
        gone[(order, str(line))] += float(qty)
        trucks[order].add(left_on[shipment])

parts = defaultdict(list)
for product, item, qty in bom:
    parts[product].append((item, float(qty or 0)))
order_lines = defaultdict(list)
for order, line, product, qty in lines:
    order_lines[order].append((str(line), product, float(qty or 0)))

# only lots past the shelf-life window can be packed; earliest expiry goes first (the Task 2 rule)
shelf, too_short = defaultdict(list), defaultdict(float)
for uid, item, qty, expires in lots:
    if float(qty or 0) <= 0:
        continue
    if (day(expires) - today).days > min_days:
        shelf[item].append([str(expires), uid, float(qty)])
    else:
        too_short[item] += float(qty)
for item in shelf:
    shelf[item].sort()

coming = defaultdict(list)
for shipment, supplier, item, qty, shipped, eta, arrived in inbound:
    if shipped and day(shipped) <= today and not (arrived and day(arrived) <= today):
        coming[item].append((str(eta)[:10] if eta else "9999-12-31", shipment, supplier, float(qty or 0)))

def carrier_call(dest, deliver_by, current):
    slack = (day(deliver_by) - today).days
    seen = [{"carrier": c, "loads": len(t), "inTime": sum(d <= slack for d in t)}
            for (d, c), t in sorted(lanes.items()) if d == dest]
    out = {"deliverBy": str(deliver_by)[:10], "slackDays": slack, "current": current, "history": seen}
    if slack < 0:
        out["window"] = "missed"
    elif not seen:
        out["window"] = "unknown"
    elif all(s["inTime"] == s["loads"] for s in seen):
        out["window"] = "open"
    else:
        out["window"] = "tight"
        best = max(seen, key=lambda s: (s["inTime"] / s["loads"], s["loads"]))
        out["pick"] = best["carrier"]
        now = next((s for s in seen if s["carrier"] == current), None)
        if now and now is not best:
            a, n, b, m = best["inTime"], best["loads"], now["inTime"], now["loads"]
            p = (a + b) / (n + m)
            se = math.sqrt(p * (1 - p) * (1 / n + 1 / m))
            out["z"] = round((a / n - b / m) / se, 2) if se else 0
            # every tight order is one more test; at 1.96 about one in twenty equal carriers would read as a gap,
            # 2.5 keeps a switch for gaps that hold up across a day's worth of orders
            out["switch"] = out["z"] >= z_min
    return out

result, counts = [], {"ship": 0, "reroute": 0, "split": 0, "wait": 0, "inTransit": 0}
for uid, customer, status, ship_to, ship_by, deliver_by, value in late:
    rows, pack, hold, why = [], 0, 0, []
    for line, product, qty in sorted(order_lines[uid], key=lambda l: (float(l[0]), l[1])):
        todo = max(qty - gone[(uid, line)], 0)
        row = {"line": line, "item": product, "ordered": num(qty), "shipped": num(qty - todo), "toPack": num(todo)}
        rows.append(row)
        if not todo:
            row["action"] = "gone"
            continue
        need = sorted((item, per * todo) for item, per in parts[product])
        short = []
        for item, n in need:
            have = sum(l[2] for l in shelf[item])
            if have < n:
                nxt = min(coming[item]) if coming[item] else None
                short.append({"part": item, "need": num(n), "have": num(have), "notShippable": num(too_short[item]),
                              "inbound": nxt and {"shipment": nxt[1], "supplier": nxt[2], "eta": nxt[0], "quantity": num(nxt[3]),
                                                  "overdueDays": max((today - day(nxt[0])).days, 0)}})
        if short or not need:
            row["action"], row["short"] = "hold", short
            hold += 1
            for s in short:
                i = s["inbound"]
                why.append(f"{product} is {num(s['need'] - s['have'])} short of {s['part']}"
                           + (f" ({s['notShippable']} more on the shelf, expired or inside the {min_days}-day window)" if s["notShippable"] else "")
                           + (f"; next load {i['shipment'][:8]} from {i['supplier']}, ETA {i['eta']}"
                              + (f", {i['overdueDays']}d overdue" if i["overdueDays"] else "") if i else "; nothing on the road"))
            if not need:
                why.append(f"{product} has no bill of materials")
            continue
        row["action"], row["picks"] = "pack", []
        pack += 1
        for item, n in need:
            for lot in shelf[item]:
                take = min(lot[2], n)
                if take > 0:
                    lot[2] -= take
                    n -= take
                    row["picks"].append({"part": item, "lot": lot[1], "quantity": num(take), "expires": lot[0][:10]})
                if n <= 0:
                    break

    rec = {"order": uid, "customer": customer, "status": status, "shipBy": str(ship_by)[:10],
           "daysLate": (today - day(ship_by)).days, "value": num(value or 0), "lines": rows}
    mine = sorted(trucks[uid])
    if mine:
        rec["shipments"] = [{"shipment": t[1], "carrier": t[2], "shipped": t[0], "eta": t[3], "arrived": t[4],
                             "overdueDays": 0 if t[4] or not t[3] else max((today - day(t[3])).days, 0)} for t in mine]
    if pack and deliver_by:
        rec["carrier"] = call = carrier_call(ship_to, deliver_by, mine[-1][2] if mine else None)
    else:
        call = {}
    if not pack and not hold and mine:
        verdict = "inTransit"
        late_trucks = [s for s in rec["shipments"] if s["overdueDays"]]
        reason = "Nothing left to pack: every line is on " + ", ".join(f"{s['shipment'][:8]} ({s['carrier']}, ETA {s['eta']})" for s in rec["shipments"]) \
            + (f". Chase {late_trucks[0]['carrier']}: {late_trucks[0]['overdueDays']}d past ETA." if late_trucks else ".")
    elif not pack:
        verdict = "wait"
        reason = "; ".join(why) if why else "The order has no lines."
    else:
        verdict = "split" if hold else "reroute" if call.get("switch") else "ship"
        reason = f"Pack {pack} of {pack + hold} open lines today" if hold else f"Pack all {pack} open lines today" if pack > 1 else "Pack the open line today"
        if hold:
            reason += ", hold the rest: " + "; ".join(why)
        w = call.get("window")
        left = "The delivery promise is today" if call.get("slackDays") == 0 else f"{call.get('slackDays')}d to the delivery promise"
        if w == "missed":
            reason += f". Delivery promise {call['deliverBy']} has passed, tell the store."
        elif w == "open":
            reason += f". {left}, every carrier has made this lane in that."
        elif w == "tight":
            best = next(s for s in call["history"] if s["carrier"] == call["pick"])
            reason += f". {left}: {call['pick']} made this lane in time on {best['inTime']} of {best['loads']} loads"
            now = next((s for s in call["history"] if s["carrier"] == call["current"]), None)
            if call.get("switch"):
                reason += f", {call['current']} (who took the first part) on {now['inTime']} of {now['loads']}. Switch."
            elif now and now is not best:
                reason += f"; {call['current']} took the first part and its {now['inTime']} of {now['loads']} is too close to call, keep it."
            else:
                reason += "."
        else:
            reason += "."
    rec["verdict"], rec["reason"] = verdict, reason
    counts[verdict] += 1
    result.append(rec)
return json.dumps({"asOf": str(asOf), "minDaysLeft": min_days, "lateOrders": len(result), "counts": counts, "orders": result})
}

ClassMethod Decide(asOf As %String) As %DynamicObject
{
    quit {}.%FromJSON(..DecideJSON(asOf, ##class(HolidayRush.Overview).#WAREHOUSE))
}

}
