# How Flightscope gets its data

## Flights

[The network feed](../flightscope/sources/network.py) checks adsb.fi first and falls back to adsb.lol. By default, it requests a new snapshot every five seconds and backs off when rate-limited. Panning changes the area it requests. Map and radar use the same positions. The green sweep is a visual effect.

**LIVE** with a steady green dot means the online feed is working, even if it reports an empty sky. After two missed polls or 75 seconds without an update, the app uses **ANTENNA** with a steady green dot when the receiver has fresh positions. If neither source is available, **LIVE** with a blinking green dot indicates 12 simulated flights near home. **Status → Plane feed** identifies these as simulated. Real traffic automatically replaces the examples when a source recovers. Choose **Antenna only** to test reception without any simulated or online flights.

The [simulated flights](../flightscope/sources/demo.py) repeat every five minutes. Their callsigns, registrations and routes are fictional pairings. Near San Francisco, all 12 flight cards use the bundled airport data. Elsewhere they show heading and distance. They never request routes or photos online.

[Route lookups](../flightscope/routes.py) use adsbdb and adsb.im. Callsigns can be reused, so the app checks whether a route fits the reported position and can try the local route database. If it can't find a plausible match, the card shows distance and direction. The short arrow follows the aircraft's track when known. Flight times on the detail screen are estimates.

With a receiver installed, [readsb](../flightscope/sources/readsb.py) supplies local positions when the network feed is down. The [offline database](../flightscope/offlinedb.py) uses wiedehopf/tar1090-db and VRS standing data to look up aircraft and routes. It refreshes weekly while online. Optional [Planespotters photos](../flightscope/photos.py) require a contact address in Settings and an app restart.

## Satellites

[Space](../flightscope/sources/orbits.py) uses [CelesTrak](https://celestrak.org/NORAD/elements/) orbital elements and [Skyfield](https://rhodesmill.org/skyfield/earth-satellites.html) to calculate positions and passes from the configured home location. The catalog includes the ISS, Tiangong, Hubble and a selection of science and weather satellites.

Opening Space checks for recent station, science and weather data. The app refreshes it every six hours while in use and skips elements more than seven days from their epoch. Passes reach at least 10° above the horizon. The times depend on the device clock and time zone. Daylight, Earth's shadow, terrain and clouds can prevent a sighting.

## Maps and fonts

The Bay Area relief and world map ship with the app. Only the Bay Area build script downloads tiles. To rebuild that chart from the repo root, run

```sh
uv run --with pygame-ce --with numpy --with scipy --with mapbox-vector-tile python tools/build_bay.py
```

- Bay Area map from [OpenFreeMap](https://openfreemap.org/) and [© OpenMapTiles](https://openmaptiles.org/). Data from [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) under the [Open Database License](https://opendatacommons.org/licenses/odbl/1-0/).
- Relief from [Terrain Tiles on AWS](https://registry.opendata.aws/terrain-tiles/) ([source credits](https://github.com/tilezen/joerd/blob/master/docs/attribution.md)). US 3DEP, GMTED2010 and SRTM terrain data courtesy of the U.S. Geological Survey. ETOPO1 data courtesy of NOAA.
- The [world map builder](../tools/build_world.py) uses [Natural Earth](https://www.naturalearthdata.com/) GeoJSON and [OurAirports](https://ourairports.com/data/) airport data from a local `data/` directory. The raw downloads are excluded from Git.
- Nunito is distributed under the SIL Open Font License. See the licenses for the [screen fonts](../flightscope/fonts/OFL.txt) and the [case lettering](../case/fonts/OFL.txt).

## Offline tests

The map and radar screenshots use sample traffic. You can test the interface and orbital calculations without a receiver or display.

```sh
uv run --python 3.12 --with pygame-ce --with numpy --with skyfield python -m unittest discover -s tests
```
