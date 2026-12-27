"""Use a fixed historical test epoch. Never contact a live satellite service."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from skyfield.api import load, wgs84

from flightscope.config import Config
from flightscope.sources.orbits import CATALOGS, Orbits, next_pass, parse, predict

TLE = b"""ISS (ZARYA)
1 25544U 98067A   26349.51536434  .00005681  00000+0  10785-3 0  9998
2 25544  51.6314 122.6540 0007068 131.5705 228.5891 15.49884282599868
"""
HUBBLE = b"""HST
1 20580U 90037B   26349.21260994  .00004523  00000+0  13217-3 0  9991
2 20580  28.4735 281.5963 0002106   5.0080 355.0538 15.32630046816354
"""


class TestOrbits(unittest.TestCase):
    def setUp(self):
        self.ts = load.timescale(builtin=True)
        self.now = self.ts.utc(2026, 12, 15, 21, 31, 30)

    def test_subpoint_and_next_pass_from_san_francisco(self):
        sat, = parse(TLE, self.ts, self.now)
        cfg = Config()
        observer = wgs84.latlon(cfg.home_lat, cfg.home_lon)
        event = next_pass(sat, observer, self.now)
        station = predict(sat, observer, self.now, event)
        self.assertEqual(station.name, "ISS")
        self.assertAlmostEqual(station.track[0][0], -23.10, delta=.1)
        self.assertAlmostEqual(station.track[0][1], 53.71, delta=.1)
        self.assertAlmostEqual(station.height_km, 428, delta=1)
        self.assertEqual(len(station.track), 91)
        expected = self.ts.utc(2026, 12, 16, 11, 43, 20).utc_datetime().timestamp()
        self.assertAlmostEqual(event.rise, expected, delta=4)
        self.assertAlmostEqual(event.peak, 18, delta=1)
        self.assertLess(event.rise, event.end)
        during = self.ts.utc(2026, 12, 16, 11, 45, 30)
        ongoing = next_pass(sat, observer, during)
        self.assertAlmostEqual(ongoing.rise, expected, delta=4)

    def test_missing_and_expired_elements_are_rejected(self):
        for data in (TLE, b"<html>unavailable</html>"):
            with self.assertRaises(ValueError):
                parse(data, self.ts, self.now + 8)

    def test_cache_reuse_and_offline_fallback(self):
        with TemporaryDirectory() as tmp, patch("flightscope.offline.urlopen") as fetch:
            Path(tmp, "stations.tle").write_bytes(TLE)
            orbits = Orbits(Config(cache_dir=tmp))
            sats, _ = orbits._load("stations", self.ts, self.now)
            self.assertEqual(sats[0].model.satnum, 25544)
            fetch.assert_not_called()
            with patch("flightscope.sources.orbits.REFRESH", 0):
                fetch.side_effect = OSError("offline")
                sats, _ = orbits._load("stations", self.ts, self.now)
                self.assertEqual(sats[0].model.satnum, 25544)
                fetch.assert_called_once()

    def test_science_catalog_and_partial_outage(self):
        hubble, = parse(TLE + HUBBLE, self.ts, self.now, CATALOGS["science"])
        observer = wgs84.latlon(37.78, -122.39)
        self.assertEqual(predict(hubble, observer, self.now, None).name, "Hubble")
        with TemporaryDirectory() as tmp, patch("flightscope.offline.urlopen", side_effect=OSError("offline")):
            Path(tmp, "science.tle").write_bytes(HUBBLE)
            orbits = Orbits(Config(cache_dir=tmp))
            orbits.ts = self.ts
            with patch.object(self.ts, "now", return_value=self.now):
                orbits._run((37.78, -122.39))
            self.assertEqual([s.name for s in orbits.satellites], ["Hubble"])
