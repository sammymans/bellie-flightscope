"""Exercise source changes with no network, USB receiver or display."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from flightscope import offline
from flightscope.app import App
from flightscope.config import Config
from flightscope.model import Fleet
from flightscope.sources.network import NetworkSource
from flightscope.sources.readsb import ReadsbSource
from flightscope.ui.mapview import MapScreen
from flightscope.world import DATA


class TestFeeds(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(setattr, offline, "on", offline.on)
        offline.on = False
        self.path = Path(tmp.name, "aircraft.json")
        cfg = Config(readsb_json=str(self.path))
        app = self.app = App.__new__(App)
        app.force_demo = False
        app.net = NetworkSource(cfg)
        app.local = ReadsbSource(cfg)
        app.fleet = Fleet(cfg.home_lat, cfg.home_lon)
        app.mode, app.demo, app._feed_stamp = "none", None, 0
        app._startup_deadline = time.monotonic() + 8
        app.offdb = Mock(enrich=lambda rows: rows)
        app.routes = Mock()
        app.map = MapScreen.__new__(MapScreen)
        app.map.app = app
        app.map.world = SimpleNamespace(labels={"airports": [{"iata": "SFO"}, {"iata": "ORD"}]})

    def radio(self, rows, age=0):
        self.path.write_text(json.dumps({"aircraft": rows}))
        stamp = time.time() - age
        os.utime(self.path, (stamp, stamp))

    def test_network_and_antenna_replace_samples_and_each_other(self):
        app = self.app
        app._ingest()
        self.assertEqual(app.mode, "none")
        app.net.fails = 1
        app._ingest()
        self.assertEqual(app.mode, "demo")
        app.map.selected = "sim001"

        self.radio([dict(hex="a01234", lat=37.6, lon=-122.4)])
        app._ingest()
        self.assertEqual(app.mode, "antenna")
        self.assertIsNone(app.map.selected)
        self.assertEqual(set(app.fleet.by_hex), {"a01234"})
        app.net.latest = [dict(hex="a05678", lat=37.3, lon=-122.3)]
        app.net.stamp, app.net.fails = time.time(), 0
        app._ingest()
        self.assertEqual(app.mode, "wifi")
        self.assertEqual(set(app.fleet.by_hex), {"a05678"})
        app.net.fails = 1
        app._ingest()
        self.assertEqual(app.mode, "wifi")
        app.net.fails = 2
        app._ingest()
        self.assertEqual(app.mode, "antenna")
        self.path.unlink()
        app._ingest()
        self.assertEqual(app.mode, "demo")
        self.assertTrue(all(a.sources == {"demo"} for a in app.fleet.positioned()))

    def test_stale_or_empty_receiver_and_strict_antenna_test(self):
        app = self.app
        app._startup_deadline = 0
        self.radio([dict(hex="f01111", lat=37.7, lon=-122.5)], age=300)
        app._ingest()
        self.assertEqual(app.mode, "demo")
        self.radio([])
        app._ingest()
        self.assertEqual(app.mode, "demo")
        app.antenna_only(True)
        app._ingest()
        self.assertEqual(app.mode, "none")
        self.assertFalse(app.fleet.by_hex)

    def test_empty_successful_network_response_is_not_a_failure(self):
        self.app.net.stamp = time.time()
        self.app._ingest()
        self.assertEqual(self.app.mode, "wifi")
        self.assertFalse(self.app.fleet.by_hex)

    def test_demo_moves_and_resolves_routes_without_external_lookups(self):
        app = self.app
        app.force_demo = True
        app.net.stamp = time.time()
        app.map.world.labels = json.loads((DATA / "world_labels.json").read_text())
        with patch("time.monotonic", return_value=1000):
            app._ingest()
        planes = list(app.fleet.positioned())
        self.assertEqual(len({plane.label for plane in planes}), 12)
        self.assertEqual(len({plane.reg for plane in planes}), 12)
        for plane in planes:
            self.assertRegex(plane.reg, r"^N[1-9][0-9]{2}[A-HJ-NP-Z0-9]{2}$")
            if plane.type == "C172":
                self.assertEqual(plane.label, plane.reg)
            else:
                self.assertRegex(plane.label, r"^[A-Z]{3}[0-9]{1,4}$")
            route = app.map.route_for(plane)
            self.assertTrue(route.origin["city"] and route.dest["city"])
        a = app.fleet.by_hex["sim001"]
        self.assertEqual(a.label, "UAL1482")
        pos, alt = (a.lat, a.lon), a.alt
        with patch("time.monotonic", return_value=1004):
            app._ingest()
        self.assertNotEqual((a.lat, a.lon), pos)
        self.assertGreater(a.alt, alt)
        rt = app.map.route_for(a)
        self.assertEqual((rt.origin["iata"], rt.dest["iata"]), ("SFO", "ORD"))
        app.routes.get.assert_not_called()
        app.offdb.route.assert_not_called()
        with patch("time.monotonic", return_value=1301):
            app._ingest()
        self.assertEqual(len(app.fleet.by_hex["sim001"].trail), 1)
