import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "setup"))
from check_roles import damp_ok, weather_same  # noqa: E402
from load_dataset import box_done, parse_fks, parse_session  # noqa: E402

N, FP = "0123456789abcdef", "a" * 64


class SessionResultTest(unittest.TestCase):
    def test_own_lines_only(self):
        out = f"SC>\nHRLOCK {N} held\nLOAD Location SQLCODE=0 ROWS=17 WANT=17\nLOADEND TLEVEL=0 RC=0\n\nHRRESULT {N} {FP} RC=0\n"
        self.assertEqual(parse_session(out, N, FP), ("held", 0))

    def test_error_text_ending_in_rc_is_not_a_result(self):
        # the old regex took "RC=10" at the end of any line; here Load never reported
        out = f"\nHRLOCK {N} held\nLOADERR load: <UNDEFINED> x RC=10\nLOCK held RC=10\n"
        self.assertEqual(parse_session(out, N, FP), ("held", None))

    def test_other_runs_nonce_or_fingerprint(self):
        out = f"\nHRLOCK ffffffffffffffff held\nHRRESULT ffffffffffffffff {FP} RC=0\nHRRESULT {N} {'b' * 64} RC=0\n"
        self.assertEqual(parse_session(out, N, FP), (None, None))

    def test_busy(self):
        self.assertEqual(parse_session(f"\nHRLOCK {N} busy\n\nHRRESULT {N} {FP} RC=3\n", N, FP), ("busy", 3))


class BoxCleanupTest(unittest.TestCase):
    """docker exec died (137): only this run's result or busy line lets the host delete the box."""
    def test_held_without_result_keeps_it(self):
        self.assertFalse(box_done(*parse_session(f"\nHRLOCK {N} held\nLOAD Location SQLCODE=0 ROWS=17 WANT=17\n", N, FP)))

    def test_no_lock_line_keeps_it(self):
        self.assertFalse(box_done(*parse_session("SC>\n", N, FP)))

    def test_two_lock_lines_keep_it(self):
        self.assertFalse(box_done(*parse_session(f"\nHRLOCK {N} held\nHRLOCK {N} held\n", N, FP)))

    def test_busy_or_result_removes_it(self):
        self.assertTrue(box_done(*parse_session(f"\nHRLOCK {N} busy\n", N, FP)))
        self.assertTrue(box_done(*parse_session(f"\nHRLOCK {N} held\nHRRESULT {N} {FP} RC=1\n", N, FP)))


class ForeignKeysTest(unittest.TestCase):
    def test_clean_read(self):
        out = "SC>FK SC_Data|MfgOrder|FK1|Product|NO ACTION\nFK SC_Data|X|FK2|Location|NO ACTION\n\nFKEND\n"
        self.assertEqual(len(parse_fks(out)), 2)

    def test_fetch_error_after_some_rows(self):
        out = "SC>FK SC_Data|MfgOrder|FK1|Product|NO ACTION\nFKERR fetch SQLCODE=-400 <DIVIDE>\n"
        self.assertIsNone(parse_fks(out))


class DampTileTest(unittest.TestCase):
    def test_number(self):
        self.assertTrue(damp_ok({"raw": 80, "error": ""}))
        self.assertTrue(damp_ok({"raw": 0.5}))

    def test_no_live_value(self):
        self.assertTrue(damp_ok({"raw": "", "error": "no value for live"}))

    def test_json_true_is_not_a_number(self):
        self.assertFalse(damp_ok({"raw": True}))

    def test_other_errors(self):
        self.assertFalse(damp_ok({"raw": "", "error": "no value for replay"}))
        self.assertFalse(damp_ok({"raw": "", "error": "<PROTECT> ^DeepSee.Cache"}))
        self.assertFalse(damp_ok({"raw": 80, "error": "<PROTECT>"}))


if __name__ == "__main__":
    unittest.main()


class WeatherSameTest(unittest.TestCase):
    P1, P2 = {"header": 40, "atUtc": "x"}, {"header": 45, "atUtc": "y"}

    def test_no_pull_yet_on_either_side(self):
        empty = {"lastPull": "", "lastGoodPull": ""}
        self.assertTrue(weather_same(empty, [empty, empty]))

    def test_viewer_blind_while_admin_sees_a_pull(self):
        self.assertFalse(weather_same({"lastPull": "", "lastGoodPull": ""}, [{"lastPull": self.P1, "lastGoodPull": self.P1}] * 2))

    def test_pull_lands_between_requests(self):
        old, new = {"lastPull": self.P1, "lastGoodPull": self.P1}, {"lastPull": self.P2, "lastGoodPull": self.P2}
        self.assertTrue(weather_same(new, [old, new]))
        self.assertFalse(weather_same({"lastPull": self.P2, "lastGoodPull": self.P1}, [old, new]))
