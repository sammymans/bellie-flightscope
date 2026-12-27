"""Satellite positions, one selected ground track and the next pass from home."""
from functools import lru_cache
import math
import time

import pygame

from . import theme as T
from .aircraft import LIGHT, WHITE, YELLOW, NAVY
from .widgets import text
from ..geo import compass
from ..sources.orbits import MIN_ELEVATION

CYAN = (92, 222, 246)
VIEW = pygame.Rect(0, 0, 800, 363)
EARTH = VIEW.inflate(0, -28)
BACK = pygame.Rect(0, VIEW.bottom, 78, 480 - VIEW.bottom)


@lru_cache(maxsize=12)
def satellite(color=WHITE, size=30):
    """A tilted satellite with twin solar arrays, bus and antenna."""
    s = pygame.Surface((144, 144), pygame.SRCALPHA)
    pygame.draw.line(s, NAVY, (13, 72), (131, 72), 16)
    pygame.draw.line(s, color, (13, 72), (131, 72), 8)
    for x in (9, 102):
        pygame.draw.rect(s, NAVY, (x-3, 46, 39, 52), border_radius=5)
        pygame.draw.rect(s, color, (x, 49, 33, 46), border_radius=3)
        pygame.draw.line(s, NAVY, (x+16, 49), (x+16, 95), 3)
        pygame.draw.line(s, NAVY, (x, 72), (x+33, 72), 3)
    pygame.draw.rect(s, NAVY, (51, 39, 42, 66), border_radius=7)
    pygame.draw.rect(s, color, (55, 44, 34, 56), border_radius=5)
    pygame.draw.circle(s, color, (72, 22), 18, draw_bottom_left=True, draw_bottom_right=True)
    pygame.draw.circle(s, color, (72, 13), 5)
    pygame.draw.line(s, color, (72, 35), (72, 47), 6)
    return pygame.transform.smoothscale(pygame.transform.rotate(s, -35), (size+10, size+10))


class SpaceScreen:
    def __init__(self, app, orbits, radar):
        self.app = app
        self.orbits = orbits
        self.back = "Radar" if radar else "Map"
        self.home = (app.cfg.home_lat, app.cfg.home_lon)
        self._base = None
        self._ready = False
        self.focus = "ISS"
        self.hits = []
        self._down = None
        self.update(0)

    def _cycle(self, step):
        names = [sat.name for sat in self.orbits.satellites]
        if names:
            index = names.index(self.focus) if self.focus in names else 0
            self.focus = names[(index + step) % len(names)]

    def handle(self, e):
        if e.type == pygame.KEYDOWN:
            if e.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE, pygame.K_s):
                self.app.pop()
            elif e.key in (pygame.K_LEFT, pygame.K_RIGHT):
                self._cycle(1 if e.key == pygame.K_RIGHT else -1)
        elif e.type == pygame.MOUSEBUTTONDOWN:
            self._down = e.pos
        elif e.type == pygame.MOUSEBUTTONUP and self._down:
            start, self._down = self._down, None
            dx, dy = e.pos[0] - start[0], e.pos[1] - start[1]
            if abs(dx) > max(40, abs(dy)):
                self._cycle(1 if dx < 0 else -1)
            elif BACK.collidepoint(start):
                self.app.pop()
            elif start[1] >= VIEW.bottom:
                self._cycle(1)
            elif self.hits:
                # Use the closest actual subpoint, even when two icons touch.
                name, point = min(self.hits, key=lambda hit: math.dist(start, hit[1]))
                if math.dist(point, start) <= 26:
                    self.focus = name

    def update(self, dt):
        self.orbits.update(self.home)

    @staticmethod
    def _xy(lat, lon):
        return round(400 + lon * EARTH.w/360), round(EARTH.centery - lat * EARTH.h/180)

    def _world(self):
        world = self.app.map.world
        if self._base is None or world.ready != self._ready:
            self._ready = world.ready
            ocean = (7, 20, 35)
            self._base = pygame.Surface(VIEW.size)
            self._base.fill(ocean)
            if world.ready:
                # Keep polar orbits on screen, using the same projection as _xy.
                earth = pygame.Surface((800, 400))
                earth.fill(ocean)
                for layer, color in [("land", (38, 66, 85)), ("lakes", ocean),
                                     ("coast", (60, 93, 111))]:
                    world.draw(earth, layer, "c", (0, 0), (400, 200),
                               800/360/60, color, lines=layer == "coast")
                self._base.blit(pygame.transform.smoothscale(earth, EARTH.size), EARTH)
            for deg in range(-180, 180, 30):
                x, y = self._xy(deg, deg)
                pygame.draw.line(self._base, (24, 48, 65), (x, 0), (x, VIEW.h))
                pygame.draw.line(self._base, (24, 48, 65), (0, y), (800, y))
        return self._base

    def draw(self, s):
        s.fill(NAVY)
        s.blit(self._world(), VIEW)
        s.set_clip(VIEW)
        x, y = self._xy(*self.home)
        pygame.draw.circle(s, WHITE, (x, y), 6)
        pygame.draw.circle(s, (38, 137, 253), (x, y), 4)
        text(s, "HOME", 12, WHITE, (x, y+8), "midtop", weight="black")

        self.hits = []
        sats = self.orbits.satellites
        if sats:
            current = next((a for a in sats if a.name == self.focus), sats[0])
            self.focus = current.name
            points = [self._xy(*p) for p in current.track]
            for i, (a, b) in enumerate(zip(points, points[1:])):
                if abs(b[0]-a[0]) < 400 and i % 3 != 2:
                    pygame.draw.aaline(s, YELLOW, a, b)

            for sat in sorted(sats, key=lambda item: item is current):
                x, y = self._xy(*sat.track[0])
                # Draw the other half of an icon as it wraps at the date line.
                icon = satellite(YELLOW, 38) if sat is current else satellite(CYAN, 26)
                for px in (x, x+800 if x < 400 else x-800):
                    if -24 <= px <= 824:
                        self.hits.append((sat.name, (px, y)))
                        s.blit(icon, icon.get_rect(center=(px, y)))
            self._draw_name(s, current.name, points[0])
        s.set_clip(None)
        x, y = BACK.center
        pygame.draw.lines(s, WHITE, False, [(x+4, y-22), (x-5, y-13), (x+4, y-4)], 3)
        text(s, self.back, 15, LIGHT, (x, y+13), "center", bold=True)
        pygame.draw.line(s, T.RULE_STRONG, (BACK.right, y-34), (BACK.right, y+34))
        if sats:
            self._details(s, current, sats)
        else:
            text(s, self.orbits.status, 19, WHITE, (400, 420), "center", bold=True)

    def _draw_name(self, s, name, point):
        x, y = point
        label = T.font(15, weight="black").render(name, True, YELLOW)
        occupied = [pygame.Rect(px-14, py-14, 28, 28) for _, (px, py) in self.hits]
        for anchor, pos in (("midleft", (x+24, y)), ("midright", (x-24, y)),
                            ("midtop", (x, y+22)), ("midbottom", (x, y-22))):
            r = label.get_rect(**{anchor: pos}).inflate(12, 4)
            if VIEW.contains(r) and r.collidelist(occupied) < 0:
                pygame.draw.rect(s, NAVY, r, border_radius=5)
                s.blit(label, label.get_rect(center=r.center))
                break

    def _details(self, s, sat, sats):
        text(s, sat.name, 25, YELLOW, (100, 378), weight="black")
        text(s, f"{sat.mission}  ·  {sat.height_km:.0f} km", 15, LIGHT, (100, 415), bold=True)

        event = sat.upcoming
        detail = ""
        if sat.elevation >= MIN_ELEVATION:
            status = f"Above home  ·  {compass(sat.azimuth)}  {sat.elevation:.0f}° up"
        elif event:
            mins = max(0, round((event.rise - time.time())/60))
            wait = f"{mins//60}h {mins%60:02}m" if mins >= 60 else f"{mins} min" if mins else "< 1 min"
            status = f"Next pass in {wait}  ·  from {event.direction}"
        else:
            status = "No pass in the next 48 hours"
        if event:
            start = time.strftime("%a %I:%M %p %Z", time.localtime(event.rise))
            detail = f"{start}  ·  Peak {event.peak:.0f}°"
        text(s, status, 20, WHITE, (770, 382), "topright", weight="extrabold")
        text(s, detail, 15, LIGHT, (770, 415), "topright", bold=True)
        for i, obj in enumerate(sats):
            point = (round(400 + (i-(len(sats)-1)/2)*14), 458)
            pygame.draw.circle(s, YELLOW if obj is sat else T.RULE_STRONG, point, 4)
        text(s, "CelesTrak  ·  45 min track", 13, LIGHT, (100, 458), "midleft", bold=True)
        text(s, f"Predicted passes above {MIN_ELEVATION}°", 13, LIGHT, (770, 458), "midright", bold=True)
