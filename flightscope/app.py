"""Event loop, screen stack, data plumbing."""
from __future__ import annotations
import os, subprocess, time
from pathlib import Path
import pygame
from . import config as C, safefile
from .model import Fleet
from .sources.demo import DemoTraffic
from .sources.network import NetworkSource
from .sources.readsb import ReadsbSource
from .sources.gps import GpsSource
from .photos import PhotoCache
from . import display as D
from .touch import PINCH, Touch
from .routes import RouteCache
from . import offline
from .offlinedb import OfflineDB
from .power import Backlight, DongleSleeper, Battery
from .ui.splash import SplashScreen
from .ui.charging import ChargingScreen
from .ui.mapview import MapScreen
from .ui.card import CardScreen

class App:
    def __init__(self, cfg: C.Config, demo=False):
        self.cfg = cfg
        self.restore_clock()                # before anything talks HTTPS
        D.select_driver(cfg)          # must precede pygame.init(): SDL picks its video driver then
        pygame.init()
        self.display = D.make(cfg)
        self.screen = self.display.surface
        self.touch = Touch() if isinstance(self.display, D.FbDisplay) else None
        self.clock = pygame.time.Clock()
        self.fleet = Fleet(cfg.home_lat, cfg.home_lon)
        self.force_demo = demo
        self.demo = None
        self.mode = "none"
        self._startup_deadline = time.monotonic() + 8
        self.net = NetworkSource(cfg)
        if not demo: self.net.start()
        self.local = ReadsbSource(cfg)
        self.gps = GpsSource(cfg)
        self.photos = PhotoCache(cfg)
        self.offdb = OfflineDB(cfg)
        self.routes = RouteCache(cfg); self.routes.db = self.offdb
        self.backlight = Backlight(cfg) if not cfg.windowed else None
        self.sleeper = DongleSleeper(self) if not demo and (self.local.present or not cfg.windowed) else None
        self.battery = Battery(cfg)
        self._swallow = False
        self.map = MapScreen(self)
        self.net.points = self.map.feed_points               # the feed looks wherever the map is looking
        self.stack = [SplashScreen(self)]
        self.save_boot_frame()
        self._feed_stamp = 0.0; self._shot_check = 0.0; self._clock_saved = 0.0
        self.last_input = time.time()
        self.running = True

    CLOCK_FILE = Path("/data/cache/clock")

    def restore_clock(self):
        """Restore a recent clock on read-only installs so HTTPS can work before NTP syncs."""
        try: t = float(self.CLOCK_FILE.read_text())
        except (OSError, ValueError): return
        ahead = t - time.time()
        if ahead > 60 and not os.path.exists("/run/systemd/timesync/synchronized"):
            r = subprocess.run(["sudo", "-n", "date", "-u", "-s", f"@{int(t)}"], capture_output=True, text=True)
            print(f"clock: wound forward {ahead / 86400:.1f} days from the saved time ({'ok' if r.returncode == 0 else r.stderr.strip()[:60]})", flush=True)

    def _save_clock(self):
        now = time.time()
        if now - self._clock_saved < 300 or not self.CLOCK_FILE.parent.is_dir(): return
        self._clock_saved = now
        try: safefile.write_text(self.CLOCK_FILE, f"{int(now)}\n")
        except OSError as e: print(f"clock: {e}", flush=True)

    BOOT_FRAME = Path("/data/cache/bootsplash.fb")       # shown by flightscope-bootsplash.service early in boot

    def save_boot_frame(self):
        """The splash's first frame in the framebuffer's format, rewritten only when it changes (title, panel)."""
        if not isinstance(self.display, D.FbDisplay) or not self.BOOT_FRAME.parent.is_dir(): return
        try:
            surf = pygame.Surface((self.display.w, self.display.h)); self.stack[0].draw(surf, up=0.0)
            raw = self.display.raw(surf)
            if not self.BOOT_FRAME.exists() or self.BOOT_FRAME.read_bytes() != raw:
                tmp = self.BOOT_FRAME.with_suffix(".tmp"); tmp.write_bytes(raw)
                safefile.copy_file(tmp, self.BOOT_FRAME); tmp.unlink()
                print(f"boot frame saved -> {self.BOOT_FRAME}", flush=True)
        except Exception as e: print(f"boot frame: {e}", flush=True)

    CHARGE_SCREEN_AFTER_S = 60.0

    def _charging_check(self):
        """Show charging progress after a minute of inactivity outside Setup."""
        top = self.stack[-1]
        if isinstance(top, (ChargingScreen, SplashScreen)) or type(top).__name__ == "AdminScreen": return
        if self.battery.charging and time.time() - self.last_input > self.CHARGE_SCREEN_AFTER_S:
            self.push(ChargingScreen(self)); print("charging screen", flush=True)

    # screen stack
    def push(self, scr): self.stack.append(scr)
    def pop(self):
        if len(self.stack) > 1: self.stack.pop()
    def replace(self, scr): self.stack[-1] = scr
    def make_main(self): return self.map
    def make_card(self, hex): return CardScreen(self, hex)
    def make_admin(self):
        from .ui.admin import AdminScreen
        return AdminScreen(self)

    def _feed(self):
        if self.force_demo: return "demo"
        if not offline.on and self.net.ok: return "wifi"
        if self.local.present:
            self.local.refresh()
            if self.local.ok: return "antenna"
        # Receiver diagnostics must report an empty sky honestly.
        if offline.on: return "none"
        if not self.net.fails and time.monotonic() < self._startup_deadline:
            return "none"
        return "demo"

    def _ingest(self):
        mode = self._feed()
        if mode != self.mode:
            # Never display simulated, stale network and receiver positions together.
            self.fleet.by_hex.clear()
            self.map.selected = None
            self._feed_stamp = 0.0
            self.demo = DemoTraffic() if mode == "demo" else None
            self.mode = mode
        if mode == "demo":
            self.demo.update(self.fleet, self.map.world.labels["airports"])
        elif mode == "wifi" and self.net.stamp != self._feed_stamp:
            self._feed_stamp = self.net.stamp
            self.fleet.update(self.net.snapshot(), "net")
        elif mode == "antenna" and self.local.stamp != self._feed_stamp:
            self._feed_stamp = self.local.stamp
            self.fleet.update(self.offdb.enrich(self.local.snapshot()), "local")

    def antenna_only(self, on: bool):
        """Test the antenna: the app acts as if the internet has gone (see offline.py) and drops the feed's planes now
        rather than when they go stale, so the map shows only what readsb hears."""
        offline.on = on
        if on:
            with self.net.lock: self.net.latest, self.net.stamp = [], 0.0
        else:
            self.routes._failed.clear(); self.photos._failed.clear()     # lookups refused during the test: ask again now
        print(f"feed: {'antenna only (simulated offline)' if on else 'back on the feed'}", flush=True)

    def _screenshot_check(self):
        now = time.time()
        if now - self._shot_check < 1.0: return
        self._shot_check = now
        trig = Path(self.cfg.cache_dir) / "flightscope.shot"
        if trig.exists():
            out = trig.with_suffix(".png")
            pygame.image.save(self.screen, str(out)); trig.unlink()
            print(f"screenshot -> {out} ({type(self.stack[-1]).__name__}, depth {len(self.stack)})", flush=True)

    IDLE_AFTER_S, IDLE_FPS = 30.0, 10      # nobody touching: planes still glide, at half the frames (and CPU)

    def _fps(self):
        top = self.stack[-1]
        busy = time.time() - self.last_input < self.IDLE_AFTER_S or getattr(top, "_anim", None)
        return self.cfg.fps if busy else min(self.cfg.fps, self.IDLE_FPS)

    def run(self):
        while self.running:
            dt = self.clock.tick(self._fps()) / 1000.0
            for e in pygame.event.get():
                if e.type == pygame.QUIT: self.running = False
                elif e.type == pygame.KEYDOWN and e.key == pygame.K_q: self.running = False
                else:
                    if e.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEMOTION, pygame.MOUSEBUTTONUP, PINCH):
                        self.last_input = time.time()
                        if self.backlight and e.type == pygame.MOUSEBUTTONDOWN and self.backlight.touched():
                            self._swallow = True                       # this tap only woke the screen
                        elif self.backlight: self.backlight.last_touch = time.time()
                        if self._swallow:
                            if e.type == pygame.MOUSEBUTTONUP: self._swallow = False
                            continue
                    self.stack[-1].handle(e)
            if self.backlight:
                self._charging_check()
                top = self.stack[-1]
                self.backlight.allow_off = bool(self.touch and self.touch.ok) and not (isinstance(top, ChargingScreen) and top.keep_lit)
                self.backlight.tick()
            if self.sleeper and int(time.time()) % 2 == 0: self.sleeper.tick()
            self._ingest()
            self.stack[-1].update(dt)
            self.stack[-1].draw(self.screen)
            self.display.flip()
            self._screenshot_check()
            self._save_clock()
            if self.mode == "wifi" and int(time.time()) % 10 == 0: self.offdb.tick()
        self.net.stop(); self.gps.stop(); self.display.close(); pygame.quit()

def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="flightscope")
    ap.add_argument("--windowed", action="store_true", help="run in a window (desktop dev)")
    ap.add_argument("--demo", action="store_true", help="preview simulated aircraft even when online")
    ap.add_argument("--home", help="lat,lon override")
    ap.add_argument("--range", type=float, help="initial map width in nautical miles")
    ap.add_argument("--write-config", action="store_true", help="write an example config and exit")
    a = ap.parse_args(argv)
    if a.write_config: C.save_example(); print(C.CONFIG_PATH); return
    cfg = C.load()
    if a.windowed: cfg.windowed = True
    if a.home: cfg.home_lat, cfg.home_lon = map(float, a.home.split(","))
    if a.range: cfg.start_zoom_nm = a.range
    App(cfg, demo=a.demo).run()
