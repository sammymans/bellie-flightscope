"""Shared text, setup controls and flight photo sizing."""
from __future__ import annotations

import pygame

from . import theme as T


def text(surf, s: str, size: int, color, pos=(0, 0), anchor="topleft", bold=False, weight=None) -> pygame.Rect:
    img = T.font(size, bold, weight).render(s, True, color)
    r = img.get_rect(**{anchor: pos})
    surf.blit(img, r)
    return r


def fit_text(s: str, size: int, max_w: int, bold=False, weight=None) -> str:
    f = T.font(size, bold, weight)
    if f.size(s)[0] <= max_w: return s
    while s and f.size(s + "…")[0] > max_w: s = s[:-1]
    return s + "…"


def draw_icon(s, kind, center, color):
    x, y = center
    if kind == "back":
        pygame.draw.polygon(s, color, [(x - 8, y), (x + 5, y - 9), (x + 5, y + 9)])
    elif kind == "tick":
        pygame.draw.lines(s, color, False, [(x - 9, y), (x - 3, y + 6), (x + 9, y - 7)], 4)
    elif kind == "eye":
        pygame.draw.ellipse(s, color, (x - 10, y - 6, 20, 12), 2)
        pygame.draw.circle(s, color, (x, y), 3)


class Pill:
    """Touch button shared by the settings tabs and keyboard."""

    def __init__(self, rect, label, fill=T.PAPER, color=T.INK, size=18, icon=None):
        self.rect = pygame.Rect(rect)
        self.label, self.fill, self.color = label, fill, color
        self.size, self.icon = size, icon
        self.pressed = False

    def hit(self, pos):
        return self.rect.inflate(10, 10).collidepoint(pos)

    def draw(self, s, fill=None, color=None):
        r = self.rect.move(0, 3) if self.pressed else self.rect
        radius = r.h // 2
        fill, color = fill or self.fill, color or self.color
        if not self.pressed:
            pygame.draw.rect(s, T.SHADOW, r.move(0, 4), border_radius=radius)
        pygame.draw.rect(s, fill, r, border_radius=radius)
        if fill == T.PAPER:
            pygame.draw.rect(s, T.OUTLINE, r, 3, border_radius=radius)
        if self.icon:
            f = T.font(self.size, weight="extrabold")
            ix = r.centerx - (f.size(self.label)[0] + 26) // 2 + 8
            draw_icon(s, self.icon, (ix, r.centery), color)
            s.blit(f.render(self.label, True, color), (ix + 18, r.centery - f.get_height() // 2))
        else:
            text(s, self.label, self.size, color, r.center, "center", weight="extrabold")


_SCALED: dict[tuple, tuple] = {}
def vscale(surf: pygame.Surface, w: int, h: int) -> pygame.Surface:
    """Scale to cover w×h, centre-cropped. Cached: smoothscale is far too slow to redo every frame on the Pi."""
    key = (id(surf), w, h); hit = _SCALED.get(key)
    if hit and hit[0] is surf: return hit[1]
    out = _vscale(surf, w, h)
    if len(_SCALED) >= 48: _SCALED.pop(next(iter(_SCALED)))
    _SCALED[key] = (surf, out)
    return out

def _vscale(surf, w, h):
    sw, sh = surf.get_size()
    k = max(w / sw, h / sh)
    s = pygame.transform.smoothscale(surf, (int(sw * k) + 1, int(sh * k) + 1))
    out = pygame.Surface((w, h))
    out.blit(s, ((w - s.get_width()) // 2, (h - s.get_height()) // 2))
    return out
