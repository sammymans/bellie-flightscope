"""What's in the sky right now. Every kind the feed can be — helicopter, jet, glider, the rest —
is on the key, and tapping one shows just those on this list and back on the map."""
from __future__ import annotations
import math, time
import pygame
from . import theme as T
from .widgets import text, fit_text
from .kid import Pill, draw_craft, draw_icon, PAPER, INK, INK_SOFT, CHIP, OUTLINE, ORANGE, BLUE, RED
from .. import names

W, H = 800, 480
ROW_H = 58

class ListScreen:
    def __init__(self, app):
        self.app = app
        self.back = Pill((14, 14, 130, 50), "Map", size=19, icon="back")
        self.scroll = 0.0; self._down = None; self._moved = 0; self._last = 0
        self._chips: list[tuple[pygame.Rect, str | None]] = []
        self._rows: list[tuple[pygame.Rect, object]] = []
        self._list_top = 210

    def _counts(self) -> dict[str, int]:
        c = {k: 0 for k in names.CLASSES}
        for a in self.app.fleet.positioned():
            k = names.vehicle_class(a)
            c[k] = c.get(k, 0) + 1
        return c

    def _shown(self):
        m = self.app.map
        rows = [a for a in self.app.fleet.by_distance() if m.accepts(a)]
        return rows

    def _layout(self):
        """Kind chips, every class, whether or not one is overhead. All is the first chip."""
        font = T.font(15, weight="extrabold")
        counts = self._counts()
        items = [("All", None, sum(counts.values()))] + [(k, k, counts.get(k, 0)) for k in names.CLASSES]
        x, y, rects = 16, 104, []
        for label, key, n in items:
            shown = f"{label}  {n}"
            tw = font.size(shown)[0]
            iw = 0 if key is None else 26
            w = max(64, tw + 20 + iw)
            if x + w > W - 16:
                x, y = 16, y + 44
            r = pygame.Rect(x, y, w, 40)
            rects.append((r, key))
            x += w + 8
        self._chips = rects
        self._list_top = y + 40 + 28
        return counts

    def handle(self, e):
        if e.type == pygame.KEYDOWN and e.key in (pygame.K_ESCAPE, pygame.K_BACKSPACE): return self.app.pop()
        if e.type == pygame.MOUSEBUTTONDOWN:
            self._down = e.pos; self._last = e.pos[1]; self._moved = 0
            self.back.pressed = self.back.hit(e.pos)
        elif e.type == pygame.MOUSEMOTION and self._down is not None:
            if self._down[1] >= self._list_top:
                dy = e.pos[1] - self._last; self._last = e.pos[1]; self._moved += abs(dy)
                self.scroll = max(0, self.scroll - dy)
        elif e.type == pygame.MOUSEBUTTONUP and self._down is not None:
            self.back.pressed = False
            p = e.pos; self._down = None
            if self._moved >= 12: return
            if self.back.hit(p): return self.app.pop()
            for r, key in self._chips:
                if r.collidepoint(p):
                    if key is None or key == self.app.map.kind_filter: self.app.map.kind_filter = None
                    else: self.app.map.kind_filter = key
                    self.scroll = 0
                    return
            for r, a in self._rows:
                if r.collidepoint(p): return self._open(a)

    def _open(self, a):
        m = self.app.map
        m.selected = a.hex; m.follow = False
        if a.lat is not None: m.glide_to([a.lat, a.lon], min(m.zoom, 80))
        self.app.pop()

    def update(self, dt):
        self._layout()
        rows = len(self._shown())
        self.scroll = min(self.scroll, max(0, rows * ROW_H - (H - self._list_top) + 8))

    def _empty(self, s, area):
        filt = self.app.map.kind_filter
        if self.app.mode == "none" and filt is None:
            title, sub, col = "No signal", "We'll keep looking", RED
        elif filt:
            title, sub, col = f"No {names.plural(filt)} up", "Tap a kind above", INK
        else:
            title, sub, col = "Looking for flyers", "They'll show up here", BLUE
        cx, cy = area.center
        if filt is None:                                                      # radar: same idea as the map banner
            pygame.draw.circle(s, (215, 230, 246), (cx, cy - 48), 22); pygame.draw.circle(s, col, (cx, cy - 48), 22, 2)
            ang = time.time() * 3.0
            pygame.draw.line(s, col, (cx, cy - 48), (cx + 20 * math.cos(ang), cy - 48 + 20 * math.sin(ang)), 3)
        else:
            draw_craft(s, filt, cx, cy - 48, -30, 1.3, ORANGE)
        text(s, title, 26, col, (cx, cy + 4), "center", weight="black")
        text(s, sub, 16, INK_SOFT, (cx, cy + 36), "center", weight="bold")

    def draw(self, s):
        s.fill(PAPER)
        counts = self._layout()
        pygame.draw.rect(s, PAPER, (0, 0, W, 76))
        self.back.draw(s)
        n = sum(counts.values())
        text(s, "In the sky", 28, INK, (166, 39), "midleft", weight="black")
        text(s, f"{n} up", 18, ORANGE, (W - 18, 39), "midright", weight="extrabold")
        pygame.draw.line(s, OUTLINE, (0, 74), (W, 74), 2)
        text(s, "KINDS  ·  tap one to show just those", 13, INK_SOFT, (16, 82), "topleft", weight="extrabold")
        font = T.font(15, weight="extrabold")
        on_filter = self.app.map.kind_filter
        chips = [("All", None, n)] + [(k, k, counts.get(k, 0)) for k in names.CLASSES]
        for (r, key), (label, _, count) in zip(self._chips, chips):
            on = (key is None and on_filter is None) or key == on_filter
            fill, fg = (ORANGE, PAPER) if on else (PAPER, INK)
            pygame.draw.rect(s, fill, r, border_radius=20)
            pygame.draw.rect(s, ORANGE if on else OUTLINE, r, 3, border_radius=20)
            tx = r.x + 14
            if key:
                draw_craft(s, key, r.x + 16, r.centery, -30, 0.72, fg, outline=None if on else INK)
                tx = r.x + 32
            s.blit(font.render(f"{label}  {count}", True, fg), (tx, r.centery - font.get_height() // 2))
        cap_y = self._list_top - 22
        if self.app.mode == "none" and n:
            text(s, "No signal. These are the last ones we heard.", 13, RED, (16, cap_y), "topleft", weight="extrabold")
        else:
            text(s, "Shape is the kind. Colour on the map is how high.", 13, INK_SOFT, (16, cap_y), "topleft", weight="bold")
            bar = pygame.Rect(470, cap_y + 2, 150, 12)
            for i in range(bar.w):
                pygame.draw.line(s, T.alt_color(int(42000 * i / bar.w)), (bar.x + i, bar.y), (bar.x + i, bar.bottom))
            pygame.draw.rect(s, OUTLINE, bar, 1, border_radius=4)
            text(s, "low", 11, INK_SOFT, (bar.left - 4, bar.centery), "midright", weight="bold")
            text(s, "high", 11, INK_SOFT, (bar.right + 4, bar.centery), "midleft", weight="bold")
        area = pygame.Rect(0, self._list_top, W, H - self._list_top)
        rows = self._shown()
        self._rows = []
        s.set_clip(area)
        if not rows:
            self._empty(s, area)
        else:
            for i, a in enumerate(rows):
                y = self._list_top + i * ROW_H - self.scroll
                if y > H or y + ROW_H < self._list_top: continue
                r = pygame.Rect(12, y + 4, W - 24, ROW_H - 8)
                self._rows.append((r, a))
                pygame.draw.rect(s, CHIP, r, border_radius=14)
                cls = names.vehicle_class(a)
                col = (150, 155, 160) if a.on_ground else T.alt_color(a.alt, a.on_ground)
                box = pygame.Rect(r.x + 8, r.y + 6, 44, r.h - 12)
                pygame.draw.rect(s, PAPER, box, border_radius=10)
                draw_craft(s, cls, box.centerx, box.centery, a.heading() if a.heading() is not None else -30, 0.95, col)
                title = names.label_for(a)
                if title == cls: title = a.reg or a.flight or a.hex.upper()
                detail = names.type_label(a)
                if detail == title: detail = cls
                if cls.lower() not in detail.lower(): detail = f"{cls}  ·  {detail}"
                if a.on_ground: detail += "  ·  on the ground"
                elif a.alt is not None: detail += f"  ·  {a.alt_text}"
                text(s, fit_text(title, 20, 520, weight="extrabold"), 20, INK, (box.right + 12, r.y + 6), "topleft", weight="extrabold")
                text(s, fit_text(detail, 14, 520, weight="bold"), 14, INK_SOFT, (box.right + 12, r.bottom - 8), "bottomleft", weight="bold")
                if a.dst is not None:
                    text(s, f"{a.dst:.0f} mi", 16, INK, (r.right - 12, r.centery), "midright", weight="extrabold")
                if self.app.logbook.has(a.hex): draw_icon(s, "star", (box.right - 4, box.top + 6), ORANGE)
        s.set_clip(None)
