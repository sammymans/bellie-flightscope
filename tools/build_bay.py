#!/usr/bin/env python3
"""Build the bundled SF Bay Area chart. Requires pygame-ce, numpy, scipy, mapbox-vector-tile.

    uv run --with pygame-ce --with numpy --with scipy --with mapbox-vector-tile python tools/build_bay.py

This is a single fixed offline region. See README for map attribution.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import math
from pathlib import Path
import urllib.request

import mapbox_vector_tile
import numpy as np
import pygame
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'flightscope/data'
ZOOM, LEFT, TOP, COUNT = 10, 160, 392, 8
TILE = 512
WIDTH = COUNT * TILE
TILES = [(x, y) for x in range(LEFT, LEFT + COUNT) for y in range(TOP, TOP + COUNT)]
UA = 'BellieFlightscope/1.0 (https://github.com/sammymans/bellie-flightscope)'


def download(cache):
    """Cache the source tiles for rebuilding the same cartography without more requests."""
    cache.mkdir(parents=True, exist_ok=True)

    def fetch(path, url, limit):
        if not path.exists():
            request = urllib.request.Request(url, headers={'User-Agent': UA})
            with urllib.request.urlopen(request, timeout=25) as response:
                data = response.read(limit + 1)
            if len(data) > limit:
                raise ValueError('Tile exceeds download budget')
            path.write_bytes(data)
        return path

    meta = fetch(cache / 'planet.json', 'https://tiles.openfreemap.org/planet', 100_000)
    vector_url = json.loads(meta.read_text())['tiles'][0]
    dem_url = 'https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'

    def tile(xy):
        x, y = xy
        for ext, url in [('pbf', vector_url), ('png', dem_url)]:
            fetch(cache / f'{x}-{y}.{ext}', url.format(z=ZOOM, x=x, y=y), 750_000)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(tile, TILES))


def lat(y):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2*y / 2**ZOOM))))


def lon(x):
    return x * 360 / 2**ZOOM - 180


def features(tile, layer):
    """Tile coordinates to lines or polygons in screen order, including interior rings."""
    if layer not in tile:
        return
    scale = TILE / tile[layer]['extent']
    for f in tile[layer]['features']:
        kind = f['geometry']['type']
        coords = f['geometry']['coordinates']
        for obj in coords if kind.startswith('Multi') else [coords]:
            if kind.endswith('Point'):
                shape = np.array(obj) * scale
            elif kind.endswith('Polygon'):
                shape = [np.round(np.asarray(ring) * scale).tolist() for ring in obj]
            else:
                shape = np.round(np.asarray(obj) * scale).tolist()
            yield kind, f['properties'], shape


def draw_tile(tile, height, latitude):
    # Paint land use and waterways before bridges. Clip buffered polygons at tile edges.
    canvas = pygame.Surface((TILE, TILE))
    canvas.fill((162, 165, 139))
    water = (86, 117, 148)
    mask = pygame.Surface(canvas.get_size())
    for layer, color in [('landuse', (166, 166, 159)), ('park', (131, 151, 116)),
                         ('landcover', (139, 156, 120)), ('water', water)]:
        for kind, props, rings in features(tile, layer):
            if not kind.endswith('Polygon') or props['class'] == 'marine':
                continue
            fill = {'wood': (119, 144, 107), 'wetland': (124, 153, 143),
                    'sand': (187, 179, 154)}.get(props['class'], color)
            if len(rings) == 1:
                pygame.draw.polygon(canvas, fill, rings[0])
            else:
                mask.fill(0)
                mask.set_colorkey(0)
                pygame.draw.polygon(mask, fill, rings[0])
                for hole in rings[1:]:
                    pygame.draw.polygon(mask, 0, hole)
                canvas.blit(mask, (0, 0))
    for kind, _, line in features(tile, 'waterway'):
        if kind.endswith('LineString'):
            pygame.draw.lines(canvas, water, False, line)

    # Terrarium encodes elevation above sea level in metres. Light from the northwest.
    metres = 40075017 * math.cos(math.radians(latitude)) / (256 * 2**ZOOM)
    dy, dx = np.gradient(height, metres)
    slope = np.hypot(dx, dy)
    shade = np.clip((dx + dy) * 167 - slope * 48, -55, 52)
    relief = ndimage.zoom(shade, 2, order=1)
    pixels = pygame.surfarray.array3d(canvas).transpose(1, 0, 2).astype(np.float32)
    sea = np.all(pixels == water, axis=2)
    hills = np.minimum(1, ndimage.zoom(height, 2, order=1).clip(0) / 220)
    pixels += hills[..., None] * [-20, -8, -22]
    pixels += np.where(sea, 15 * ndimage.gaussian_filter(~sea * 1.0, 8), relief)[..., None]
    pygame.surfarray.blit_array(canvas, pixels.clip(0, 255).astype('uint8').transpose(1, 0, 2))
    roads = [(p['class'], line) for kind, p, line in features(tile, 'transportation')
             if kind.endswith('LineString') and p['class'] in ('motorway', 'trunk', 'primary', 'secondary')]
    for cls, road in roads:
        if cls in ('motorway', 'trunk'):
            pygame.draw.lines(canvas, (126, 131, 124), False, road, 3)
    for cls, road in roads:
        color = (216, 213, 193) if cls in ('motorway', 'trunk') else (184, 184, 168)
        pygame.draw.aalines(canvas, color, False, road)
    return canvas


def render(cache):
    mosaic = pygame.Surface((WIDTH, WIDTH))
    places = {}
    for x, y in TILES:
        data = (cache / f'{x}-{y}.pbf').read_bytes()
        if data[:2] == b'\x1f\x8b':
            data = gzip.decompress(data)
        tile = mapbox_vector_tile.decode(data, default_options={'y_coord_down': True})
        dem = pygame.image.load(cache / f'{x}-{y}.png')
        rgb = pygame.surfarray.array3d(dem).transpose(1, 0, 2).astype(np.float32)
        height = rgb @ [256, 1, 1/256] - 32768
        base = draw_tile(tile, height, lat(y + .5))
        mosaic.blit(base, ((x-LEFT) * TILE, (y-TOP) * TILE))
        for kind, p, point in features(tile, 'place'):
            if kind != 'Point' or p['class'] not in ('city', 'town', 'village'):
                continue
            la, lo = round(lat(y + point[1]/TILE), 5), round(lon(x + point[0]/TILE), 5)
            places[la, lo] = dict(name=p['name'], lat=la, lon=lo, rank=p['rank'])

    # Reproject once, so the device only crops and scales in the app's linear lat/lon space.
    north, south = lat(TOP), lat(TOP + COUNT)
    phi = np.radians(np.linspace(north, south, WIDTH, endpoint=False))
    rows = (2**(ZOOM-1) * (1 - np.arcsinh(np.tan(phi)) / math.pi) - TOP) * TILE
    pixels = pygame.surfarray.array3d(mosaic)
    pygame.surfarray.blit_array(mosaic, pixels[:, rows.round().astype(int).clip(0, WIDTH-1)])
    pygame.image.save(mosaic, OUT / 'bay.jpg')
    meta = dict(north=north, south=south, west=lon(LEFT), east=lon(LEFT + COUNT),
                places=sorted(places.values(), key=lambda p: p['rank']))
    (OUT / 'bay.json').write_text(json.dumps(meta, separators=(',', ':')) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, default=ROOT / 'data/bay')
    args = parser.parse_args()
    download(args.cache)
    render(args.cache)
