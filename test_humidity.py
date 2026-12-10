import os
import unittest
from datetime import datetime, timedelta

from humidity import alert, episodes, hourly, load_csv, zone_rh

T0 = datetime(2026, 12, 14, 0, 0)


def series(values, start=T0):
    return {start + timedelta(hours=i): v for i, v in enumerate(values)}


class ZoneRhTest(unittest.TestCase):
    def test_dew_point_at_zone_temperature_is_saturated(self):
        self.assertEqual(zone_rh(10.0, 10.0), 100.0)
        self.assertEqual(zone_rh(15.0, 10.0), 100.0)  # would condense, capped

    def test_cold_dry_air_stays_dry_indoors(self):
        self.assertLess(zone_rh(-8.0, 10.0), 30)

    def test_known_value(self):
        # dew point 5 C into a 10 C zone: about 71%
        self.assertAlmostEqual(zone_rh(5.0, 10.0), 71.0, delta=0.5)


class EpisodeTest(unittest.TestCase):
    def test_short_spike_is_not_an_episode(self):
        self.assertEqual(episodes(series([60, 75, 75, 60])), [])

    def test_three_hours_is(self):
        ep = episodes(series([60, 75, 80, 71, 60]))
        self.assertEqual(len(ep), 1)
        self.assertEqual((ep[0]["start"], ep[0]["hours"], ep[0]["peak"]), (T0 + timedelta(hours=1), 3, 80))

    def test_limit_is_inclusive(self):
        self.assertEqual(len(episodes(series([70, 70, 70]))), 1)
        self.assertEqual(episodes(series([69.9, 70, 70])), [])

    def test_missing_hour_breaks_run(self):
        s = series([75, 75])
        s.update(series([75, 75], T0 + timedelta(hours=3)))
        self.assertEqual(episodes(s), [])


class HourlyTest(unittest.TestCase):
    def test_observed_beats_forecast_and_max_within_hour(self):
        rs = [{"at": T0.replace(minute=10), "dew": 2.0, "rh": 90, "kind": "observed"},
              {"at": T0.replace(minute=50), "dew": 4.0, "rh": 92, "kind": "observed"},
              {"at": T0, "dew": 9.0, "rh": 99, "kind": "forecast"}]
        self.assertEqual(hourly(rs), {T0: zone_rh(4.0)})
        self.assertEqual(hourly(rs, basis="outdoor"), {T0: 92.0})


class AlertTest(unittest.TestCase):
    S = series([50] * 30 + [80] * 6 + [50] * 10)  # damp from T0+30h for 6 h

    def test_upcoming_within_horizon(self):
        a = alert(self.S, T0, horizon_hours=72)
        self.assertEqual((a["startsInHours"], a["ongoing"], a["hours"]), (30, False, 6))

    def test_beyond_horizon_is_quiet(self):
        self.assertIsNone(alert(self.S, T0, horizon_hours=24))

    def test_ongoing_then_over(self):
        self.assertTrue(alert(self.S, T0 + timedelta(hours=32))["ongoing"])
        self.assertIsNone(alert(self.S, T0 + timedelta(hours=36)))


class ReplayTest(unittest.TestCase):
    CSV = os.path.join(os.path.dirname(__file__), "dataset", "humidity_LOC-WARE-001.csv")

    @unittest.skipUnless(os.path.exists(CSV), "replay dataset not built")
    def test_zone_basis_is_far_quieter_than_outdoor(self):
        rs = load_csv(self.CSV)
        outdoor = episodes(hourly(rs, "outdoor"), limit=85)
        zone = episodes(hourly(rs, "zone"))
        self.assertGreater(len(outdoor), 4 * len(zone))
        self.assertTrue(any(e["start"].date() == datetime(2026, 12, 18).date() for e in zone))


if __name__ == "__main__":
    unittest.main()
