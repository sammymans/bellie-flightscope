"""Touch map with a cached basemap, live aircraft and a tap-to-inspect panel."""
from __future__ import annotations
from functools import lru_cache
import math, threading, time
import pygame
from . import theme as T
from .aircraft import (YELLOW, AMBER, SELECTED, NAVY, WHITE, LIGHT, symbol,
                       airport_name, route_strip, metric, altitude, speed,
                       direction_summary, distance_from_home)
from .chart import BayChart
from . import radar
from .space import SpaceScreen, satellite
from .widgets import text, fit_text
from ..sources.orbits import Orbits
from ..geo import nm_xy
from .. import names
from ..routes import Route
from ..touch import PINCH
from ..world import World, lod_for

W, H = 800, 480
ZOOM_MIN, ZOOM_MAX, ZOOM_STEP = 5.0, 6000.0, 1.6    # NM across the screen
LAYER_W, LAYER_H = 2400, 1440
CARD_H, HIT = 102, 30
SEA, LAND, URBAN = (86, 117, 148), (162, 165, 139), (166, 166, 159)
COAST, BORDER = (71, 99, 126), (114, 117, 109)
TOWN, PAPER = (27, 35, 41), WHITE
HOME, ROUTE = (33, 127, 249), (150, 80, 0)
CREDIT = "OpenFreeMap  © OpenMapTiles  Data from OpenStreetMap"


@lru_cache(maxsize=768)
def label_surf(txt, size, color, bold=True, halo=PAPER):
    font = T.font(size, bold)
    base = font.render(txt, True, halo)
    base.set_alpha(160)
    w, h = base.get_size()
    s = pygame.Surface((w + 4, h + 4), pygame.SRCALPHA)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        s.blit(base, (2 + dx, 2 + dy))
    s.blit(font.render(txt, True, color), (2, 2))
    return s


def halo_text(s, txt, size, color, pos, anchor="topleft", bold=True, halo=PAPER):
    img = label_surf(txt, size, color, bold, halo)
    r = img.get_rect(**{anchor: pos}); s.blit(img, r); return r

class MapScreen:
    def __init__(self, app):
        self.app = app; self.cfg = app.cfg
        self.center = [self.cfg.home_lat, self.cfg.home_lon]
        self._center_on_fix = not self.cfg.fixed_position
        self.zoom = self.start_zoom()
        self.selected: str | None = None
        self._local_key = self._local_route = None
        self._local_until = 0
        self.chart = BayChart()
        self.world = World()
        self._labels = ([], [], [])             # (airports, places, countries) worth labelling in the current layer
        self._layer = None; self._layer_center = None; self._layer_zoom = None; self._layer_world = False
        self._building = False; self._built = None      # a new layer drawn in the background, waiting to be swapped in
        self._down = None; self._dragging = False; self._last = None
        self._pinch = None                  # (zoom at start, last centre)
        self.controls = {"plus": pygame.Rect(W - 62, 14, 48, 48),
                         "minus": pygame.Rect(W - 62, 62, 48, 48),
                         "recenter": pygame.Rect(W - 62, 120, 48, 48)}
        self.status_rect = pygame.Rect(10, 10, 96, 48)
        self.menu_until = 0
        self.radar = None
        self.orbits = Orbits(self.cfg)
        self.card_rect = pygame.Rect(10, H - CARD_H, W - 20, CARD_H - 10)
        self.close_rect = pygame.Rect(self.card_rect.right - 56, self.card_rect.y, 56, self.card_rect.h)
        self._pressed = self._hold = self._anim = None
        self._targets = []
        self._credit = T.font(11, True).render(CREDIT, True, WHITE)

    # ---------- geometry ----------
    def start_zoom(self):
        return max(ZOOM_MIN, min(ZOOM_MAX, float(self.cfg.start_zoom_nm)))

    @property
    def k(self): return W / self.zoom

    def to_px(self, lat, lon, center=None, origin=(W / 2, H / 2), k=None):
        c = center or self.center; k = k or self.k
        x, y = nm_xy(lat, lon, c[0], c[1])
        return origin[0] + x * k, origin[1] - y * k

    def to_geo(self, x, y):
        dx_nm, dy_nm = (x - W / 2) / self.k, (H / 2 - y) / self.k
        return (self.center[0] + dy_nm / 60.0, self.center[1] + dx_nm / 60.0 / max(0.2, math.cos(math.radians(self.center[0]))))

    def pan_px(self, dx, dy):
        if dx or dy: self._center_on_fix = False
        self.center[1] -= dx / self.k / 60.0 / max(0.2, math.cos(math.radians(self.center[0])))
        self.center[1] = (self.center[1] + 540.0) % 360.0 - 180.0          # round the world and back
        self.center[0] = max(-72.0, min(72.0, self.center[0] + dy / self.k / 60.0))

    def set_zoom_about(self, new_zoom, px):
        """Change zoom keeping the geographic point under px fixed on screen."""
        new_zoom = max(ZOOM_MIN, min(ZOOM_MAX, new_zoom))
        g = self.to_geo(*px)
        self.zoom = new_zoom
        x2, y2 = self.to_px(*g)
        self.pan_px(px[0] - x2, px[1] - y2)

    def zoom_by(self, f, px=(W / 2, H / 2)):
        if px == (W / 2, H / 2) and self._pinch is None:                # the +/- buttons: glide
            base = self._anim[4] if self._anim else self.zoom
            return self.glide_to(self._anim[3] if self._anim else self.center, base * f)
        self.set_zoom_about(self.zoom * f, px)

    # ---------- map layer ----------
    def feed_points(self):
        """Where the internet feed should look: the view. Wide views get a grid of 250 NM circles, centre first."""
        c = self.center
        # Feed requests span at least 150 NM. Keep precise GPS coordinates on the Pi.
        if self.app.gps.lat is not None:
            c = (round(c[0], 1), round(c[1], 1))
        hw, hh = self.zoom / 2, self.zoom * H / W / 2; need = math.hypot(hw, hh)
        if need <= 150: return [(c[0], c[1], max(150, int(self.cfg.net_radius_nm)))]
        if need <= 250: return [(c[0], c[1], 250)]
        step = 350.0
        while math.ceil(2 * hw / step) * math.ceil(2 * hh / step) > 9: step *= 1.25
        nx, ny = math.ceil(2 * hw / step), math.ceil(2 * hh / step)
        cos = max(0.2, math.cos(math.radians(c[0]))); pts = []
        for i in range(nx):
            for j in range(ny):
                ex, ny_ = (i - (nx - 1) / 2) * step, (j - (ny - 1) / 2) * step
                pts.append((math.hypot(ex, ny_), max(-80, min(80, c[0] + ny_ / 60)), c[1] + ex / 60 / cos))
        pts.sort()
        return [(la, lo, 250) for _, la, lo in pts]

    def _layer_needed(self):
        if self._layer is None or self._layer_zoom != self.zoom or self._layer_world != self.world.ready: return True
        lx, ly = self.to_px(self.center[0], self.center[1], self._layer_center, (LAYER_W / 2, LAYER_H / 2))
        return abs(lx - LAYER_W / 2) > (LAYER_W - W) / 2 - 40 or abs(ly - LAYER_H / 2) > (LAYER_H - H) / 2 - 40

    def _refresh_layer(self):
        """The first layer is drawn there and then; after that a thread draws the next one while the old one is
        shown (shifted or stretched), so crossing a layer edge or finishing a pinch never freezes the screen."""
        if self._built: self._layer, self._layer_center, self._layer_zoom, self._layer_world, self._labels = self._built; self._built = None
        if self._pinch is not None or (self._anim is not None and self._layer is not None) or not self._layer_needed(): return
        job = (list(self.center), self.zoom, self.world.ready)
        if self._layer is None:
            self._layer, self._layer_center, self._layer_zoom, self._layer_world, self._labels = self._build_layer(*job); return
        if self._building: return
        self._building = True
        def run():
            try: self._built = self._build_layer(*job)
            except Exception as e: print(f"map layer: {type(e).__name__}: {e}", flush=True)
            finally: self._building = False
        threading.Thread(target=run, name="map-layer", daemon=True).start()

    def _build_layer(self, c, z, ready):
        t0 = time.time(); k = W / z; org = (LAYER_W / 2, LAYER_H / 2)
        s = pygame.Surface((LAYER_W, LAYER_H)); s.fill(SEA)
        half_lat = LAYER_H / 2 / k / 60 + 0.05
        half_lon = LAYER_W / 2 / k / 60 / max(0.2, math.cos(math.radians(c[0]))) + 0.05
        dl = lambda lo: (lo - c[1] + 540) % 360 - 180
        to_px = lambda la, lo: self.to_px(la, lo, c, org, k)
        wd, lod = self.world, lod_for(z)
        if ready:                                                   # the whole world, simplified for this zoom
            wd.draw(s, "land", lod, c, org, k, LAND)
            if lod == "f" and z <= 110: wd.draw(s, "urban", lod, c, org, k, URBAN)
            wd.draw(s, "lakes", lod, c, org, k, SEA)
            wd.draw(s, "coast", lod, c, org, k, COAST, lines=True, width=2 if z <= 1200 else 1)
            wd.draw(s, "border", lod, c, org, k, BORDER, lines=True, width=2 if z <= 1200 else 1)
        inl = lambda la, lo: abs(la - c[0]) <= half_lat and abs(dl(lo)) <= half_lon
        thresh = self._town_threshold(z)
        bay = self.chart.draw(s, to_px, z)
        places = [p for p in wd.labels["places"]
                  if p["pop"] >= thresh and inl(p["lat"], p["lon"]) and not (bay and self.chart.contains(p))]
        if bay:
            rank = 15 if z <= 30 else 11 if z <= 105 else 8 if z <= 145 else 6
            places = [p for p in self.chart.meta["places"] if p["rank"] <= rank
                      and self.chart.contains(p) and inl(p["lat"], p["lon"])] + places
        airports = sorted((a for a in wd.labels["airports"] if self._airport_shown(a, z) and inl(a["lat"], a["lon"])), key=lambda a: -a["rank"])
        countries = [n for n in wd.labels["countries"] if z >= 500 and n["min"] <= self._country_level(z) and inl(n["lat"], n["lon"])]
        print(f"map layer {z:.0f} NM ({lod}) in {time.time() - t0:.2f}s", flush=True)
        return s, c, z, ready, (airports, places, countries)

    @staticmethod
    def _country_level(z):
        return 5.0 if z <= 900 else 4.0 if z <= 1800 else 3.0 if z <= 3500 else 2.0

    @staticmethod
    def _town_threshold(z):
        return (0 if z <= 14 else 15000 if z <= 30 else 40000 if z <= 60 else 120000 if z <= 110 else 300000 if z <= 250
                else 1500000 if z <= 700 else 4000000 if z <= 1800 else 10000000)

    @staticmethod
    def _airport_shown(a, z):
        return (a["rank"] == 3 and z <= 700) or (a["rank"] == 2 and z <= 65) or (a["rank"] == 1 and z <= 30)

    # ---------- input ----------
    def _menu_items(self):
        options = [("radar", "Map" if self.radar else "Radar"), ("space", "Space"), ("home", "Home")]
        for i, (key, label) in enumerate(options):
            yield key, label, pygame.Rect(14, 62 + 50*i, 178, 50)

    def toggle_radar(self):
        self.menu_until = 0
        self.radar = None if self.radar else radar.Radar()
        self._targets = []

    def show_space(self):
        self.menu_until = 0
        self.app.push(SpaceScreen(self.app, self.orbits, bool(self.radar)))

    def _control_at(self, p):
        if self.status_rect.collidepoint(p):
            return "menu"
        for key, rect in self.controls.items():
            if rect.collidepoint(p):
                return key
        if self.menu_until:
            for key, _, rect in self._menu_items():
                if rect.collidepoint(p):
                    return key
            return "dismiss"
        return None

    def handle(self, e):
        if e.type == PINCH:
            if e.phase == "start":
                self.menu_until = 0
                self._pressed = self._hold = self._down = self._anim = None
                self._dragging = False
                self._pinch = (self.zoom, e.center)
            elif e.phase == "move" and self._pinch:
                z0, last = self._pinch
                self.pan_px(e.center[0] - last[0], e.center[1] - last[1])
                self.set_zoom_about(z0 / max(0.2, e.scale), e.center)
                self._pinch = (z0, e.center)
            elif e.phase == "end":
                self._pinch = None
            return
        if e.type == pygame.MOUSEWHEEL and e.y:
            self.menu_until = 0
            self._anim = None
            self.set_zoom_about(self.zoom * 1.16 ** -max(-4, min(e.y, 4)), pygame.mouse.get_pos())
            return
        if e.type == pygame.KEYDOWN:
            if self.menu_until and e.key == pygame.K_ESCAPE:
                self.menu_until = 0
                return
            self.menu_until = 0
            if e.key == pygame.K_r: return self.toggle_radar()
            if e.key == pygame.K_s: return self.show_space()
            if e.key == pygame.K_ESCAPE: self.selected = None
            if e.key in (pygame.K_MINUS, pygame.K_LEFTBRACKET): self.zoom_by(ZOOM_STEP)
            if e.key in (pygame.K_EQUALS, pygame.K_RIGHTBRACKET): self.zoom_by(1 / ZOOM_STEP)
            if e.key == pygame.K_h: self.go_home()
            return
        if e.type == pygame.MOUSEBUTTONDOWN:
            if self._anim:
                self._glide()
                self._anim = None
            self._down = self._last = e.pos
            self._dragging = False
            self._pressed = self._control_at(e.pos)
            self._hold = time.time() if self._pressed == "home" else None
        elif e.type == pygame.MOUSEMOTION and self._down is not None:
            if math.dist(e.pos, self._down) > 12:
                self._dragging = True
                self.menu_until = 0
                self._pressed = self._hold = None
            if self._dragging:
                self.pan_px(e.pos[0] - self._last[0], e.pos[1] - self._last[1])
            self._last = e.pos
        elif e.type == pygame.MOUSEBUTTONUP and self._down is not None:
            self._pressed = self._hold = None
            if not self._dragging:
                self.tap(self._down)
            self._down = None
            self._dragging = False

    def go_home(self):
        self.selected = None
        self._center_on_fix = False
        self.glide_to([self.cfg.home_lat, self.cfg.home_lon], self.start_zoom())

    def _position(self):
        if self.cfg.fixed_position:
            return self.cfg.home_lat, self.cfg.home_lon
        return self.app.gps.here()

    def recenter(self):
        self.selected = None
        position = self._position()
        if position is not None:
            self._center_on_fix = False
            self.glide_to(position, self.zoom)
            return
        # A laptop with no GPS stays usable: recenter on the configured home.
        # A present receiver with no fix yet still waits, then jumps once.
        if getattr(self.app.gps, "present", False):
            self._center_on_fix = True
            return
        self._center_on_fix = False
        self.glide_to([self.cfg.home_lat, self.cfg.home_lon], self.zoom)

    GLIDE_S = 0.45

    def glide_to(self, center, zoom):
        """Ease to a new view instead of jumping. The current layer is stretched meanwhile (as in a pinch); a
        target the layer doesn't reach just jumps, rather than sliding over blank sea."""
        zoom = max(ZOOM_MIN, min(ZOOM_MAX, zoom))
        if self._layer is not None:
            lx, ly = self.to_px(center[0], center[1], self._layer_center, (LAYER_W / 2, LAYER_H / 2), k=W / self._layer_zoom)
            if 0 <= lx <= LAYER_W and 0 <= ly <= LAYER_H:
                self._anim = (time.time(), list(self.center), self.zoom, list(center), zoom); return
        self._anim = None; self.center = list(center); self.zoom = zoom

    def _glide(self):
        t0, c0, z0, c1, z1 = self._anim
        t = min(1.0, (time.time() - t0) / self.GLIDE_S); e = 1 - (1 - t) ** 3                # ease-out
        dlon = (c1[1] - c0[1] + 540) % 360 - 180
        self.center = [c0[0] + (c1[0] - c0[0]) * e, c0[1] + dlon * e]
        self.zoom = z0 * (z1 / z0) ** e
        if t >= 1.0: self.center, self.zoom, self._anim = list(c1), z1, None

    def tap(self, p):
        key = self._control_at(p)
        if key == "menu":
            self.menu_until = 0 if self.menu_until else time.monotonic() + 6
            return
        self.menu_until = 0
        if key == "dismiss": return
        if key == "plus": return self.zoom_by(1 / ZOOM_STEP)
        if key == "minus": return self.zoom_by(ZOOM_STEP)
        if key == "home": return self.go_home()
        if key == "radar": return self.toggle_radar()
        if key == "space": return self.show_space()
        if key == "recenter": return self.recenter()
        if self.selected and self.card_rect.collidepoint(p):
            if self.close_rect.collidepoint(p):
                self.selected = None
            else:
                self.app.push(self.app.make_card(self.selected))
            return
        # Use the last rendered positions, including which aircraft won an overlap.
        nearest = min(self._targets, key=lambda item: math.dist(p, item[1]), default=None)
        if not nearest or math.dist(p, nearest[1]) > HIT:
            self.selected = None
            return
        key, (x, y) = nearest
        if key == self.selected:
            return self.app.push(self.app.make_card(key))
        self.selected = key
        if y > self.card_rect.top - 96:
            # Move the new selection clear of the panel once, then allow free panning.
            self.glide_to(self.to_geo(W/2, H/2 + y - (self.card_rect.top - 136)), self.zoom)

    HOLD_S = 3.0

    def update(self, dt):
        if self._anim: self._glide()
        # Center once when the GPS becomes ready. Don't interrupt a gesture or a flight card.
        if self._center_on_fix and not (self._down or self._pinch or self._anim or self.selected):
            fix = self.app.gps.here()
            if fix is not None:
                self._center_on_fix = False
                self.glide_to(fix, self.zoom)
        if self.menu_until and not self._down and time.monotonic() >= self.menu_until:
            self.menu_until = 0
        if self._hold and time.time() - self._hold >= self.HOLD_S:
            self._hold = self._down = self._pressed = None
            self.menu_until = 0
            self.app.push(self.app.make_admin())
        if self.selected not in self.app.fleet.by_hex:
            self.selected = None

    # ---------- draw ----------
    def draw(self, s):
        self._refresh_layer()
        self._blit_layer(s)
        if self.radar:
            self.radar.draw(s, (id(self._layer), *self.center, self.zoom))
        sel = self.app.fleet.by_hex.get(self.selected)
        rt = self.route_for(sel) if sel else None
        bottom = self.card_rect.y - 6 if sel else H
        placed = [self.controls["plus"].union(self.controls["recenter"]).inflate(12, 12),
                  pygame.Rect(0, bottom - 22, W, H - bottom + 22)]
        if sel:
            self._draw_route(s, sel, rt, bottom, placed)
        self._draw_planes(s, sel, placed, bottom)
        self._draw_location(s, placed)
        placed.append(self._draw_mode(s))
        if not self.radar:
            self._draw_map_labels(s, placed, rt)
        self._draw_controls(s)
        self._draw_footer(s, bottom)
        if sel:
            self._draw_card(s, sel, rt)
        if self.menu_until:
            self._draw_menu(s)

    def _blit_layer(self, s):
        lz = self._layer_zoom; lk = W / lz
        lx, ly = self.to_px(self.center[0], self.center[1], self._layer_center, (LAYER_W / 2, LAYER_H / 2), k=lk)
        if abs(lz - self.zoom) < 1e-9:
            ox, oy = W / 2 - lx, H / 2 - ly
            if ox > 0 or oy > 0 or ox + LAYER_W < W or oy + LAYER_H < H: s.fill(SEA)      # dragged past it before the next one is ready
            s.blit(self._layer, (ox, oy)); return
        f = lz / self.zoom                                   # screen px per layer px
        src = pygame.Rect(0, 0, int(W / f), int(H / f)); src.center = (int(lx), int(ly))
        clip = src.clip(self._layer.get_rect())
        s.fill(SEA)
        if clip.w > 1 and clip.h > 1:
            part = pygame.transform.scale(self._layer.subsurface(clip), (max(1, int(clip.w * f)), max(1, int(clip.h * f))))
            s.blit(part, ((clip.x - src.x) * f, (clip.y - src.y) * f))

    def _draw_location(self, s, placed):
        """A hollow ring marks a fixed position. Only a real fix pulses."""
        position = self._position()
        if position is None: return
        x, y = self.to_px(*position)
        if self.radar and not self.radar.contains(x, y): return
        if not (-40 < x < W + 40 and -40 < y < H + 40): return
        col = HOME
        placed.append(pygame.Rect(x - 12, y - 12, 24, 24))
        if self.cfg.fixed_position:
            pygame.draw.circle(s, PAPER, (x, y), 9)
            pygame.draw.circle(s, col, (x, y), 7, 4)
            return
        g = self.app.gps
        acc_m = max(5.0, (g.hdop or 1.5) * 5.0)                             # rough: ~5 m per unit of HDOP
        acc = int(acc_m / 1852.0 * self.k)
        over = pygame.Surface((240, 240), pygame.SRCALPHA); c = (120, 120)
        if 14 < acc < 118: pygame.draw.circle(over, (*col, 40), c, acc); pygame.draw.circle(over, (*col, 90), c, acc, 1)
        if g.speed_kt > 2 and g.course is not None:                 # which way we're going
            t = math.radians(g.course - 90); spread = math.radians(30)
            for r, a in ((50, 35), (38, 45), (26, 60)):                      # a fan that fades with distance
                arc = [(c[0] + r * math.cos(t + spread * (i / 4 - 1)), c[1] + r * math.sin(t + spread * (i / 4 - 1))) for i in range(9)]
                pygame.draw.polygon(over, (*col, a), [c] + arc)
        ph = (time.time() % 2.0) / 2.0                                    # a ring that swells and fades
        pygame.draw.circle(over, (*col, int(110 * (1 - ph))), c, int(10 + 22 * ph), 3)
        pygame.draw.circle(over, (0, 0, 0, 45), (c[0], c[1] + 2), 11)       # little shadow
        s.blit(over, (x - 120, y - 120))
        pygame.draw.circle(s, PAPER, (x, y), 10); pygame.draw.circle(s, col, (x, y), 7)

    def route_for(self, a):
        if "demo" in a.sources:
            return self.app.demo.routes.get(a.hex)
        position = (a.lat, a.lon)
        online = self.app.routes.get(a.flight, position, urgent=True)
        rt = names.plausible_route(a, online)
        if (rt and rt.origin and rt.dest) or not a.flight:
            return rt

        # A callsign can be reassigned. Try the existing local schedule if the
        # network result is pending, missing or geographically implausible.
        key = (a.hex, a.flight)
        if self._local_key != key or time.monotonic() >= self._local_until:
            row = self.app.offdb.route(a.flight, position)
            self._local_route = Route(row["origin"], row["dest"], None) if row else None
            self._local_key = key
            self._local_until = time.monotonic() + 30
        local = names.plausible_route(a, self._local_route)
        if local and local.origin and local.dest:
            return Route(local.origin, local.dest, rt.airline if rt else None)
        return rt

    def _route_target(self, a, rt, px):
        """Direct line to a known destination, otherwise a short track indicator."""
        dest = rt.dest if rt else None
        if dest and dest.get("lat") is not None and dest.get("lon") is not None:
            return self.to_px(dest["lat"], dest["lon"])
        heading = a.heading()
        if heading is None or a.on_ground or a.gs == 0:
            return None
        angle = math.radians(heading)
        return px[0] + 94 * math.sin(angle), px[1] - 94 * math.cos(angle)

    def _draw_route(self, s, a, rt, bottom, placed):
        px = self.to_px(*a.est_pos(time.time()))
        if self.radar and not self.radar.contains(*px): return
        trail = [self.to_px(la, lo) for la, lo, _ in a.trail]
        if self.radar: trail = [p for p in trail if self.radar.contains(*p)]
        old_clip = s.get_clip()
        s.set_clip((0, 0, W, bottom))
        if trail:
            pygame.draw.lines(s, NAVY, False, trail + [px], 5)
            pygame.draw.lines(s, YELLOW, False, trail + [px], 3)
        target = self._route_target(a, rt, px)
        if target and 0 <= px[0] <= W and 0 <= px[1] <= bottom:
            self._dotted(s, px, target, bottom, placed)
        s.set_clip(old_clip)

    def _dotted(self, s, start, end, bottom, placed):
        length = math.dist(start, end)
        if length < 30: return
        dx, dy = (end[0] - start[0]) / length, (end[1] - start[1]) / length
        color = radar.GREEN if self.radar else WHITE
        tip = None
        for d in range(30, int(length) + 1, 11):
            x, y = round(start[0]+dx*d), round(start[1]+dy*d)
            if not (6 <= x < W-6 and 6 <= y < bottom-26): break
            if self.radar and not self.radar.contains(x, y): break
            placed.append(pygame.Rect(x-5, y-5, 10, 10))
            if tip:
                pygame.draw.circle(s, NAVY, tip, 4)
                pygame.draw.circle(s, color, tip, 3)
            tip = x, y
        if tip:
            x, y = tip
            arrow = [(x+5*dx, y+5*dy), (x-5*dx+5*dy, y-5*dy-5*dx), (x-5*dx-5*dy, y-5*dy+5*dx)]
            pygame.draw.polygon(s, NAVY, arrow, 3)
            pygame.draw.polygon(s, color, arrow)

    def _draw_planes(self, s, sel, placed, bottom):
        now = time.time()
        size = 32 if self.zoom <= 30 else 28 if self.zoom <= 60 else 24 if self.zoom <= 125 else 19 if self.zoom <= 250 else 16
        if self.radar: size = min(23, size)
        items = []
        for a in self.app.fleet.positioned():
            x, y = self.to_px(*a.est_pos(now))
            if self.radar and not self.radar.contains(x, y): continue
            if -12 < x < W + 12 and -12 < y < bottom + 12:
                items.append((a, round(x), round(y)))
        # Give flying aircraft priority over parked ones. Check only nearby cells
        # so a whole-continent view doesn't require pairwise distance tests.
        items.sort(key=lambda t: (t[0] is not sel, t[0].on_ground, -(t[0].gs or 0)))
        self._targets = []
        drawn, cells = [], {}
        for a, x, y in items:
            i, j = x // size, y // size
            gap = size * (.86 if a.on_ground else .68)
            if any((u-x)**2 + (v-y)**2 < gap**2
                   for ii in (i-1, i, i+1) for jj in (j-1, j, j+1)
                   for u, v in cells.get((ii, jj), ())):
                continue
            cells.setdefault((i, j), []).append((x, y))
            drawn.append((a, x, y))
            if 0 <= x < W and 0 <= y < bottom:
                self._targets.append((a.hex, (x, y)))

        if self.zoom <= 400 and self.app.mode != "demo":
            nearest = sorted(drawn, key=lambda t: (t[1]-W/2)**2 + (t[2]-H/2)**2)
            for a, _, _ in nearest[:40]:
                self.app.routes.get(a.flight, (a.lat, a.lon))

        for a, x, y in reversed(drawn):
            color = SELECTED if a is sel else AMBER if a.on_ground else YELLOW
            if self.radar:
                color = YELLOW if a is sel else radar.GREEN if a.on_ground else radar.PALE
            length = size + 6 if a is sel else int(size * .72) if a.on_ground else size
            subdued = sel is not None and a is not sel
            if subdued:
                length = max(12, round(length * .8))
            if a is sel:
                radius = length // 2 + 6
                pygame.draw.circle(s, NAVY, (x, y), radius + 1, 4)
                pygame.draw.circle(s, WHITE, (x, y), radius, 2)
            hdg = a.heading()
            if hdg is None:
                # Do not imply a northbound track when no heading was reported.
                pygame.draw.circle(s, NAVY, (x, y), 6)
                pygame.draw.circle(s, color, (x, y), 4)
            else:
                img = symbol(round(hdg / 3) * 3 % 360, length, color, names.kind(a) == "Helicopter", subdued)
                s.blit(img, img.get_rect(center=(x, y)))
            pad = length // 2 + (7 if a is sel else 0)
            placed.append(pygame.Rect(x - pad, y - pad, 2*pad, 2*pad))

    def _draw_map_labels(self, s, placed, rt):
        airports, places, countries = self._labels

        def label(img, x, y, offsets):
            for dx, dy in offsets:
                r = img.get_rect(center=(x + dx, y + dy))
                if s.get_rect().contains(r) and r.collidelist(placed) == -1:
                    s.blit(img, r)
                    placed.append(r.inflate(6, 2))
                    return True
            return False

        highlighted = set()
        if rt:
            for ap, role in ((rt.dest, "TO"), (rt.origin, "FROM")):
                if not ap or ap.get("lat") is None or ap.get("lon") is None: continue
                x, y = self.to_px(ap["lat"], ap["lon"])
                if not (0 <= x < W and 0 <= y < self.card_rect.top): continue
                code = airport_name(ap)
                if code == "—": continue
                ink = YELLOW if role == "TO" else WHITE
                tag = T.font(14, weight="black").render(f"{role} {code}", True, ink)
                badge = pygame.Surface((tag.get_width()+14, 24), pygame.SRCALPHA)
                pygame.draw.rect(badge, NAVY, badge.get_rect(), border_radius=6)
                badge.blit(tag, tag.get_rect(center=badge.get_rect().center))
                side = badge.get_width()//2 + 14
                if label(badge, x, y, [(0, -29), (0, 29), (-side, 0), (side, 0),
                                        (side, -24), (-side, -24), (side, 24), (-side, 24)]):
                    highlighted.add(code)
                    if pygame.Rect(x-6, y-6, 12, 12).collidelist(placed) < 0:
                        pygame.draw.circle(s, NAVY, (x, y), 7)
                        pygame.draw.circle(s, ink, (x, y), 4)
        for a in airports:
            if airport_name(a) in highlighted: continue
            x, y = self.to_px(a["lat"], a["lon"])
            if not (0 <= x < W and 0 <= y < H): continue
            code = a.get("iata") or a.get("icao")
            if not code: continue
            img = label_surf(code, 13, WHITE, True, NAVY)
            offsets = [(0, 0), (0, -24), (0, 24), (38, 0), (-38, 0),
                       (-35, -20), (35, 20), (35, -20), (-35, 20), (0, -38), (0, 38)]
            label(img, x, y, offsets)
        for p in countries:
            x, y = self.to_px(p["lat"], p["lon"])
            if 0 < x < W and 0 < y < H:
                label(label_surf(p["name"].upper(), 16, TOWN), x, y, [(0, 0)])
        for p in places:
            x, y = self.to_px(p["lat"], p["lon"])
            if not (0 < x < W and 0 < y < H): continue
            major = p.get("rank", 99) <= 6 or p.get("pop", 0) >= 300000
            size = 17 if major else 14 if p.get("rank", 99) <= 8 else 13
            img = label_surf(p["name"], size, TOWN, True, (224, 224, 211))
            offsets = [(0, 0)]
            if major:
                side = img.get_width() // 2 + 5
                offsets += [(-side, 0), (side, 0), (0, -22), (0, 22), (side, -22), (-side, -22)]
            label(img, x, y, offsets)

    def _draw_controls(self, s):
        ink, bg, rule = (radar.GREEN, radar.PANEL, radar.GRID) if self.radar else (WHITE, NAVY, T.RULE_STRONG)
        for key, r in self.controls.items():
            x, y = r.center
            fill = rule if self._pressed == key else bg
            if key == "recenter":
                pygame.draw.rect(s, fill, r, border_radius=10)
                pygame.draw.circle(s, ink, (x, y), 10, 2)
                for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                    pygame.draw.line(s, ink, (x + 9*dx, y + 9*dy), (x + 13*dx, y + 13*dy), 2)
                dot = HOME if not self.radar and self._position() else ink
                pygame.draw.circle(s, dot, (x, y), 4)
                continue
            top, bottom = (10, 0) if key == "plus" else (0, 10)
            pygame.draw.rect(s, fill, r,
                             border_top_left_radius=top, border_top_right_radius=top,
                             border_bottom_left_radius=bottom, border_bottom_right_radius=bottom)
            pygame.draw.line(s, ink, (x-10, y), (x+10, y), 3)
            if key == "plus":
                pygame.draw.line(s, ink, (x, y-10), (x, y+10), 3)
            else:
                pygame.draw.line(s, rule, (x-15, r.y), (x+15, r.y))

    def _draw_mode(self, s):
        mode = self.app.mode
        state = {"wifi": "LIVE", "demo": "LIVE", "antenna": "ANTENNA"}.get(mode, "NO SIGNAL")
        color = T.RISK if state == "NO SIGNAL" else (76, 225, 154)
        if not self.cfg.fixed_position and getattr(self.app.gps, "present", False) and self.app.gps.here() is None:
            state += "  ·  GPS searching"
        b = self.app.battery
        if b.present and b.percent is not None:
            state += "   " + ("+" if b.charging else "") + f"{b.percent}%"
        width = T.font(14, weight="black").size(state)[0] + 58
        r = pygame.Rect(14, 14, width, 38)
        self.status_rect = r.inflate(10, 12)
        ink = radar.GREEN if self.radar else WHITE
        if not self.radar:
            pygame.draw.rect(s, NAVY, r, border_radius=10)
        if mode != "demo" or time.monotonic() % 1.2 < 0.6:
            pygame.draw.circle(s, color, (r.x + 16, r.centery), 5)
        text(s, state, 14, ink, (r.x+28, r.centery), "midleft", weight="black")
        x, y = r.right - 16, r.centery
        d = -2 if self.menu_until else 2
        pygame.draw.lines(s, ink, False, [(x-5, y-d), (x, y+d), (x+5, y-d)], 2)
        return r

    def _draw_menu(self, s):
        ink, bg, rule = (radar.GREEN, radar.PANEL, radar.GRID) if self.radar else (WHITE, NAVY, T.RULE_STRONG)
        items = list(self._menu_items())
        pygame.draw.rect(s, bg, items[0][2].union(items[-1][2]), border_radius=10)
        for key, label, r in items:
            if key == self._pressed:
                pygame.draw.rect(s, rule, r, border_radius=10)
            x, y = r.left + 26, r.centery
            if key == "space":
                icon = satellite(ink, 29)
                s.blit(icon, icon.get_rect(center=(x, y)))
            elif key == "radar" and not self.radar:
                radar.radar_icon(s, (x, y), ink)
            elif key == "radar":
                pygame.draw.lines(s, ink, True, [(x-11,y-7),(x-4,y-10),(x+4,y-7),(x+11,y-10),
                                                 (x+11,y+7),(x+4,y+10),(x-4,y+7),(x-11,y+10)], 2)
                for d in (-4, 4):
                    pygame.draw.line(s, ink, (x+d, y-8), (x+d, y+8))
            elif key == "home":
                pygame.draw.lines(s, ink, False, [(x-11, y), (x, y-10), (x+11, y)], 3)
                pygame.draw.lines(s, ink, False, [(x-8, y-2), (x-8, y+9), (x+8, y+9), (x+8, y-2)], 3)
                if self._hold:
                    frac = min(1, (time.time() - self._hold) / self.HOLD_S)
                    pygame.draw.arc(s, ink, (x-19, y-19, 38, 38), math.pi/2 - math.tau*frac, math.pi/2, 3)
            text(s, label, 17, ink, (x+26, y), "midleft", bold=True)

    def _draw_footer(self, s, bottom):
        if self.radar:
            text(s, f"{radar.RADIUS / self.k:.1f} NM", 14, radar.DIM, (20, bottom-14), "bottomleft", bold=True)
            r = self._credit.get_rect(bottomright=(W-6, bottom-2))
            pygame.draw.rect(s, radar.BG, r.inflate(12, 4), border_top_left_radius=6)
            s.blit(self._credit, r)
            return
        # Scale in nautical miles for the current horizontal map extent.
        nm = max(n for n in (.5, 1, 2, 5, 10, 20, 50, 100, 200, 500) if n <= self.zoom / 7)
        y = bottom - 12
        width = round(nm * self.k)
        pts = [(16, y-5), (16, y), (16+width, y), (16+width, y-5)]
        pygame.draw.lines(s, NAVY, False, pts, 4)
        pygame.draw.lines(s, WHITE, False, pts, 2)
        halo_text(s, f"{nm:g} NM", 12, WHITE, (16 + width//2, y-2), "midbottom", halo=NAVY)
        r = self._credit.get_rect(bottomright=(W-6, bottom-2))
        pygame.draw.rect(s, NAVY, r.inflate(12, 4), border_top_left_radius=6)
        s.blit(self._credit, r)

    def _draw_card(self, s, a, rt):
        r = self.card_rect
        y = r.centery
        pygame.draw.rect(s, radar.PANEL if self.radar else NAVY, r, border_radius=14)
        title = fit_text(a.label, 24, 148, weight="black")
        text(s, title, 24, YELLOW, (28, y-12), "midleft", weight="black")
        label = fit_text(names.label_for(a, rt), 16, 150, bold=True)
        text(s, label, 16, LIGHT, (28, y+15), "midleft", bold=True)
        for x in (186, 548):
            pygame.draw.line(s, T.RULE_STRONG, (x, y-24), (x, y+24))
        if rt and (rt.origin or rt.dest):
            route_strip(s, rt, (367, y), 348)
        else:
            text(s, direction_summary(a), 22, WHITE, (367, y-12), "center", weight="black")
            text(s, distance_from_home(a), 16, LIGHT, (367, y+15), "center", bold=True)
        metric(s, 599, y, "ALTITUDE", altitude(a))
        metric(s, 695, y, "SPEED", speed(a))
        x = self.close_rect.centerx
        for sign in (-1, 1):
            pygame.draw.line(s, LIGHT, (x-7, y-7*sign), (x+7, y+7*sign), 2)
