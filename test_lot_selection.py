from datetime import date, datetime, timedelta
from decimal import Decimal
from unittest import TestCase

from lot_selection import Lot, lots_from_inventory_rows, next_shippable_lot


class LotSelectionTests(TestCase):
    def setUp(self):
        self.as_of = date(2026, 12, 7)

    def lot(self, lot_id, days, units=1, sku="CANDY"):
        return Lot(sku, lot_id, self.as_of + timedelta(days=days), units)

    def test_skips_expired_and_three_week_boundary(self):
        lots = [self.lot("expired", -1), self.lot("today", 0),
                self.lot("day-21", 21), self.lot("day-22", 22)]
        self.assertEqual(next_shippable_lot(lots, "CANDY", self.as_of).lot_id, "day-22")

    def test_chooses_earliest_eligible_lot(self):
        lots = [self.lot("later", 29), self.lot("earlier", 24)]
        self.assertEqual(next_shippable_lot(lots, "CANDY", self.as_of).lot_id, "earlier")

    def test_skips_depleted_lots_and_other_products(self):
        lots = [self.lot("zero", 22, 0), self.lot("negative", 22, -1),
                self.lot("other", 22, sku="FIGS"), self.lot("eligible", 23)]
        self.assertEqual(next_shippable_lot(lots, "CANDY", self.as_of).lot_id, "eligible")

    def test_breaks_ties_deterministically(self):
        lots = [self.lot("B", 23), self.lot("A", 23)]
        self.assertEqual(next_shippable_lot(lots, "CANDY", self.as_of).lot_id, "A")

    def test_reports_no_eligible_lot(self):
        self.assertIsNone(next_shippable_lot([self.lot("day-21", 21)], "CANDY", self.as_of))

    def test_latest_representable_date_returns_no_eligible_lot(self):
        lot = Lot("CANDY", "last-day", date.max, 1)
        self.assertIsNone(next_shippable_lot([lot], "CANDY", date.max))

    def test_official_csv_timestamps_preserve_calendar_cutoff_and_same_day_order(self):
        warehouse = "LOC-WARE-001"

        def row(lot_id, expiry, location=warehouse):
            return {"LocationId": location, "ProductId": "CANDY", "id": lot_id,
                    "ExpirationDate": expiry, "Quantity": "480.0"}

        lots = list(lots_from_inventory_rows([
            row("excluded-day-21", "2026-12-28 23:59:59"),
            row("A-later", "2026-12-29 21:00:00"),
            row("Z-earlier", "2026-12-29 05:00:00"),
            row("other-location", "2026-12-29 00:00:00", "LOC-OTHER"),
        ], warehouse))
        self.assertEqual(len(lots), 3)
        self.assertEqual(next_shippable_lot(lots, "CANDY", self.as_of),
                         Lot("CANDY", "Z-earlier", datetime(2026, 12, 29, 5), Decimal("480.0")))
