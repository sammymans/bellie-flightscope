"""Alternate phosphor-style rendering of the same chart and aircraft positions."""
import math
import time

import numpy as np
import pygame

from .widgets import text

BG = (2, 11, 9)
PANEL = (5, 27, 20)
GRID = (17, 80, 51)
GREEN = (77, 243, 142)
PALE = (202, 255, 216)
DIM = (102, 178, 137)
CENTER = (400, 240)
RADIUS = 196


def polar(angle, radius):
    a = math.radians(angle)
    return round(400 + radius * math.sin(a)), round(240 - radius * math.cos(a))


def sweep():
    """A single additive surface, rotated for each frame. No per-frame pixel loops."""
    x, y = np.mgrid[-RADIUS:RADIUS, -RADIUS:RADIUS]
    angle = np.degrees(np.arctan2(-x, -y)) % 360
    level = np.maximum(0, 1 - angle / 82)**2
    level[x*x + y*y > RADIUS**2] = 0
    return pygame.surfarray.make_surface((level[:, :, None] * [13, 145, 58]).astype("uint8"))


def radar_icon(s, center, color):
    x, y = center
    pygame.draw.circle(s, color, center, 12, 2)
    pygame.draw.circle(s, color, center, 7, 1)
    pygame.draw.line(s, color, center, (x+10, y-10), 2)
    pygame.draw.circle(s, color, (x-4, y+4), 2)
    pygame.draw.circle(s, color, (x+5, y-5), 2)


class Radar:
    def __init__(self):
        self._key = None
        self._sweep = sweep()

    @staticmethod
    def contains(x, y):
        return (x-400)**2 + (y-240)**2 <= (RADIUS-6)**2

    def _dial(self, chart):
        """Derive a dot matrix of land and water from the actual projected chart."""
        dial = pygame.Surface((800, 480))
        dial.fill(BG)
        pygame.draw.circle(dial, (3, 31, 21), CENTER, RADIUS)
        # Quantize to 4-pixel cells for a CRT-like chart texture.
        terrain = pygame.surfarray.array3d(pygame.transform.scale(chart, (200, 120)))
        x, y = np.mgrid[:200, :120]
        land = ((x-100)**2 + (y-60)**2 < (RADIUS/4)**2) & (terrain[:, :, 1] >= terrain[:, :, 2])
        pixels = pygame.surfarray.pixels3d(dial)
        for dx in (0, 1, 2):
            for dy in (0, 1, 2):
                pixels[dx::4, dy::4][land] = (8, 106, 48) if dx == dy == 1 else (5, 74, 34)
        del pixels
        for offset in range(-192, 193, 24):
            span = round(math.sqrt(RADIUS**2 - offset**2))
            ink = GRID if offset else (37, 135, 78)
            pygame.draw.line(dial, ink, (400+offset, 240-span), (400+offset, 240+span))
            pygame.draw.line(dial, ink, (400-span, 240+offset), (400+span, 240+offset))
        for i in range(1, 5):
            pygame.draw.circle(dial, GREEN if i == 4 else (35, 143, 82), CENTER, RADIUS*i//4, 1)
        for a in range(0, 360, 2):
            major = a % 30 == 0
            length = 12 if major else 8 if a % 10 == 0 else 5
            pygame.draw.line(dial, GREEN if major else DIM, polar(a, RADIUS+2), polar(a, RADIUS+length))
            if major:
                label = {0: "N", 90: "E", 180: "S", 270: "W"}.get(a, f"{a:03}")
                text(dial, label, 17 if len(label) == 1 else 14, GREEN, polar(a, RADIUS+26),
                     "center", weight="extrabold")
        return dial

    def draw(self, s, key):
        if key != self._key:
            self._base = self._dial(s)
            self._key = key
        s.blit(self._base, (0, 0))
        angle = (time.monotonic() * 45) % 360
        beam = pygame.transform.rotate(self._sweep, -angle)
        s.blit(beam, beam.get_rect(center=CENTER), special_flags=pygame.BLEND_RGB_ADD)
        pygame.draw.line(s, GREEN, CENTER, polar(angle, RADIUS), 2)
        pygame.draw.aaline(s, PALE, CENTER, polar(angle, RADIUS))
        pygame.draw.circle(s, PALE, CENTER, 3)
