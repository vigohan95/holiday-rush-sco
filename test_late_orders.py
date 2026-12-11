import json
import re
import sys
import textwrap
import types
import unittest
from pathlib import Path

from late_orders import decide

AS_OF = "2026-12-11"
CLS = Path(__file__).parent / "src" / "HolidayRush" / "LateOrders.cls"


def cls_z_min():
    return float(re.search(r"zMin As %Numeric = ([0-9.]+)", CLS.read_text(encoding="utf-8")).group(1))


def in_iris(world, z_min=None):
    """Run the Embedded Python body of HolidayRush.LateOrders.DecideJSON on the same rows, with iris.sql stubbed."""
    body = re.search(r"ClassMethod DecideJSON\(.*?\[ Language = python \]\n\{\n(.*?)\n\}\n", CLS.read_text(encoding="utf-8"), re.S).group(1)
    tables = {"SalesOrder": "orders", "SalesOrderLine": "lines", "SalesShipment": "shipments", "SalesShipmentLine": "ship_lines",
              "BOM": "bom", "ProductInventory": "lots", "SupplyShipmentLine": "inbound"}
    fake = types.ModuleType("iris")
    fake.sql = types.SimpleNamespace(exec=lambda sql, *a: world[tables[re.search(r"FROM SC_Data\.(\w+)", sql).group(1)]])
    scope = {}
    exec("def run(asOf, loc, minDays, zMin):\n" + textwrap.indent(body, "    "), scope)
    old = sys.modules.get("iris")
    sys.modules["iris"] = fake
    try:
        return json.loads(scope["run"](world["as_of"], "LOC-WARE-001", 21, cls_z_min() if z_min is None else z_min))
    finally:
        sys.modules.pop("iris")
        if old:
            sys.modules["iris"] = old


class Base(unittest.TestCase):
    def world(self, **over):
        w = {"as_of": AS_OF,
             "orders": [("SO1", "CUST1", "Open", "LOC-C1", "2026-12-08", "2026-12-20", "40")],
             "lines": [("SO1", "10", "BASKET", "1")],
             "shipments": [], "ship_lines": [],
             "bom": [("BASKET", "NUTS", "2"), ("BASKET", "BOX", "1")],
             "lots": [("L-NUTS", "NUTS", "10", "2027-03-01 00:00:00"), ("L-BOX", "BOX", "10", "2027-03-01 00:00:00")],
             "inbound": []}
        w.update(over)
        return w

    def run_both(self, w):
        ref = decide(w["as_of"], w["orders"], w["lines"], w["shipments"], w["ship_lines"], w["bom"], w["lots"], w["inbound"])
        # the class in src/ is what ships; it has to say the same thing as the reference on every case here
        self.assertEqual(json.loads(json.dumps(ref)), in_iris(w))
        return ref

    def one(self, w, order="SO1"):
        return next(o for o in self.run_both(w)["orders"] if o["order"] == order)


class WhichOrders(Base):
    def test_only_open_orders_past_their_ship_date(self):
        w = self.world(orders=[("LATE", "C", "PartialShip", "LOC-C1", "2026-12-10", "2026-12-20", "1"),
                               ("TODAY", "C", "Open", "LOC-C1", "2026-12-11", "2026-12-20", "1"),
                               ("DONE", "C", "Closed", "LOC-C1", "2026-12-01", "2026-12-20", "1")], lines=[])
        self.assertEqual([o["order"] for o in self.run_both(w)["orders"]], ["LATE"])

    def test_oldest_commitment_first_then_uid(self):
        w = self.world(orders=[("B", "C", "Open", "LOC-C1", "2026-12-09", "2026-12-20", "1"),
                               ("A", "C", "Open", "LOC-C1", "2026-12-09", "2026-12-20", "1"),
                               ("Z", "C", "Open", "LOC-C1", "2026-12-02", "2026-12-20", "1")], lines=[])
        self.assertEqual([o["order"] for o in self.run_both(w)["orders"]], ["Z", "A", "B"])


class Packing(Base):
    def test_ship_when_stock_covers_the_bom(self):
        o = self.one(self.world())
        self.assertEqual(o["verdict"], "ship")
        self.assertEqual([(p["part"], p["lot"], p["quantity"]) for p in o["lines"][0]["picks"]], [("BOX", "L-BOX", 1), ("NUTS", "L-NUTS", 2)])

    def test_earliest_expiry_lot_is_drawn_first_and_spills_into_the_next(self):
        w = self.world(lots=[("LATER", "NUTS", "5", "2027-06-01 00:00:00"), ("SOON", "NUTS", "1", "2027-02-01 00:00:00"),
                             ("L-BOX", "BOX", "1", "2027-03-01 00:00:00")])
        picks = [(p["lot"], p["quantity"]) for p in self.one(w)["lines"][0]["picks"] if p["part"] == "NUTS"]
        self.assertEqual(picks, [("SOON", 1), ("LATER", 1)])

    def test_day_21_lot_does_not_count_day_22_does(self):
        day21 = self.world(lots=[("N", "NUTS", "9", "2027-01-01 23:59:00"), ("L-BOX", "BOX", "1", "2027-03-01 00:00:00")])
        o = self.one(day21)
        self.assertEqual(o["verdict"], "wait")
        self.assertEqual(o["lines"][0]["short"][0], {"part": "NUTS", "need": 2, "have": 0, "notShippable": 9, "inbound": None})
        day22 = self.world(lots=[("N", "NUTS", "9", "2027-01-02 00:01:00"), ("L-BOX", "BOX", "1", "2027-03-01 00:00:00")])
        self.assertEqual(self.one(day22)["verdict"], "ship")

    def test_units_already_on_a_truck_are_not_packed_again(self):
        w = self.world(lines=[("SO1", "10", "BASKET", "1"), ("SO1", "20", "BASKET", "1")],
                       shipments=[("SH1", "CAR1", "LOC-C1", "2026-12-09", "2026-12-12", None)],
                       ship_lines=[("SH1", "SO1", "10", "1"), ("SH1", "SO1", "20", "0")],
                       lots=[("L-NUTS", "NUTS", "2", "2027-03-01 00:00:00"), ("L-BOX", "BOX", "1", "2027-03-01 00:00:00")])
        o = self.one(w)
        self.assertEqual([(l["line"], l["action"], l["toPack"]) for l in o["lines"]], [("10", "gone", 0), ("20", "pack", 1)])
        self.assertEqual(o["verdict"], "ship")

    def test_a_shipment_dated_after_as_of_has_not_left_yet(self):
        w = self.world(shipments=[("SH1", "CAR1", "LOC-C1", "2026-12-12", "2026-12-14", None)], ship_lines=[("SH1", "SO1", "10", "1")])
        o = self.one(w)
        self.assertEqual((o["verdict"], o["lines"][0]["toPack"]), ("ship", 1))
        self.assertNotIn("shipments", o)

    def test_two_orders_do_not_count_the_same_stock(self):
        w = self.world(orders=[("OLD", "C", "Open", "LOC-C1", "2026-12-05", "2026-12-20", "1"), ("NEW", "C", "Open", "LOC-C1", "2026-12-09", "2026-12-20", "1")],
                       lines=[("OLD", "10", "BASKET", "1"), ("NEW", "10", "BASKET", "1")],
                       lots=[("L-NUTS", "NUTS", "3", "2027-03-01 00:00:00"), ("L-BOX", "BOX", "5", "2027-03-01 00:00:00")])
        out = self.run_both(w)
        self.assertEqual({o["order"]: o["verdict"] for o in out["orders"]}, {"OLD": "ship", "NEW": "wait"})
        self.assertEqual(out["orders"][1]["lines"][0]["short"][0]["have"], 1)
        self.assertEqual(out["counts"], {"ship": 1, "reroute": 0, "split": 0, "wait": 1, "inTransit": 0})

    def test_a_blocked_order_leaves_its_stock_for_the_next_one(self):
        w = self.world(orders=[("OLD", "C", "Open", "LOC-C1", "2026-12-05", "2026-12-20", "1"), ("NEW", "C", "Open", "LOC-C1", "2026-12-09", "2026-12-20", "1")],
                       lines=[("OLD", "10", "BASKET", "2"), ("NEW", "10", "BASKET", "1")],
                       lots=[("L-NUTS", "NUTS", "3", "2027-03-01 00:00:00"), ("L-BOX", "BOX", "5", "2027-03-01 00:00:00")])
        self.assertEqual({o["order"]: o["verdict"] for o in self.run_both(w)["orders"]}, {"OLD": "wait", "NEW": "ship"})


class SplitAndWait(Base):
    def world(self, **over):
        w = super().world(lines=[("SO1", "10", "BASKET", "1"), ("SO1", "20", "TIN", "1")],
                          bom=[("BASKET", "NUTS", "2"), ("BASKET", "BOX", "1"), ("TIN", "CANES", "4")])
        w.update(over)
        return w

    def test_split_packs_what_it_can_and_names_the_inbound_load(self):
        w = self.world(inbound=[("IN-LATER", "SUP2", "CANES", "50", "2026-12-09", "2026-12-15", None),
                                ("IN-FIRST", "SUP1", "CANES", "20", "2026-12-01", "2026-12-08", None),
                                ("IN-HERE", "SUP1", "CANES", "20", "2026-12-01", "2026-12-03", "2026-12-04"),
                                ("IN-NOT-YET", "SUP1", "CANES", "20", "2026-12-12", "2026-12-01", None)])
        o = self.one(w)
        self.assertEqual(o["verdict"], "split")
        self.assertEqual([l["action"] for l in o["lines"]], ["pack", "hold"])
        self.assertEqual(o["lines"][1]["short"][0]["inbound"],
                         {"shipment": "IN-FIRST", "supplier": "SUP1", "eta": "2026-12-08", "quantity": 20, "overdueDays": 3})
        self.assertIn("Pack 1 of 2 open lines today", o["reason"])
        self.assertIn("3d overdue", o["reason"])

    def test_wait_when_no_line_can_be_filled(self):
        o = self.one(self.world(lots=[]))
        self.assertEqual(o["verdict"], "wait")
        self.assertIn("nothing on the road", o["reason"])
        self.assertNotIn("carrier", o)

    def test_no_bill_of_materials_is_a_hold_not_a_pack(self):
        o = self.one(self.world(bom=[("BASKET", "NUTS", "2"), ("BASKET", "BOX", "1")]))
        self.assertEqual((o["verdict"], o["lines"][1]["action"]), ("split", "hold"))
        self.assertIn("TIN has no bill of materials", o["reason"])

    def test_everything_on_a_truck_is_in_transit_and_an_overdue_truck_gets_chased(self):
        w = self.world(shipments=[("SH1", "CAR2", "LOC-C1", "2026-12-04", "2026-12-06", None)],
                       ship_lines=[("SH1", "SO1", "10", "1"), ("SH1", "SO1", "20", "1")])
        o = self.one(w)
        self.assertEqual(o["verdict"], "inTransit")
        self.assertEqual(o["shipments"][0]["overdueDays"], 5)
        self.assertIn("Chase CAR2: 5d past ETA", o["reason"])


class Carrier(Base):
    def lane(self, carrier, days):
        return [(f"{carrier}-{i}", carrier, "LOC-C1", "2026-11-01", None, f"2026-11-{1 + d:02d}") for i, d in enumerate(days)]

    def partial(self, deliver_by, history):
        return self.world(orders=[("SO1", "CUST1", "PartialShip", "LOC-C1", "2026-12-08", deliver_by, "40")],
                          lines=[("SO1", "10", "BASKET", "1"), ("SO1", "20", "BASKET", "1")],
                          shipments=history + [("SH1", "SLOW", "LOC-C1", "2026-12-09", "2026-12-12", None)],
                          ship_lines=[("SH1", "SO1", "10", "1")])

    def test_reroute_when_the_first_carrier_is_clearly_behind_on_the_lane(self):
        o = self.one(self.partial("2026-12-12", self.lane("FAST", [1] * 36 + [3] * 4) + self.lane("SLOW", [1] * 10 + [3] * 30)))
        self.assertEqual(o["verdict"], "reroute")
        c = o["carrier"]
        self.assertEqual((c["window"], c["slackDays"], c["current"], c["pick"], c["switch"]), ("tight", 1, "SLOW", "FAST", True))
        self.assertEqual(c["history"], [{"carrier": "FAST", "loads": 40, "inTime": 36}, {"carrier": "SLOW", "loads": 40, "inTime": 10}])
        self.assertIn("Switch.", o["reason"])

    def test_a_small_gap_is_not_a_reason_to_switch(self):
        o = self.one(self.partial("2026-12-12", self.lane("FAST", [1] * 21 + [3] * 19) + self.lane("SLOW", [1] * 19 + [3] * 21)))
        self.assertEqual((o["verdict"], o["carrier"]["pick"], o["carrier"]["switch"]), ("ship", "FAST", False))
        self.assertIn("too close to call", o["reason"])

    def test_default_threshold_is_the_same_in_the_class_and_the_reference(self):
        self.assertEqual(cls_z_min(), decide.__defaults__[1])
        self.assertGreaterEqual(cls_z_min(), 2.5)

    def test_the_12_11_gap_of_z_2_is_history_not_a_switch(self):
        # LOC-CUST-1 same-day on 12-11: CAR003 31 of 114, CAR001 23 of 137
        w = self.partial("2026-12-12", self.lane("FAST", [1] * 31 + [3] * 83) + self.lane("SLOW", [1] * 23 + [3] * 114))
        o = self.one(w)
        self.assertEqual((o["verdict"], o["carrier"]["pick"], o["carrier"]["switch"]), ("ship", "FAST", False))
        self.assertTrue(1.96 <= o["carrier"]["z"] < 2.5)
        loose = decide(w["as_of"], w["orders"], w["lines"], w["shipments"], w["ship_lines"], w["bom"], w["lots"], w["inbound"], z_min=1.96)
        self.assertEqual(loose["orders"][0]["verdict"], "reroute")
        self.assertEqual(in_iris(w, 1.96)["orders"][0]["verdict"], "reroute")

    def test_enough_slack_means_any_carrier(self):
        o = self.one(self.partial("2026-12-14", self.lane("FAST", [1, 3]) + self.lane("SLOW", [3, 3])))
        self.assertEqual((o["verdict"], o["carrier"]["window"]), ("ship", "open"))
        self.assertNotIn("pick", o["carrier"])

    def test_a_missed_delivery_promise_still_ships(self):
        o = self.one(self.partial("2026-12-10", self.lane("FAST", [1])))
        self.assertEqual((o["verdict"], o["carrier"]["window"], o["carrier"]["slackDays"]), ("ship", "missed", -1))
        self.assertIn("tell the store", o["reason"])

    def test_loads_still_on_the_road_or_delivered_after_as_of_are_not_history(self):
        later = [("X1", "FAST", "LOC-C1", "2026-12-10", None, "2026-12-13"), ("X2", "FAST", "LOC-C1", "2026-12-10", None, None)]
        self.assertEqual(self.one(self.partial("2026-12-12", later))["carrier"]["window"], "unknown")

    def test_other_lanes_do_not_count(self):
        other = [("X1", "FAST", "LOC-C2", "2026-11-01", None, "2026-11-02")]
        self.assertEqual(self.one(self.partial("2026-12-12", other))["carrier"]["history"], [])


if __name__ == "__main__":
    unittest.main()
