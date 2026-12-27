"""Local example flights. IDs intentionally fall outside the ICAO hex namespace."""
import math
import time

from ..geo import gc_nm
from ..routes import Route

# East/north of home (NM), course, knots, feet, ft/min, model, callsign, registration, route.
# Fictional pairings. Light aircraft use their registration as the callsign.
TRACKS = (
    (  6,  -6,  67, 245,  4800,  1800, "B738", "UAL1482", "N37286", "SFO", "ORD", "United"),
    ( -9,  10, 348, 330, 12500,  1500, "B739", "ASA537",  "N483AS", "SFO", "SEA", "Alaska"),
    ( 20,  17, 210, 230,  7600, -1100, "A320", "DAL1263", "N364NW", "SLC", "OAK", "Delta"),
    (-16,  -8, 253, 315, 10800,  1600, "B789", "UAL1175", "N27964", "SFO", "HNL", "United"),
    (  1,  19, 165, 425, 35000,     0, "B739", "ASA814",  "N297AK", "PDX", "LAX", "Alaska"),
    ( -5,  -1, 142, 108,  2500,     0, "C172", "",        "N725KT", "STS", "SQL", None),
    ( 20, -15, 115, 235,  7700,  1500, "B737", "SWA2381", "N763SW", "OAK", "LAS", "Southwest"),
    (-32,  14, 123, 295, 12500, -1500, "B772", "UAL396",  "N216UA", "HNL", "SFO", "United"),
    ( 33,   1, 250, 260, 10800, -1400, "A20N", "FFT1729", "N347FR", "DEN", "SFO", "Frontier"),
    ( 14,  -1, 322, 112,  4500,     0, "C172", "",        "N418BP", "SJC", "STS", None),
    ( 16, -24, 314, 195,  6500, -1000, "A319", "UAL2057", "N842UA", "SAN", "SFO", "United"),
    ( 29,  12,  81, 390, 18300,  1300, "A321", "JBU648",  "N964JT", "SFO", "JFK", "JetBlue"),
)


class DemoTraffic:
    def __init__(self):
        self.home = None
        self.routes = {}
        self._start = 0.0
        self._tick = -1

    def update(self, fleet, airports):
        # Let the normal map interpolation move the icons between one-second fixes.
        now = time.monotonic()
        if self.home != fleet.home or now - self._start >= 300:
            self.home = fleet.home
            self._start = now
            self._tick = -1
            self.routes.clear()
            fleet.by_hex.clear()  # never draw a trail across the loop boundary
        tick = int(now - self._start)
        if tick == self._tick:
            return
        self._tick = tick
        lat, lon = self.home
        if not self.routes and airports and gc_nm(lat, lon, 37.78, -122.39) < 50:
            # Reuse the bundled airport labels. Outside the Bay, show course and distance.
            by_code = {a["iata"]: a for a in airports if a.get("iata")}
            for i, (*_, origin, dest, carrier) in enumerate(TRACKS, 1):
                if origin in by_code and dest in by_code:
                    self.routes[f"sim{i:03}"] = Route(by_code[origin], by_code[dest], carrier)

        rows = []
        for i, (east, north, course, speed, alt, rate, model, flight, reg, *_) in enumerate(TRACKS, 1):
            distance = speed * tick / 3600
            x = east + distance * math.sin(math.radians(course))
            y = north + distance * math.cos(math.radians(course))
            altitude = 25 * round((alt + rate * tick / 60) / 25)
            rows.append(dict(hex=f"sim{i:03}", flight=flight, r=reg, t=model,
                             lat=lat + y/60, lon=lon + x/(60 * math.cos(math.radians(lat))),
                             track=course, gs=speed, alt_baro=altitude, baro_rate=rate))
        fleet.update(rows, "demo")
