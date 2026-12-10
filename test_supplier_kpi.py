import unittest
from datetime import date, datetime

from supplier_kpi import MIN_SAMPLES, alert_reasons, days_late, decide, lead_stats, p90_risk, po_risk, status

P = datetime(2026, 12, 5, 9, 0)  # promised arrival
SHIPPED = datetime(2026, 12, 1, 9, 0)


class StatusTest(unittest.TestCase):
    def test_eight_hour_band_matches_sco_cube(self):
        self.assertEqual(status(P, datetime(2026, 12, 5, 17, 0), SHIPPED, date(2026, 12, 11)), "OnTime")
        self.assertEqual(status(P, datetime(2026, 12, 5, 17, 1), SHIPPED, date(2026, 12, 11)), "Late")

    def test_early_counts_as_on_time(self):
        self.assertEqual(status(P, datetime(2026, 12, 2, 9, 0), SHIPPED, date(2026, 12, 11)), "OnTime")

    def test_arrival_after_as_of_is_still_in_transit(self):
        arrived = datetime(2026, 12, 9, 9, 0)
        self.assertEqual(status(P, arrived, SHIPPED, date(2026, 12, 4)), "OnTrack")
        self.assertEqual(status(P, arrived, SHIPPED, date(2026, 12, 6)), "Overdue")
        self.assertEqual(status(P, arrived, SHIPPED, date(2026, 12, 9)), "Late")

    def test_promise_day_itself_is_not_overdue(self):
        self.assertEqual(status(P, None, SHIPPED, date(2026, 12, 5)), "OnTrack")
        self.assertEqual(status(P, None, SHIPPED, date(2026, 12, 6)), "Overdue")

    def test_not_shipped_yet(self):
        self.assertEqual(status(P, None, SHIPPED, date(2026, 11, 30)), "NotShipped")

    def test_days_late(self):
        self.assertEqual(days_late("Late", P, datetime(2026, 12, 8, 9, 0), date(2026, 12, 11)), 3)
        self.assertEqual(days_late("Overdue", P, None, date(2026, 12, 11)), 6)


if __name__ == "__main__":
    unittest.main()


class LeadStatsTest(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(lead_stats([])["receipts"], 0)
        self.assertIsNone(lead_stats([])["avgDays"])

    def test_odd_and_even_median_and_nearest_rank_p90(self):
        s = lead_stats([7, 1, 3])
        self.assertEqual((s["receipts"], s["medianDays"], s["p90Days"], s["maxDays"]), (3, 3, 7, 7))
        s = lead_stats(list(range(1, 11)))  # 1..10: p90 is the 9th value, median 5.5
        self.assertEqual((s["medianDays"], s["p90Days"], s["avgDays"]), (5.5, 9, 5.5))

    def test_mean_rounds_half_up(self):
        self.assertEqual(lead_stats([1, 1, 1, 2, 2, 2, 2, 2])["avgDays"], 1.63)  # 1.625


class P90RiskTest(unittest.TestCase):
    PLACED = date(2026, 12, 1)

    def test_landing_on_the_promise_day_is_not_a_risk(self):
        self.assertIsNone(p90_risk(self.PLACED, date(2026, 12, 9), 8, 300))

    def test_one_day_past_the_promise_is(self):
        r = p90_risk(self.PLACED, date(2026, 12, 8), 8, 300)
        self.assertEqual((r["expected"], r["daysOver"], r["n"]), ("2026-12-09", 1, 300))
        self.assertIn("p90 8d (n=300) = benchmark 2026-12-09", r["reason"])

    def test_too_few_receipts_says_nothing(self):
        self.assertIsNone(p90_risk(self.PLACED, date(2026, 12, 2), 8, MIN_SAMPLES - 1))
        self.assertIsNotNone(p90_risk(self.PLACED, date(2026, 12, 2), 8, MIN_SAMPLES))

    def test_no_history_says_nothing(self):
        self.assertIsNone(p90_risk(self.PLACED, date(2026, 12, 2), None, 0))

    def test_zero_day_p90_same_day_promise(self):
        self.assertIsNone(p90_risk(self.PLACED, self.PLACED, 0, 10))


class PoRiskTest(unittest.TestCase):
    """Tiny dataset: SUP-A has 5 receipts of 3 days (p90 3), SUP-B only 4 receipts."""

    def setUp(self):
        import tempfile, os
        self.dir = tempfile.mkdtemp()
        po = [("PA%d" % i, "SUP-A", "2026-12-0%d" % i, "2026-12-20") for i in range(1, 6)]
        po += [("PB%d" % i, "SUP-B", "2026-12-0%d" % i, "2026-12-20") for i in range(1, 5)]
        # still open on 12-10
        po += [("OPEN-LATE", "SUP-A", "2026-12-08", "2026-12-10"),   # 12-08 + 3 = 12-11 > 12-10
               ("OPEN-EDGE", "SUP-A", "2026-12-08", "2026-12-11"),   # lands on the promise: fine
               ("OPEN-SHIP", "SUP-A", "2026-12-08", "2026-12-30"),   # shipped, committed 12-10 wins
               ("OPEN-FEWN", "SUP-B", "2026-12-08", "2026-12-09"),   # only 4 receipts
               ("FUTURE", "SUP-A", "2026-12-11", "2026-12-11"),      # placed after as-of
               ("SHIP-LATER", "SUP-A", "2026-12-08", "2026-12-30"),  # its truck leaves after as-of
               ("OLD-UNSHIPPED", "SUP-A", "2026-12-01", "2026-12-09")]  # benchmark 12-04 is fine, still nothing by 12-10
        sh, ln = [], []
        for p, s, placed, _ in po[:9]:
            d = date.fromisoformat(placed)
            sh.append(("S" + p, s, placed + " 09:00:00", (d.replace(day=d.day + 3)).isoformat() + " 10:00:00", "2026-12-25 09:00:00"))
            ln.append(("S" + p, p))
        sh.append(("SOPEN-SHIP", "SUP-A", "2026-12-09 09:00:00", "", "2026-12-10 09:00:00"))
        ln.append(("SOPEN-SHIP", "OPEN-SHIP"))
        sh.append(("SSHIP-LATER", "SUP-A", "2026-12-12 09:00:00", "", "2026-12-12 09:00:00"))
        ln.append(("SSHIP-LATER", "SHIP-LATER"))
        w = lambda name, head, rows: open(os.path.join(self.dir, name), "w", newline="").write(
            "\n".join([head] + [",".join(r) for r in rows]) + "\n")
        w("purchaseOrders.csv", "ID,SupplierId,PlacedDate,RequestedDeliveryDate,OrderValue",
          [(p, s, d, r, "100.0") for p, s, d, r in po])
        w("supplyShipments.csv", "ID,SupplierId,ShipDate,DeliveryDate,CommittedDeliveryDate", sh)
        w("supplyShipmentLines.csv", "ShipmentId,OrderId", ln)

    def test_flags_only_what_the_p90_says_will_miss(self):
        got = {r["po"]: r for r in po_risk(self.dir, date(2026, 12, 10)) if not r["alreadyLate"]}
        self.assertEqual(sorted(got), ["OPEN-LATE", "OPEN-SHIP"])
        self.assertEqual((got["OPEN-LATE"]["promiseFrom"], got["OPEN-LATE"]["daysOver"]), ("requested", 1))
        self.assertEqual((got["OPEN-SHIP"]["promised"], got["OPEN-SHIP"]["promiseFrom"]), ("2026-12-10", "committed"))
        self.assertEqual((got["OPEN-LATE"]["p90Days"], got["OPEN-LATE"]["n"]), (3, 5))
        late = {r["po"]: r for r in po_risk(self.dir, date(2026, 12, 11))}["OPEN-LATE"]
        self.assertEqual((got["OPEN-LATE"]["alreadyLate"], late["alreadyLate"], late["daysPastPromise"]), (False, True, 1))
        self.assertTrue(late["reason"].startswith("promised 2026-12-10, 1d ago, nothing received"))

    def test_not_yet_due_come_before_overdue(self):
        rows = po_risk(self.dir, date(2026, 12, 11))
        flags = [r["alreadyLate"] for r in rows]
        self.assertEqual(flags, sorted(flags))
        self.assertIn(False, flags)

    def test_a_truck_leaving_after_as_of_is_not_shipped_yet(self):
        got = {r["po"]: r for r in po_risk(self.dir, date(2026, 12, 11))}
        self.assertNotIn("SHIP-LATER", got)  # requested 12-30, its 12-12 commitment does not exist yet


    def test_overdue_unshipped_is_listed_even_when_p90_was_fine(self):
        self.assertNotIn("OLD-UNSHIPPED", {r["po"] for r in po_risk(self.dir, date(2026, 12, 8))})
        r = {r["po"]: r for r in po_risk(self.dir, date(2026, 12, 10))}["OLD-UNSHIPPED"]
        self.assertEqual((r["alreadyLate"], r["daysPastPromise"], r["promiseFrom"], r["daysOver"]), (True, 1, "requested", -5))

    def test_open_late_keeps_its_supplier_alerted_when_it_goes_overdue(self):
        row = {"supplier": "SUP-A", "onTimePct": 100.0, "overdueInTransit": 0}
        on10 = alert_reasons(row, po_risk(self.dir, date(2026, 12, 10)), 80, 1, 1)
        on11 = alert_reasons(row, po_risk(self.dir, date(2026, 12, 11)), 80, 1, 1)
        self.assertEqual(on10.get("p90"), 2)  # OPEN-LATE, OPEN-SHIP
        self.assertGreaterEqual(on11.get("unshipped", 0), 2)  # OPEN-LATE and OLD-UNSHIPPED now past promise, not shipped
        self.assertTrue(on11)


class DecideTest(unittest.TestCase):
    """15 -> 16 -> 15 -> 16 -> 16 around riskMin 16, nothing else breaching."""

    def run_counts(self, counts, risk_min=16):
        issue, acts = None, []
        for c in counts:
            why = {"p90": c} if c >= risk_min else {}
            act, issue = decide(issue, why)
            acts.append(act)
        return acts

    def test_one_dip_under_the_line_does_not_close_a_p90_only_issue(self):
        self.assertEqual(self.run_counts([15, 16, 15, 16, 15, 15]), ["none", "open", "hold", "refresh", "hold", "close"])

    def test_other_reasons_close_on_the_first_clean_run(self):
        act, issue = decide(None, {"onTime": 55.6, "p90": 20})
        self.assertEqual((act, issue["p90Only"]), ("open", False))
        self.assertEqual(decide(issue, {})[0], "close")
