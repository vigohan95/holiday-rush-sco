import csv
import os
import unittest
from collections import Counter
from pathlib import Path

from stop_groups import group_orders, km, parse_coords

HERE = Path(__file__).resolve().parent
# setup.sh clones the contest data into .contest-data; our dev tree keeps it under work/; HR_DATASET points anywhere else
DATA = Path(os.environ.get("HR_DATASET") or next(
    (d for d in [HERE / ".contest-data/dataset"] + [q / "work/intersystems/sc-developer-contest-setup/dataset" for q in HERE.parents]
     if d.is_dir()), HERE / ".contest-data/dataset"))


def order(oid, action, picks=()):
    return {"order": oid, "lines": [{"action": action, "picks": [dict(part=p, lot=l, quantity=q) for p, l, q in picks]}]}


class Synthetic(unittest.TestCase):
    coords = {"A": parse_coords("40.0,-76.0"), "B": parse_coords("40.18,-76.0"),
              "C": parse_coords("40.4,-76.0"), "D": parse_coords("41.0,-76.0")}

    def test_complete_linkage_keeps_every_pair_inside_limit(self):
        # A-B is 20 km, B-C 24 km, A-C 44 km: single linkage would chain all three at 30 km.
        report = {"asOf": "2026-12-11", "orders": [order("1", "pack"), order("2", "pack"), order("3", "pack")]}
        out = group_orders(report, {"1": "A", "2": "B", "3": "C"}, self.coords, limit_km=30)
        self.assertEqual(sorted(g["stops"] for g in out["groups"]), [["A", "B"], ["C"]])
        self.assertTrue(all(g["diameterKm"] <= 30 for g in out["groups"]))

    def test_orders_without_a_pack_line_are_left_out(self):
        report = {"asOf": "2026-12-11", "orders": [order("1", "pack", [("P1", "L1", 4)]), order("2", "wait")]}
        out = group_orders(report, {"1": "A", "2": "D"}, self.coords)
        self.assertEqual([g["orders"] for g in out["groups"]], [["1"]])
        self.assertEqual(out["groups"][0]["picks"], [{"part": "P1", "lot": "L1", "quantity": 4}])

    def test_limit_must_be_finite(self):
        report = {"asOf": "2026-12-11", "orders": [order("1", "pack")]}
        with self.assertRaises(ValueError):
            group_orders(report, {"1": "A"}, self.coords, limit_km=float("inf"))

    def test_limit_is_inclusive_and_capped(self):
        report = {"asOf": "2026-12-11", "orders": [order("1", "pack"), order("2", "pack")]}
        gap = km(self.coords["A"], self.coords["B"])
        joined = group_orders(report, {"1": "A", "2": "B"}, self.coords, limit_km=gap)
        self.assertEqual([g["stops"] for g in joined["groups"]], [["A", "B"]])
        apart = group_orders(report, {"1": "A", "2": "B"}, self.coords, limit_km=gap - 1e-9)
        self.assertEqual(len(apart["groups"]), 2)
        self.assertEqual(group_orders(report, {"1": "A", "2": "B"}, self.coords)["limitKm"], 50.0)
        group_orders(report, {"1": "A", "2": "B"}, self.coords, limit_km=1000)
        with self.assertRaises(ValueError):
            group_orders(report, {"1": "A", "2": "B"}, self.coords, limit_km=1001)

    def test_same_spot_is_zero_km(self):
        coords = dict(self.coords, E=parse_coords("40.0, -76.0"))
        report = {"asOf": "2026-12-11", "orders": [order("1", "pack"), order("2", "pack")]}
        out = group_orders(report, {"1": "A", "2": "E"}, coords, limit_km=0)
        self.assertEqual([(g["stops"], g["diameterKm"]) for g in out["groups"]], [(["A", "E"], 0)])

    def test_bad_coordinates_rejected(self):
        for text in ("nan,-76.0", "40.0,inf", "91,0", "0,181"):
            with self.assertRaises(ValueError):
                parse_coords(text)

    def test_missing_coordinates_fail_loudly(self):
        report = {"asOf": "2026-12-11", "orders": [order("1", "pack")]}
        with self.assertRaises(ValueError):
            group_orders(report, {"1": "Z"}, self.coords)


@unittest.skipUnless((DATA / "locations.csv").exists(), "contest dataset not present")
class ContestData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from late_orders import from_csv

        def rows(name):
            with (DATA / (name + ".csv")).open(encoding="utf-8-sig", newline="") as f:
                return list(csv.DictReader(f))
        cls.coords = {r["ID"]: parse_coords(r["Coordinates"]) for r in rows("locations") if r.get("Coordinates")}
        cls.ship_to = {r["ID"]: r["ShipTo"] for r in rows("salesOrders")}
        cls.reports = {d: from_csv(DATA, d) for d in ("2026-12-11", "2026-12-20")}

    def check(self, day, limit, groups, orders, units):
        report = self.reports[day]
        out = group_orders(report, self.ship_to, self.coords, limit)
        seen = Counter(o for g in out["groups"] for o in g["orders"])
        self.assertEqual((len(out["groups"]), len(seen), sum(g["units"] for g in out["groups"])), (groups, orders, units))
        self.assertEqual(max(seen.values()), 1)
        packable = {o["order"]: o for o in report["orders"] if any(line["action"] == "pack" for line in o["lines"])}
        self.assertEqual(set(seen), set(packable))
        whole = Counter()
        for g in out["groups"]:
            self.assertLessEqual(g["diameterKm"], limit)
            # Recount each group from its own stops, so a group holding another group's orders fails here.
            mine = sorted(oid for oid, o in packable.items() if self.ship_to[oid] in g["stops"])
            self.assertEqual(sorted(g["orders"]), mine)
            qty = Counter()
            for oid in mine:
                for line in packable[oid]["lines"]:
                    if line["action"] == "pack":
                        for p in line.get("picks", []):
                            qty[p["part"], p["lot"]] += p["quantity"]
            self.assertEqual({(p["part"], p["lot"]): p["quantity"] for p in g["picks"]}, dict(qty))
            self.assertEqual(g["units"], sum(qty.values()))
            whole.update(qty)
        total = Counter()
        for o in report["orders"]:
            for line in o["lines"]:
                for p in line.get("picks", []):
                    total[p["part"], p["lot"]] += p["quantity"]
        self.assertEqual(whole, total)
        return out

    def test_dec_11_at_50_km_joins_allentown_and_reading(self):
        out = self.check("2026-12-11", 50, 7, 82, 691)
        self.assertEqual(out["groups"][0]["units"], 145)

    def test_dec_11_at_45_km_splits_them(self):
        self.check("2026-12-11", 45, 8, 82, 691)

    def test_dec_20(self):
        self.check("2026-12-20", 50, 7, 169, 1570)


if __name__ == "__main__":
    unittest.main()
