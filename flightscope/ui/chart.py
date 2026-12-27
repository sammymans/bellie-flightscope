"""Offline Bay Area relief, pre-projected by tools/build_bay.py."""
import json
import math

import numpy as np
import pygame

from ..world import DATA


class BayChart:
    def __init__(self):
        self.image = None
        try:
            self.meta = json.loads((DATA / "bay.json").read_text())
            self.image = pygame.image.load(str(DATA / "bay.jpg"))
        except (OSError, ValueError, pygame.error) as exc:
            print(f"Bay chart unavailable, using world map: {exc}", flush=True)

    def contains(self, p):
        m = self.meta
        return (m["south"] <= p["lat"] <= m["north"] and
                m["west"] <= p["lon"] <= m["east"])

    def draw(self, layer, to_px, zoom):
        """Scale only the visible crop, even when zoomed right in over an airport."""
        if self.image is None or zoom > 350:
            return False
        m = self.meta
        x, y = to_px(m["north"], m["west"])
        right, bottom = to_px(m["south"], m["east"])
        if x >= layer.get_width() or y >= layer.get_height() or right <= max(0, x) or bottom <= 0:
            return False
        w, h = self.image.get_size()
        sx, sy = (right - x) / w, (bottom - y) / h
        left = max(0, math.floor(-x / sx))
        top = max(0, math.floor(-y / sy))
        end_x = min(w, math.ceil((layer.get_width() - x) / sx))
        end_y = min(h, math.ceil((layer.get_height() - y) / sy))
        crop = self.image.subsurface((left, top, end_x - left, end_y - top))
        pos = round(x + left * sx), round(y + top * sy)
        size = round(x + end_x * sx) - pos[0], round(y + end_y * sy) - pos[1]
        if min(size) < 1:
            return False
        tile = pygame.transform.smoothscale(crop, size)

        # Fade the outer 4% into the worldwide vector map instead of showing a hard seam.
        if left < .04*w or top < .04*h or end_x > .96*w or end_y > .96*h:
            def ramp(start, end, total, count):
                t = np.linspace(start / total, end / total, count)
                return np.clip(np.minimum(t, 1 - t) * (255 / .04), 0, 255).astype('uint8')

            tile = tile.convert_alpha()
            alpha = pygame.surfarray.pixels_alpha(tile)
            alpha[:] = np.minimum(ramp(left, end_x, w, size[0])[:, None],
                                  ramp(top, end_y, h, size[1])[None, :])
            del alpha
        layer.blit(tile, pos)
        return True
