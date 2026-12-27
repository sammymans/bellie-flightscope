"""Heading-up aircraft icons shared by the chart and flight panels."""
from functools import lru_cache
import math

import pygame

from . import theme as T
from .widgets import text, fit_text
from .. import names

YELLOW = (255, 226, 17)
AMBER = (255, 174, 45)
SELECTED = (255, 121, 37)
NAVY = (17, 29, 43)
WHITE = (249, 251, 255)
LIGHT = (173, 192, 210)
MI_PER_NM = 1.15078

# Half outlines in nose-up coordinates. Small nacelles, swept wings and stabilisers.
_JET = [(0, -16), (1, -15.5), (1.85, -13.5), (2, -11), (2, -5),
        (5.3, -3), (5.3, -4.2), (7, -4.2), (7.1, -1.9),
        (15, 3.4), (15.3, 5.5), (11, 4.5), (2, 2.4),
        (1.5, 10), (5.4, 12.8), (5.6, 14.6), (1, 13.9), (0, 15.6)]
_HELI = [(0, -12), (2, -11), (4, -8), (4, -2), (1.5, 3),
         (1, 11), (4, 11), (4, 13), (1, 13), (0, 16)]


@lru_cache(maxsize=640)
def symbol(degrees, size, color, helicopter=False, subdued=False):
    """Draw at 4x for smooth edges. Callers round the track to share cached surfaces."""
    side = size + 10
    s = pygame.Surface((side * 4, side * 4), pygame.SRCALPHA)
    c = 2 * side
    angle = math.radians(degrees)
    dx, dy = math.cos(angle) * size / 8, math.sin(angle) * size / 8

    def xy(x, y):
        return round(c + x*dx - y*dy), round(c + x*dy + y*dx)

    half = _HELI if helicopter else _JET
    poly = [xy(x, y) for x, y in half] + [xy(-x, y) for x, y in half[-2:0:-1]]
    for offset, ink, width in [(5, (0, 0, 0, 105), 6), (0, NAVY, 4)]:
        pts = [(x + offset // 2, y + offset) for x, y in poly]
        pygame.draw.polygon(s, ink, pts)
        pygame.draw.lines(s, ink, True, pts, width * 2)
        for p in pts:
            pygame.draw.circle(s, ink, p, width)
    pygame.draw.polygon(s, color, poly)
    if helicopter:
        for ink, width in [(NAVY, 12), (color, 6)]:
            for sign in (-1, 1):
                pygame.draw.line(s, ink, xy(-9, -5 + sign*9), xy(9, -5 - sign*9), width)
    icon = pygame.transform.smoothscale(s, (side, side))
    if subdued:
        icon.set_alpha(142)
    return icon


def airport_name(ap):
    return (ap.get("iata") or ap.get("icao") or "—") if ap else "—"


def route_strip(s, rt, center, width, progress=None):
    """City names take priority on the small display. Codes disambiguate airports."""
    x, y = center
    city_width = (width - 26) // 2
    offset = (width - city_width) // 2
    cities = [names.place(ap) if ap else "Unknown" for ap in (rt.origin, rt.dest)]
    size = 22
    while size > 16 and any(T.font(size, weight="black").size(c)[0] > city_width for c in cities):
        size -= 1
    for cx, city, ap in zip((x-offset, x+offset), cities, (rt.origin, rt.dest)):
        text(s, fit_text(city, size, city_width, weight="black"), size, WHITE,
             (cx, y-12), "center", weight="black")
        text(s, airport_name(ap), 16, LIGHT, (cx, y+15), "center", weight="extrabold")

    # The plane points from departure to destination. Only the expanded view
    # shows an estimate of progress, based on distances to the two airports.
    span = offset - 40
    px, py = x, y+15
    if progress is not None:
        px = x - span + round(2*span * progress)
        pygame.draw.line(s, YELLOW, (x-span, py), (px, py), 2)
    for xx in range(x-span, x+span+1, 8):
        if abs(xx-px) >= 15 and (progress is None or xx > px):
            pygame.draw.circle(s, LIGHT, (xx, py), 2)
    icon = symbol(90, 23, YELLOW)
    s.blit(icon, icon.get_rect(center=(px, py)))


def direction_summary(a):
    """Describe the measured track when there is no published destination."""
    if a.on_ground:
        return "On the ground"
    heading = a.heading()
    if heading is None:
        return "Route unavailable"
    directions = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")
    return "Flying " + directions[int((heading+22.5) // 45) % 8]


def distance_from_home(a):
    if a.dst is None:
        return "Route unavailable"
    miles = a.dst * MI_PER_NM
    return f"{miles:.1f} mi from home" if miles >= .1 else "Over home"


def metric(s, x, y, label, value):
    text(s, label, 12, LIGHT, (x, y - 13), "center", weight="extrabold")
    text(s, value, 19, WHITE, (x, y + 10), "center", weight="extrabold")


def altitude(a):
    return "Ground" if a.on_ground else f"{a.alt:,} ft" if a.alt is not None else "—"


def speed(a):
    return f"{a.gs * MI_PER_NM:.0f} mph" if a.gs is not None else "—"
