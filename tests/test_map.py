"""Run with python -m unittest discover -s tests. No network, GPS or display required."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import pygame

from flightscope.config import Config
from flightscope.model import Aircraft, Fleet
from flightscope.routes import Route
from flightscope.sources.gps import GpsSource
from flightscope.touch import PINCH
from flightscope.ui.admin import AdminScreen, TABS
from flightscope.ui.aircraft import YELLOW, direction_summary, distance_from_home, speed, symbol
from flightscope.ui.card import CardScreen
from flightscope.ui.charging import ChargingScreen
from flightscope.ui.chart import BayChart
from flightscope.ui.keyboard import KeyboardScreen
from flightscope.ui.mapview import MapScreen
from flightscope.ui.splash import SplashScreen


class TestMap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pygame.init()
        cls.screen = pygame.display.set_mode((800, 480))
        cls.chart = BayChart()

    @classmethod
    def tearDownClass(cls):
        pygame.quit()

    def setUp(self):
        cfg = Config()
        self.app = SimpleNamespace(
            cfg=cfg, fleet=Fleet(cfg.home_lat, cfg.home_lon),
            gps=SimpleNamespace(here=lambda: None, lat=None),
            battery=SimpleNamespace(present=False), mode="wifi",
            routes=Mock(), offdb=Mock(), photos=Mock(), push=Mock(), make_admin=Mock(),
        )
        self.app.make_card = lambda key: CardScreen(self.app, key)
        self.app.routes.get.return_value = self.app.offdb.route.return_value = self.app.photos.get.return_value = None
        world = SimpleNamespace(ready=False, labels=dict(airports=[], places=[], countries=[]))
        with patch("flightscope.ui.mapview.World", return_value=world), \
             patch("flightscope.ui.mapview.BayChart", return_value=self.chart):
            self.view = self.app.map = MapScreen(self.app)

    def test_default_home_and_chart(self):
        self.assertEqual(self.view.center, [37.75965, -122.42608])
        self.assertEqual(self.view.feed_points()[0], (*self.app.fleet.home, 150))
        self.assertEqual(self.view.to_px(*self.app.fleet.home), (400, 240))
        self.assertIsNotNone(self.chart.image)
        self.view.draw(self.screen)
        self.assertIn("San Francisco", [p["name"] for p in self.view._labels[1]])
        # An offshore point and downtown SF exercise both crop and projection.
        for lon, ocean in [(-122.65, True), (-122.418, False)]:
            x, y = self.view.to_px(37.78, lon)
            r, g, b, _ = self.view._layer.get_at((round(x + 800), round(y + 480)))
            self.assertEqual(b > r + 25, ocean)
        self.assertFalse(self.chart.draw(self.screen, lambda la, lo: self.view.to_px(la, lo, [51, 0]), 96))

    def test_tap_prefers_airborne_marker_then_opens_and_closes_details(self):
        lat, lon = self.view.to_geo(228, 180)
        self.app.fleet.update([
            dict(hex="000001", lat=lat, lon=lon, alt_baro="ground", track=90),
            dict(hex="000002", lat=lat, lon=lon, alt_baro=5000, track=45, flight="UAL123"),
        ], "net")
        self.view.draw(self.screen)
        self.assertEqual(self.view._targets, [("000002", (228, 180))])
        self.view.tap((228, 180))
        self.assertEqual(self.view.selected, "000002")
        self.view.draw(self.screen)
        self.view.tap(self.view.card_rect.center)
        card = self.app.push.call_args.args[0]
        self.assertIsInstance(card, CardScreen)
        card.draw(self.screen)
        self.app.routes.get.return_value = Route(dict(iata="SFO", city="San Francisco"),
                                                 dict(iata="LAX", city="Los Angeles"), "United")
        self.view.draw(self.screen)
        card.draw(self.screen)
        self.view.tap(self.view.close_rect.center)
        self.assertIsNone(self.view.selected)

    def test_route_falls_back_to_local_airports_when_callsign_is_reused(self):
        plane = Aircraft("abc123", flight="UAL2754", lat=37.69, lon=-122.27, track=60)
        stale = Route(dict(iata="BOG", lat=4.7, lon=-74.1),
                      dict(iata="EWR", lat=40.7, lon=-74.2), "United")
        self.app.routes.get.return_value = stale
        origin = dict(iata="SFO", lat=37.62, lon=-122.38)
        dest = dict(iata="ORD", lat=41.98, lon=-87.9)
        self.app.offdb.route.return_value = dict(origin=origin, dest=dest)
        route = self.view.route_for(plane)
        self.assertEqual((route.origin, route.dest, route.airline), (origin, dest, "United"))
        px = self.view.to_px(plane.lat, plane.lon)
        self.assertEqual(self.view._route_target(plane, route, px), self.view.to_px(41.98, -87.9))
        self.view.route_for(plane)
        self.app.offdb.route.assert_called_once()
        current = Route(origin, dict(iata="LAX", lat=33.94, lon=-118.4), "United")
        self.app.routes.get.return_value = current
        self.assertIs(self.view.route_for(plane), current)
        self.app.routes.get.return_value = stale
        self.app.offdb.route.return_value = dict(origin=stale.origin, dest=stale.dest)
        plane.flight = "UAL999"
        self.assertIsNone(self.view.route_for(plane).dest)

    def test_registration_only_uses_short_heading_without_inventing_airports(self):
        a = Aircraft("a161a2", reg="N1886V", lat=37.75, lon=-122.4, track=13, gs=105, dst=6.8)
        self.assertIsNone(self.view.route_for(a))
        self.assertEqual(direction_summary(a), "Flying north")
        self.assertEqual(distance_from_home(a), "7.8 mi from home")
        self.assertEqual(speed(a), "121 mph")
        x, y = self.view._route_target(a, None, (400, 240))
        self.assertTrue(400 < x < 430 and 140 < y < 160)
        a.on_ground = True
        self.assertIsNone(self.view._route_target(a, None, (400, 240)))
        a.on_ground = False
        a.track = None
        self.assertIsNone(self.view._route_target(a, None, (400, 240)))

    def test_only_destination_gets_a_dotted_path_in_both_views(self):
        a = Aircraft("abc123", lat=37.78, lon=-122.39, track=90, flight="UAL123")
        rt = Route(dict(iata="SFO", lat=37.62, lon=-122.38),
                   dict(iata="OAK", lat=37.72, lon=-122.22), "United")
        for _ in range(2):
            with patch.object(self.view, "_dotted", wraps=self.view._dotted) as draw:
                self.view._draw_route(self.screen, a, rt, 372, [])
                draw.assert_called_once()
                self.assertEqual(draw.call_args.args[2], self.view.to_px(37.72, -122.22))
            self.view.toggle_radar()

    def menu_target(self, key):
        self.view.tap(self.view.status_rect.center)
        return next(r.center for name, _, r in self.view._menu_items() if name == key)

    def test_pinch_and_home(self):
        anchor = (320, 240)
        geo = self.view.to_geo(*anchor)
        for phase, scale in [("start", 1), ("move", 2), ("end", 2)]:
            self.view.handle(pygame.event.Event(PINCH, phase=phase, scale=scale, center=anchor))
        self.assertEqual(self.view.zoom, self.app.cfg.start_zoom_nm / 2)
        self.assertAlmostEqual(self.view.to_px(*geo)[0], anchor[0])
        self.view.tap(self.menu_target("home"))
        self.assertEqual(tuple(self.view.center), self.app.fleet.home)
        self.assertEqual(self.view.zoom, self.app.cfg.start_zoom_nm)

    def test_hold_home_enters_setup(self):
        p = self.menu_target("home")
        self.view.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=p))
        self.view._hold -= self.view.HOLD_S + 1
        self.view.update(.05)
        self.app.push.assert_called_once_with(self.app.make_admin.return_value)

    def test_boot_setup_and_keyboard_without_optional_hardware(self):
        self.assertEqual(self.app.cfg.splash_title, "Bellie's Flightscope")
        SplashScreen(self.app).draw(self.screen)
        self.app.net = SimpleNamespace(ok=False, error=None, stamp=0)
        self.app.sleeper = None
        self.app.local = SimpleNamespace(present=False)
        self.app.gps = Mock(fix=False, status=lambda: "No GPS", signal_text=lambda: "—")
        self.app.battery.cells = False
        panel = AdminScreen(self.app)
        for index, name in enumerate(TABS):
            with self.subTest(tab=name):
                panel.tab = index
                panel.draw(self.screen)
        keyboard = KeyboardScreen(self.app, "Wi-Fi", secret=True)
        keyboard.draw(self.screen)
        self.assertFalse(keyboard.show)

    def test_charging_screen_returns_when_unplugged(self):
        self.app.pop = Mock()
        self.app.battery = Mock(charging=True, state="charging", percent=70, eta_text=lambda: "")
        page = ChargingScreen(self.app)
        page.draw(self.screen)
        self.app.battery.state = "full"
        page.update(.05)
        page.draw(self.screen)
        self.app.battery.charging = False
        page.update(.05)
        self.app.pop.assert_called_once_with()

    def test_radar_uses_the_same_center_and_real_aircraft(self):
        lat, lon = self.view.to_geo(450, 165)
        self.app.fleet.update([dict(hex="abcdef", lat=lat, lon=lon, track=145, flight="SWA1249")], "net")
        points = self.view.feed_points()
        self.view.tap(self.menu_target("radar"))
        self.view.draw(self.screen)
        self.assertEqual(self.view.feed_points(), points)
        self.assertEqual(self.view._targets, [("abcdef", (450, 165))])
        self.view.tap((450, 165))
        self.assertEqual(self.view.selected, "abcdef")
        self.view.handle(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_r))
        self.assertIsNone(self.view.radar)
        self.view.draw(self.screen)
        self.assertEqual(self.view.selected, "abcdef")

    def test_only_zoom_and_recenter_are_persistent_in_both_views(self):
        for _ in range(2):
            self.assertEqual(set(self.view.controls), {"plus", "minus", "recenter"})
            self.assertIsNone(self.view._control_at((760, 202)))
            for key, button in self.view.controls.items():
                self.assertEqual(self.view._control_at(button.center), key)
            target = self.menu_target("space")
            self.assertEqual(self.view._control_at(target), "space")
            self.view.tap((400, 350))
            self.assertIsNone(self.view._control_at(target))
            self.view.toggle_radar()

    def test_first_fix_moves_map_once_and_only_live_gps_has_a_marker(self):
        home = self.app.fleet.home
        g = self.app.gps
        g.present = True
        self.view.zoom = 22
        overlay = pygame.Surface((800, 480), pygame.SRCALPHA)
        self.view._draw_location(overlay, [])
        self.assertFalse(overlay.get_bounding_rect())
        g.lat, g.lon = 37.76, -122.42
        g.here = lambda: (g.lat, g.lon)
        g.hdop, g.speed_kt = 1.2, 0
        self.view.update(.05)
        self.assertEqual(self.view.center, [g.lat, g.lon])
        self.assertEqual(self.view.zoom, 22)
        self.assertEqual(self.app.fleet.home, home)
        self.assertEqual(self.view.feed_points()[0], (37.8, -122.4, 150))
        self.view._draw_location(overlay, [])
        self.assertTrue(overlay.get_bounding_rect().collidepoint(400, 240))
        g.lat += .01
        self.view.update(.05)
        self.assertEqual(self.view.center, [37.76, -122.42])
        g.here = lambda: None
        self.view.tap(self.view.controls["recenter"].center)
        overlay.fill((0, 0, 0, 0))
        self.view._draw_location(overlay, [])
        self.assertFalse(overlay.get_bounding_rect())

    def test_pan_before_fix_and_recenter_while_waiting(self):
        self.app.gps.present = True
        self.view.pan_px(80, 0)
        dragged = self.view.center.copy()
        self.app.gps.here = lambda: (37.76, -122.42)
        self.view.update(.05)
        self.assertEqual(self.view.center, dragged)
        self.app.gps.here = lambda: None
        self.view.tap(self.view.controls["recenter"].center)
        self.assertEqual(self.view.center, dragged)
        self.app.gps.here = lambda: (37.76, -122.42)
        self.view.update(.05)
        self.assertEqual(self.view.center, [37.76, -122.42])

    def test_fixed_position_ignores_gps_and_recenter_preserves_zoom(self):
        self.app.cfg.fixed_position = True
        self.app.gps = Mock(present=True, lat=38.2, fix=True, here=Mock(return_value=(38.2, -123.0)))
        with patch("flightscope.ui.mapview.World", return_value=self.view.world), \
             patch("flightscope.ui.mapview.BayChart", return_value=self.chart):
            self.view = self.app.map = MapScreen(self.app)
        self.view.zoom = 40
        self.view.update(.05)
        self.assertEqual(tuple(self.view.center), self.app.fleet.home)
        for _ in range(2):
            self.view.pan_px(75, 0)
            self.view.tap(self.view.controls["recenter"].center)
            self.assertEqual(tuple(self.view.center), self.app.fleet.home)
            self.assertEqual(self.view.zoom, 40)
            self.view._draw_location(self.screen, [])
            self.view._draw_mode(self.screen)
            self.view.toggle_radar()
        self.app.gps.here.assert_not_called()
        admin = AdminScreen(self.app)
        admin.tab = TABS.index("Settings")
        admin.draw(self.screen)
        with patch("flightscope.ui.admin.C.save") as save:
            for event in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
                admin.handle(pygame.event.Event(event, pos=(680, 216)))
            save.assert_called_once_with(self.app.cfg)
        self.assertFalse(self.app.cfg.fixed_position)
        self.assertEqual(self.view.center, [38.2, -123.0])

    def test_only_simulated_traffic_blinks_on_map_and_radar(self):
        green = (76, 225, 154)
        for _ in range(2):
            for mode in ("wifi", "demo", "antenna", "none"):
                self.app.mode = mode
                for now in (.2, .8):
                    self.screen.fill((0, 0, 0))
                    with patch("flightscope.ui.mapview.time.monotonic", return_value=now), \
                         patch("flightscope.ui.mapview.text") as label:
                        rect = self.view._draw_mode(self.screen)
                    expected = {"antenna": "ANTENNA", "none": "NO SIGNAL"}.get(mode, "LIVE")
                    self.assertEqual(label.call_args.args[1], expected)
                    dot = self.screen.get_at((rect.left + 16, rect.centery))[:3]
                    self.assertEqual(dot == green, mode in ("wifi", "antenna") or (mode == "demo" and now == .2))
            self.view.toggle_radar()

    def test_recenter_uses_only_fresh_gps_at_same_zoom(self):
        # Feed a fix directly, without opening the Pi serial port.
        gps = self.app.gps = GpsSource.__new__(GpsSource)
        gps.hdop = None
        gps.present = True
        gps._parse("$GPRMC,120000,A,3740.000,N,12210.000,W,0,0")
        home = self.app.fleet.home
        self.view.zoom = 62
        for mode in ("map", "radar"):
            for age in (0, 61):
                with self.subTest(mode=mode, age=age):
                    gps.updated = 1000 - age
                    self.view.pan_px(55, -50)
                    expected = (gps.lat, gps.lon) if age == 0 else tuple(self.view.center)
                    p = self.view.controls["recenter"].center
                    with patch("time.time", return_value=1000):
                        self.view.draw(self.screen)
                        self.view.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=p))
                        self.view.handle(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=p))
                    with patch("time.time", return_value=1001):
                        self.view.update(.05)
                    self.assertEqual(tuple(self.view.center), expected)
                    self.assertEqual(self.view.zoom, 62)
                    self.assertEqual(bool(self.view.radar), mode == "radar")
                    self.assertEqual(self.app.fleet.home, home)
            self.view.toggle_radar()

    def test_recenter_without_gps_returns_home_and_dismisses_menu(self):
        self.app.cfg.home_lat, self.app.cfg.home_lon = 40.7, -74.0
        self.view.zoom = 18
        self.view.pan_px(80, 0)
        self.view.tap(self.view.status_rect.center)
        self.view.tap(self.view.controls["recenter"].center)
        self.assertFalse(self.view.menu_until)
        self.assertEqual(tuple(self.view.center), (40.7, -74.0))
        self.assertEqual(self.view.zoom, 18)
        overlay = pygame.Surface((800, 480), pygame.SRCALPHA)
        self.view._draw_location(overlay, [])
        self.assertFalse(overlay.get_bounding_rect())

    def test_space_opens_from_either_mode_without_moving_the_map(self):
        with patch.object(self.view.orbits, "update") as update:
            for mode in ("Map", "Radar"):
                self.view.tap(self.menu_target("space"))
                page = self.app.push.call_args.args[0]
                self.assertEqual(page.back, mode)
                page.draw(self.screen)
                update.assert_called_with(self.app.fleet.home)
                self.view.toggle_radar()

    def test_space_tap_swipe_and_polar_tracks(self):
        with patch.object(self.view.orbits, "update"):
            self.view.show_space()
            page = self.app.push.call_args.args[0]
            page.orbits.satellites = tuple(
                SimpleNamespace(name=name, track=[(lat, 10)], mission="Test", height_km=430,
                                elevation=-20, upcoming=None)
                for name, lat in [("ISS", 20), ("Hubble", -15), ("CryoSat-2", 89)])
            page.draw(self.screen)
            for lat in (-90, 90):
                self.assertTrue(0 <= page._xy(lat, 0)[1] < 363)
            for start, end, focus in [((422, 209), (422, 209), "Hubble"),
                                      ((600, 400), (300, 400), "CryoSat-2"),
                                      ((600, 400), (300, 400), "ISS")]:
                page.handle(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=start))
                page.handle(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=end))
                self.assertEqual(page.focus, focus)
                page.draw(self.screen)

    def test_marker_rotation(self):
        north = symbol(0, 32, YELLOW)
        east = symbol(90, 32, YELLOW)
        # A point on the right wing turns clockwise to the bottom.
        self.assertEqual(north.get_at((31, 24))[:3], YELLOW)
        self.assertEqual(east.get_at((18, 31))[:3], YELLOW)
        self.assertNotEqual(east.get_at((31, 24))[:3], YELLOW)  # shadow only
        self.assertNotEqual(north.get_at((18, 31))[:3], YELLOW)
