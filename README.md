# Bellie's Flightscope

My friend Bellie used to fly for work and loves all things aerospace. For Christmas I'm building her a handheld tracker so she can look up at a plane, tap it on the map and see where it's going.

![The handheld device](docs/images/device.jpg)

![Example flight from San Francisco to Chicago selected over the Bay Area](docs/images/map.png)

The dotted line points toward the destination when the route is known. Switch to **Radar** to see the same flight on a green scope, or **Space** to find out when the ISS, Hubble and other satellites will pass overhead.

| Radar | Space |
| --- | --- |
| ![Radar view of the selected flight](docs/images/radar.png) | ![Hubble's ground track and next pass](docs/images/space.png) |

## Try it on your laptop

Clone the repo, then from the repo root run this with [uv](https://docs.astral.sh/uv/). Wi-Fi is enough for live flights. A laptop with no GPS stays on the configured home and remains usable.

```sh
git clone https://github.com/sammymans/bellie-flightscope.git
cd bellie-flightscope
uv run --python 3.12 --with pygame-ce --with numpy --with skyfield python -m flightscope --windowed
```

Home defaults to Dolores Park in San Francisco. Pass `--home lat,lon` to start somewhere else, for example `--home 40.7128,-74.0060`. Add `--demo` to preview 12 simulated flights. The app also uses them when neither real feed is available. On Map and Radar, a **blinking green dot** beside **LIVE** means simulated flights. A **steady green dot** means real traffic. Check **Status → Plane feed** for the source.

- Tap a plane, then its summary for details.
- Drag to pan. With a GPS fix, a pulsing blue dot shows your current position. With no GPS, the map stays on home and the button below **+ / −** recenters there without changing zoom.
- Tap the top-left status to switch views. Hold **Home** there for three seconds to change the startup name or move home from Dolores Park.
- In **Settings → Map position**, choose **Fix at home** to use a stationary blue ring and recenter on the saved location. Choose **Switch to GPS** to restore GPS positioning.
- Keyboard shortcuts are **R** for radar, **S** for space, **H** for home and **Q** to quit.

[Pi setup and parts](docs/raspberry-pi.md) · [Case and assembly](case/README.md) · [STLs](case/out/) · [Data and credits](docs/data.md)

## Credits

Forked from and inspired by [Nathan Marlor's Flightscope](https://github.com/nathanmarlor/flightscope-public). Nathan designed the case and built the original tracker, including the flight data and Pi integrations. For Bellie, I redesigned the touchscreen interface and flight cards, built a Bay Area map, and added radar and satellite pass predictions.

[MIT license](LICENSE)
