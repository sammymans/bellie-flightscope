"""On-demand satellite predictions, independent of the aircraft feed and receiver."""
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import threading
import time
from urllib.request import Request

import numpy as np

from .. import offline, safefile
from ..geo import compass

URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP={group}&FORMAT=tle"
# Curate by NORAD ID to avoid duplicates and keep a small touch display readable.
CATALOGS = {
    "stations": {25544: ("ISS", "Space station"), 48274: ("Tiangong", "Space station")},
    "science": {
        20580: ("Hubble", "Space telescope"),
        33053: ("Fermi", "Gamma-ray telescope"),
        29479: ("Hinode", "Solar observatory"),
        36508: ("CryoSat-2", "Polar ice"),
        40059: ("OCO-2", "Atmospheric carbon dioxide"),
    },
    "weather": {
        37849: ("Suomi NPP", "Weather"),
        43013: ("NOAA-20", "Weather"),
        54234: ("NOAA-21", "Weather"),
        41335: ("Sentinel-3A", "Oceans and land"),
        43437: ("Sentinel-3B", "Oceans and land"),
    },
}
OBJECTS = {key: info for group in CATALOGS.values() for key, info in group.items()}
REFRESH = 6 * 3600
MAX_AGE_DAYS = 7
MIN_ELEVATION = 10


@dataclass(frozen=True)
class Pass:
    rise: float
    direction: str
    peak: float
    end: float


@dataclass(frozen=True)
class Satellite:
    name: str
    mission: str
    height_km: float
    elevation: float
    azimuth: float
    # Current subpoint followed by the predicted ground track in 30-second steps.
    track: tuple
    upcoming: Pass | None


def parse(data, ts, now, catalog=OBJECTS):
    from skyfield.iokit import parse_tle_file

    sats = [s for s in parse_tle_file(BytesIO(data), ts=ts)
            if s.model.satnum in catalog and abs(now - s.epoch) <= MAX_AGE_DAYS]
    if not sats:
        raise ValueError("No recent satellite orbits")
    return sorted(sats, key=lambda sat: sat.model.satnum)


def next_pass(sat, observer, now):
    # Start 20 minutes back to include a pass already underway.
    times, events = sat.find_events(observer, now - 20/1440, now + 2,
                                    altitude_degrees=MIN_ELEVATION)
    for i in range(len(events) - 2):
        if tuple(events[i:i+3]) != (0, 1, 2) or times[i+2] - now <= 0:
            continue
        start, peak, end = times[i:i+3]
        _, az, _ = (sat - observer).at(start).altaz()
        alt, _, _ = (sat - observer).at(peak).altaz()
        return Pass(start.utc_datetime().timestamp(), compass(az.degrees), alt.degrees,
                    end.utc_datetime().timestamp())
    return None


def predict(sat, observer, now, upcoming):
    from skyfield.api import wgs84

    positions = wgs84.geographic_position_of(sat.at(now + np.arange(91) * (30 / 86400)))
    track = tuple(zip(positions.latitude.degrees, positions.longitude.degrees))
    alt, az, _ = (sat - observer).at(now).altaz()
    return Satellite(*OBJECTS[sat.model.satnum], positions.elevation.km[0],
                     alt.degrees, az.degrees, track, upcoming)


class Orbits:
    """Do all I/O and orbit propagation off the render thread, only while Space is open."""
    def __init__(self, cfg):
        self.cfg = cfg
        self.cache = Path(cfg.cache_dir)
        self.satellites = ()
        self.status = "Loading orbits…"
        self._busy = False
        self._next = 0
        self._refresh = {}
        self._sats = {}
        self.ts = None
        self._observer = None
        self._passes = {}

    def update(self, home):
        if not self._busy and time.monotonic() >= self._next:
            self._busy = True
            threading.Thread(target=self._run, args=(home,), name="space", daemon=True).start()

    def _load(self, group, ts, now):
        path = self.cache / f"{group}.tle"
        cached = []
        try:
            cached = parse(path.read_bytes(), ts, now, CATALOGS[group])
            age = time.time() - path.stat().st_mtime
            if 0 <= age < REFRESH:
                return cached, REFRESH - age
        except (OSError, ValueError):
            pass
        try:
            req = Request(URL.format(group=group), headers={"User-Agent": self.cfg.user_agent})
            with offline.urlopen(req, timeout=10) as response:
                data = response.read(200_000)
            sats = parse(data, ts, now, CATALOGS[group])
        except (OSError, ValueError):
            if cached:
                return cached, 900
            raise
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            safefile.write_text(path, data.decode("ascii"))
        except (OSError, UnicodeError) as e:
            print(f"orbit cache: {e}", flush=True)
        return sats, REFRESH

    def _refresh_group(self, group, now):
        if time.monotonic() < self._refresh.get(group, 0):
            return
        try:
            sats, retry = self._load(group, self.ts, now)
        except (OSError, ValueError) as e:
            # A failed catalog must not hide objects from the other feeds.
            print(f"orbits ({group}): {e}", flush=True)
            self._refresh[group] = time.monotonic() + 60
            return
        self._sats[group] = sats
        self._refresh[group] = time.monotonic() + retry
        for sat in sats:
            self._passes.pop(sat.model.satnum, None)

    def _run(self, home):
        delay = 2
        try:
            from skyfield.api import load, wgs84
            if self.ts is None:
                self.ts = load.timescale(builtin=True)
            if self._observer != home:
                self._observer = home
                self._passes.clear()
            site = wgs84.latlon(*home)
            results = []
            for group in CATALOGS:
                self._refresh_group(group, self.ts.now())
                now = self.ts.now()
                for sat in self._sats.get(group, ()):
                    if abs(now - sat.epoch) > MAX_AGE_DAYS:
                        continue
                    key = sat.model.satnum
                    event = self._passes.get(key)
                    if key not in self._passes or (event and event.end <= time.time()):
                        event = self._passes[key] = next_pass(sat, site, now)
                    results.append(predict(sat, site, now, event))
                if not self.satellites and results:
                    self.satellites = tuple(results)
            self.satellites = tuple(results)
            self.status = "" if results else "Connect to Wi-Fi for current satellite orbits"
        except ImportError:
            self.status = "Install Skyfield to enable satellite tracking"
            delay = 60
        except Exception as e:
            print(f"orbits: {e}", flush=True)
            self.satellites = ()
            self.status = "Could not calculate satellite positions"
            delay = 60
        finally:
            self._next = time.monotonic() + delay
            self._busy = False
