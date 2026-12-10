import unittest

from setup.check_weather_failure import check_failure


LOCATION = "LOC-HR-MISSING-TEST"


class WeatherFailureTest(unittest.TestCase):
    def setUp(self):
        good = {"header": 70, "ok": 1}
        self.before = {"weather": {"lastPull": good, "lastGoodPull": good}}
        self.after = {"weather": {
            "lastPull": {"header": 74, "ok": 0, "error": f"no coordinates on Location {LOCATION}"},
            "lastGoodPull": good.copy(),
        }}

    def test_failed_reply_leaves_last_good_pull_intact(self):
        self.assertEqual(check_failure(self.before, self.after, 74, LOCATION), (74, 70))

    def test_missing_success_baseline_cannot_pass(self):
        self.before["weather"]["lastGoodPull"] = {}
        with self.assertRaisesRegex(ValueError, "lastGoodPull"):
            check_failure(self.before, self.after, 74, LOCATION)

    def test_later_unrelated_reply_cannot_pass(self):
        self.after["weather"]["lastPull"]["header"] = 75
        with self.assertRaisesRegex(ValueError, "Visual Trace"):
            check_failure(self.before, self.after, 74, LOCATION)

    def test_successful_reply_cannot_pass(self):
        self.after["weather"]["lastPull"]["ok"] = True
        with self.assertRaisesRegex(ValueError, "failed reply"):
            check_failure(self.before, self.after, 74, LOCATION)

    def test_wrong_location_error_cannot_pass(self):
        self.after["weather"]["lastPull"]["error"] = "no coordinates on Location LOC-OTHER"
        with self.assertRaisesRegex(ValueError, "location error"):
            check_failure(self.before, self.after, 74, LOCATION)

    def test_refreshed_success_cannot_pass(self):
        self.after["weather"]["lastGoodPull"]["header"] = 73
        with self.assertRaisesRegex(ValueError, "lastGoodPull changed"):
            check_failure(self.before, self.after, 74, LOCATION)
