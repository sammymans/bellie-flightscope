"""Full-screen flight details. Tap anywhere to return to the chart."""
import math

import pygame

from . import theme as T
from .aircraft import (YELLOW, NAVY, WHITE, LIGHT, symbol, metric, route_strip,
                       altitude, speed, MI_PER_NM)
from .widgets import text, fit_text, vscale
from .. import names
from ..geo import compass, gc_nm


class CardScreen:
    def __init__(self, app, hex: str):
        self.app = app
        self.hex = hex
        self._down = False

    def handle(self, e):
        if e.type == pygame.KEYDOWN and e.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE):
            self.app.pop()
        elif e.type == pygame.MOUSEBUTTONDOWN:
            self._down = True
        elif e.type == pygame.MOUSEBUTTONUP and self._down:
            self.app.pop()
            self._down = False

    def update(self, dt):
        if self.hex not in self.app.fleet.by_hex:
            self.app.pop()

    @staticmethod
    def _progress(a, rt):
        """0 at the origin, 1 at the destination, by distance flown vs distance to go; None if we can't tell."""
        o, d = rt.origin, rt.dest
        if not (o and d and o.get("lat") is not None and d.get("lat") is not None and a.lat is not None): return None
        done, togo = gc_nm(o["lat"], o["lon"], a.lat, a.lon), gc_nm(a.lat, a.lon, d["lat"], d["lon"])
        return done / (done + togo) if done + togo > 1 else None

    def _portrait(self, s, a):
        r = pygame.Rect(20, 82, 290, 250)
        photo = None if "demo" in a.sources else self.app.photos.get(a.hex)
        if photo:
            s.blit(vscale(photo, r.w, r.h), r)
            credit = self.app.photos.credit(a.hex)
            if credit:
                pygame.draw.rect(s, NAVY, (r.x, r.bottom-24, r.w, 24))
                text(s, fit_text("Photo by " + credit, 12, r.w-16), 12, WHITE, (r.x+8, r.bottom-20))
            return
        pygame.draw.rect(s, NAVY, r, border_radius=14)
        x, y = r.center
        for radius in (58, 91):
            pygame.draw.circle(s, T.RULE_STRONG, (x, y), radius, 1)
        for deg in range(0, 360, 10):
            dx = math.sin(math.radians(deg))
            dy = -math.cos(math.radians(deg))
            if deg % 90 == 0:
                text(s, compass(deg), 14, LIGHT, (x+dx*106, y+dy*106), "center", bold=True)
            tick = 8 if deg % 30 == 0 else 4
            pygame.draw.line(s, LIGHT, (x+dx*91, y+dy*91), (x+dx*(91-tick), y+dy*(91-tick)))
        track = a.heading()
        if track is None:
            text(s, "Track unknown", 15, LIGHT, (x, y), "center", bold=True)
        else:
            icon = symbol(round(track), 88, YELLOW, names.kind(a) == "Helicopter")
            s.blit(icon, icon.get_rect(center=r.center))

    def draw(self, s):
        a = self.app.fleet.by_hex.get(self.hex)
        if a is None: return
        s.fill(T.GROUND)
        rt = self.app.map.route_for(a)
        pygame.draw.rect(s, T.RULE_STRONG if self._down else NAVY, (20, 16, 106, 48), border_radius=10)
        pygame.draw.lines(s, WHITE, False, [(46, 32), (38, 40), (46, 48)], 3)
        text(s, "Radar" if self.app.map.radar else "Map", 18, WHITE, (60, 40), "midleft", bold=True)
        text(s, fit_text(a.label, 32, 232, weight="black"), 32, YELLOW, (150, 40), "midleft", weight="black")
        carrier = fit_text(names.label_for(a, rt), 23, 380, weight="extrabold")
        text(s, carrier, 23, WHITE, (776, 40), "midright", weight="extrabold")
        self._portrait(s, a)
        pygame.draw.rect(s, NAVY, (324, 82, 456, 250), border_radius=14)
        kind = names.plane_type(a.type, a.desc) if a.type else names.kind(a)
        ident = a.reg or a.hex.upper()
        desc = fit_text(f"{kind}  ·  {ident}", 19, 422, bold=True)
        text(s, desc, 19, WHITE, (552, 116), "center", bold=True)
        pygame.draw.line(s, T.RULE_STRONG, (348, 149), (756, 149))
        if rt and (rt.origin or rt.dest):
            route_strip(s, rt, (552, 204), 378, self._progress(a, rt))
            times = "   ·   ".join(t for t in names.flight_times(a, rt) if t)
            text(s, fit_text(times, 15, 422, bold=True), 15, LIGHT, (552, 282), "center", bold=True)
        else:
            text(s, "Route unavailable", 20, WHITE, (552, 202), "center", bold=True)
            if a.lat is not None:
                text(s, f"{a.lat:.4f}°  {a.lon:.4f}°", 16, LIGHT, (552, 245), "center", bold=True)
        hdg = a.heading()
        fields = [("ALTITUDE", altitude(a)), ("GROUND SPEED", speed(a)),
                  ("TRACK", f"{round(hdg)%360:03}° {compass(hdg)}" if hdg is not None else "—"),
                  ("FROM HOME", f"{a.dst * MI_PER_NM:.1f} mi {compass(a.dir)}" if a.dst is not None else "—")]
        for i, (label, value) in enumerate(fields):
            x = 20 + i*193
            pygame.draw.rect(s, NAVY, (x, 348, 181, 112), border_radius=14)
            metric(s, x+90, 404, label, value)
