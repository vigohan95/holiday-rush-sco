import os
import sys
import tempfile
import unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup"))
from check_mixed_case import FIXTURE, augment, expected_lot, job_gone, job_script, parse_ident, recheck_script, session_script  # noqa: E402
from load_dataset import PLAN  # noqa: E402
from supplier_kpi import lead_times, po_risk, scorecard  # noqa: E402

D = date(2026, 12, 11)


def empty_dataset(path):
    for name, _table, mapping in PLAN:
        with open(os.path.join(path, f"{name}.csv"), "w", encoding="utf-8", newline="") as f:
            f.write(",".join(mapping) + "\n")


class FixtureTest(unittest.TestCase):
    """The fixture alone, through the CSV reference: what the IRIS run is expected to agree with."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        empty_dataset(cls.tmp.name)
        cls.data = augment(cls.tmp.name, os.path.join(cls.tmp.name, "out"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_two_lines_of_one_po_on_one_shipment_are_one_receipt(self):
        # po-Mix-01 twice on Shp-Mix-01, po-Mix-03 on two shipments the same day: 6 receipts, not 7 or 5
        [row] = lead_times(self.data, D)
        self.assertEqual((row["supplier"], row["receipts"], row["p90Days"]), ("Sup-Mixed-a", 6, 27))

    def test_scorecard_keeps_case_and_counts_each_po_once(self):
        [row] = scorecard(self.data, D)
        self.assertEqual((row["supplier"], row["delivered"], row["onTime"], row["overdueInTransit"], row["posAffected"]),
                         ("Sup-Mixed-a", 5, 3, 1, 4))

    def test_risk_rows_keep_po_case(self):
        rows = {r["po"]: r for r in po_risk(self.data, D)}
        self.assertEqual(set(rows), {"po-Mix-06", "Po-Mix-07"})
        self.assertFalse(rows["po-Mix-06"]["alreadyLate"])
        self.assertEqual((rows["Po-Mix-07"]["promiseFrom"], rows["Po-Mix-07"]["daysPastPromise"]), ("committed", 2))

    def test_ids_differ_from_their_upper_case(self):
        ids = [r["ID"] if "ID" in r else r["id"] for _name, rows in FIXTURE for r in rows]
        self.assertTrue(all(i != i.upper() for i in ids))

    def test_session_rolls_back_and_quotes(self):
        s = session_script("n0", ["2026-12-11"])
        self.assertIn("tstart", s)
        self.assertLess(s.index("tstart"), s.index("INSERT INTO SC_Data.Supplier"))
        self.assertLess(s.rindex("INSERT INTO"), s.index("trollback"))
        self.assertIn('"Mixed ""Case"" Test Supplier"', s)

    def test_expected_lot_follows_the_21_day_rule(self):
        self.assertEqual(expected_lot("Prod-Mixed-1", "2026-11-25"), "inv-Mix-2")  # 25 days left, earliest expiry
        self.assertEqual(expected_lot("Prod-Mixed-1", "2026-11-28"), "inv-Mix-2")  # 22 days left still ships
        self.assertEqual(expected_lot("Prod-Mixed-1", "2026-11-29"), "inv-Mix-1")  # 21 days left does not
        self.assertIsNone(expected_lot("prod-mixed-2", "2026-11-25"))

    def test_recheck_matches_uids_exactly(self):
        s = recheck_script("n0")
        self.assertIn("%EXACT(uid) = ?", s)
        self.assertIn('"Po-Mix-07"', s)

    def test_session_records_its_job_before_tstart_and_stalls_inside_it(self):
        s = session_script("n0", ["2026-12-11"], stall=30)
        self.assertLess(s.index('w "MIXJOB n0 ",$job'), s.index("tstart"))
        self.assertLess(s.index("/tmp/hr-mixcase-n0.job"), s.index("tstart"))
        self.assertLess(s.rindex("INSERT INTO SC_Data.ProductInventory"), s.index("hang 30"))
        self.assertLess(s.index("hang 30"), s.index("trollback"))
        self.assertNotIn("hang", session_script("n0", ["2026-12-11"]))

    def test_tstart_only_after_the_job_file_is_written_and_closed(self):
        s = session_script("n0", ["2026-12-11"])
        ok = s.index("set ok=1")
        self.assertLess(s.index("close \"/tmp/hr-mixcase-n0.job\""), ok)
        self.assertLess(ok, s.index("if ok tstart"))
        # an error on any line before must not leave the inserts running outside a transaction
        self.assertLess(s.index("if ok tstart"), s.index("if '$tlevel"))
        self.assertLess(s.index("if '$tlevel"), s.index("INSERT INTO"))
        self.assertIn("StartTimeUTC", s[:s.index("if ok tstart")])
        self.assertNotIn("tstart", s.replace("if ok tstart", ""))
        # a braceless IF skips the rest of its line when false: it must not guard the write
        [line] = [l for l in s.split("\n") if "set ok=1" in l]
        self.assertNotIn(" if ", line)

    def test_halt_does_not_share_a_line_with_the_diagnostic(self):
        # a WRITE that throws skips the rest of its line; the halt must not be on it
        for fault in (None, "diag"):
            s = session_script("n0", ["2026-12-11"], fault=fault)
            head = s[:s.index("INSERT INTO")].split("\n")
            self.assertIn("if '$tlevel halt", head, fault)
            for l in head:
                if "$tlevel" in l and l != "if '$tlevel halt":
                    self.assertNotRegex(l, r"(^| )(h|halt)( |$)", l)

    def test_diag_fault_makes_the_diagnostic_throw_without_a_job_file(self):
        s = session_script("n0", ["2026-12-11"], fault="diag")
        self.assertNotIn("/tmp/hr-mixcase-n0.job", s)
        [line] = [l for l in s.split("\n") if "NOTSTART" in l]
        self.assertIn("1/0", line)
        self.assertNotIn("1/0", session_script("n0", ["2026-12-11"]))

    def test_fault_hooks(self):
        bad = session_script("n0", ["2026-12-11"], fault="jobfile")
        self.assertNotIn("/tmp/hr-mixcase-n0.job", bad)
        quiet = session_script("n0", ["2026-12-11"], fault="stdout")
        self.assertIn("/tmp/hr-mixcase-n0.job", quiet)
        self.assertEqual((session_script("n0", ["2026-12-11"]).count('w "MIXJOB '), quiet.count('w "MIXJOB ')), (2, 1))


class IdentTest(unittest.TestCase):
    def test_only_a_complete_line_counts(self):
        full = "TL1:SC>\nMIXJOB n0 812 2026-12-06T04:00:01.123 MIXJOBOK\n"
        self.assertEqual(parse_ident(full, "n0"), ("812", "2026-12-06T04:00:01.123"))
        for cut in ("MIXJOB n0 812 2026-12-06T04", "MIXJOB n0 81", "MIXJOB n0", "MIXJOB n0 812 2026-12-06T04:00:01.123 MIXJOB"):
            self.assertIsNone(parse_ident(cut + "\n", "n0"), cut)
        self.assertIsNone(parse_ident(full, "n1"))
        self.assertIsNone(parse_ident("MIXJOB n0 x12 2026-12-06T04:00:01 MIXJOBOK\n", "n0"))
        self.assertIsNone(parse_ident("MIXJOB n0 812  MIXJOBOK\n", "n0"))


class JobTest(unittest.TestCase):
    def test_kill_only_when_asked_and_only_the_recorded_job(self):
        self.assertNotIn("Terminate", job_script(812, "2026-12-06T04:00:01.123", kill=False))
        k = job_script(812, "2026-12-06T04:00:01.123", kill=True)
        self.assertIn("set pid=812,", k)
        self.assertIn('want="2026-12-06T04:00:01.123|SC"', k)
        [line] = [l for l in k.split("\n") if "Terminate" in l]
        # identity read again on the same line, right before the call; anything else is skipped
        read, cmp, term = line.index("%OpenId(pid)"), line.index("if cur=want"), line.index("Terminate(pid)")
        self.assertLess(read, cmp)
        self.assertLess(cmp, term)
        self.assertIn('else { w "SKIP ",pid', line[term:])

    def test_identity_is_read_from_a_fresh_object_each_time(self):
        # %OpenId on an id this process still holds returns the cached object, not a new snapshot
        k = job_script(812, "2026-12-06T04:00:01.123", kill=True)
        opens = [i for i in range(len(k)) if k.startswith("%OpenId(pid)", i)]
        self.assertEqual(len(opens), 2)
        for a, b in zip(opens, opens[1:] + [len(k)]):
            self.assertIn("kill p", k[a:b])
        self.assertIn("kill p", k[:opens[0]].split("\n")[-1])

    def test_no_kill_without_a_start_time(self):
        with self.assertRaises(ValueError):
            job_script(812, "", kill=True)

    def test_lock_query_is_filtered_and_its_status_checked(self):
        k = job_script(812, "2026-12-06T04:00:01", kill=True)
        self.assertIn('rs.Execute("P"_pid)', k)
        self.assertNotIn('rs.Execute("")', k)
        self.assertIn("rs.Next(.sc)", k)
        self.assertIn('lq="ok"', k)
        self.assertIn(" lq=", k[k.index('w "AFTER '):])
        self.assertIn('w "AFTER ', job_script(812, "2026-12-06T04:00:01", kill=False))

    def test_every_next_status_is_checked_before_the_row_is_read(self):
        from check_mixed_case import lock_count
        c = lock_count()
        body = c[c.index("for {"):]
        self.assertLess(body.index("rs.Next(.sc)"), body.index("quit:'sc"))
        self.assertLess(body.index("quit:'sc"), body.index('rs.Get("Owner")'))
        self.assertIn("%SYS.LockQuery:List", c)
        self.assertIn("HRTest.Lock:List", lock_count("HRTest.Lock:List"))
        self.assertIn(c, job_script(812, "2026-12-06T04:00:01", kill=False))

    def test_zero_locks_only_from_a_whole_answer(self):
        good = ("JOB 812 alive=1 match=1 locks=3 lq=ok\nTERM 812 rc=1\n"
                "AFTER 812 alive=0 locks=0 lq=ok\nJOBEND 812\n")
        self.assertTrue(job_gone(0, good, "812"))
        self.assertFalse(job_gone(1, good, "812"))           # probe session failed
        self.assertFalse(job_gone(None, good, "812"))        # probe session timed out
        self.assertFalse(job_gone(0, good.replace("JOBEND 812", "JOBEND 8123"), "812"))
        self.assertFalse(job_gone(0, good.replace("JOBEND 812\n", ""), "812"))
        self.assertFalse(job_gone(0, good.replace("AFTER 812 alive=0 locks=0 lq=ok", "AFTER 812 alive=0 locks=0 lq=err"), "812"))
        self.assertFalse(job_gone(0, good.replace("AFTER 812 alive=0 locks=0 lq=ok", "AFTER 812 alive=1 locks=0 lq=ok"), "812"))
        # a cut-off AFTER is not patched up from the JOB line
        self.assertFalse(job_gone(0, good.replace("AFTER 812 alive=0 locks=0 lq=ok", "AFTER 812 alive=0"), "812"))
        self.assertFalse(job_gone(0, "JOB 812 alive=0 match=? locks=0 lq=ok\nJOBEND 812\n", "812"))
        self.assertFalse(job_gone(0, "AFTER 81 alive=0 locks=0 lq=ok\nJOBEND 812\n", "812"))


if __name__ == "__main__":
    unittest.main()
