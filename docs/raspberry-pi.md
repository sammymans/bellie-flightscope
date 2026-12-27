# First boot on a Raspberry Pi 4B

Start with the Pi, a 32 GB microSD, the Waveshare 4.3-inch 800 × 480 DSI touchscreen and a [Pi 4 USB-C supply](https://www.raspberrypi.com/documentation/computers/getting-started.html#power-supply). Leave the battery HAT, GPS and receiver off for the first test. Flightscope can use Wi-Fi and starts at South Park Commons in San Francisco.

Clone this repository on **your laptop** before deploying:

```sh
git clone https://github.com/sammymans/bellie-flightscope.git
cd bellie-flightscope
```

## 1. Get the Pi online

In [Raspberry Pi Imager](https://www.raspberrypi.com/documentation/computers/imager.html), choose Raspberry Pi 4 and Raspberry Pi OS Lite (64-bit). Set the hostname to `flightscope`, choose a username and password, set your Wi-Fi and time zone, and enable SSH. Use the username and password from that Imager setup; sudo may ask for the password. If you have an SSH key on your laptop, choose **Use public key authentication** and select its `.pub` file. Writing erases the selected card. Check the target, write, verify and eject.

With power disconnected, insert the card and connect the [display ribbon](https://www.waveshare.com/wiki/4.3inch_DSI_LCD) to **DISPLAY**. Power on and give it a few minutes. From your laptop on the same network, run

```sh
ssh <username>@flightscope.local
cat /sys/class/graphics/fb0/virtual_size
```

Use the username you set in Imager. Expect `800,480`. A text login is normal on Lite. If the panel stays blank, confirm the exact model. For the [Waveshare 4.3-inch 800 × 480 panel](https://github.com/raspberrypi/firmware/blob/master/boot/overlays/README), edit `/boot/firmware/config.txt` on the Pi. Set `display_auto_detect=0`, keep `dtoverlay=vc4-kms-v3d`, and add `dtoverlay=vc4-kms-dsi-waveshare-800x480` once under `[all]`. Reboot after changes.

## 2. Start Flightscope

Back in the cloned repo on **your laptop**, run

```sh
./tools/deploy.sh --setup <username>@flightscope.local
```

This installs system packages and [Python dependencies](../requirements.txt) on the Pi, copies the app and enables automatic startup for that Imager user. If sudo asks for a password, enter the password from Imager. For a different address, use `<username>@<ip-address>`. Later, run `./tools/deploy.sh <username>@flightscope.local` for code updates. Deployment mirrors the app directory, replacing edits inside `~/flightscope/flightscope/` on the Pi.

If SSH or sudo fails, the script prints the username to use and asks for the Imager password.

Tap a plane, zoom, pan and recenter. Check Radar and Space from the status menu. Reboot once to check automatic startup. If the app fails to start, run

```sh
ssh <username>@flightscope.local 'journalctl -u flightscope -b -n 40 --no-pager'
```

## 3. Add the optional hardware

Shut down and disconnect power before changing GPIO, display or battery wiring. Test each addition in **Status** by opening the top-left menu and holding **Home** for three seconds.

The handheld case is built for the **Adafruit Ultimate GPS**. Use that same board here.

| Part | Check |
| --- | --- |
| [Adafruit Ultimate GPS](https://www.adafruit.com/product/746) over GPIO | This is the GPS in the [case](../case/README.md): 25.5 × 35 mm board, ceramic patch, UART. [Enable the serial port](https://www.raspberrypi.com/documentation/computers/configuration.html#configure-uarts) and disable its login console. The app reads `/dev/serial0` at 9600 baud when that port is free and no USB GPS is detected. Face the ceramic patch skyward. **Status** shows reception and the number of satellites in use. |
| FlightAware Pro Stick Plus and 1090 MHz antenna | Install and configure [readsb](https://github.com/wiedehopf/readsb) separately. It should write `/run/readsb/aircraft.json`. Use **Antenna only** to test reception, then switch back to **Wi-Fi feed**. |
| [Waveshare UPS HAT (D)](https://www.waveshare.com/wiki/UPS_HAT_%28D%29) and two matching 21700 cells | Enable I²C. Check battery level and charging status under **Power** before fitting the [case](../case/README.md). |

**LIVE** with a steady green dot means online aircraft data. A blinking green dot means simulated traffic. Positioning is independent of the [aircraft feed](data.md).

In GPS mode, **GPS searching** means the map is waiting for a fix. On the first fix, the map centers on your blue dot unless you've panned or chosen **Home**. Tap the crosshair below the zoom buttons to recenter as soon as a fix is available. With no GPS attached, recenter returns to the configured home.

**Settings → Map position → Fix at home** shows a stationary ring at the saved home and makes the crosshair return there at the current zoom. This choice survives restarts. **Switch to GPS** resumes GPS positioning without changing home. The separate **Home → Use GPS** button replaces the saved coordinates.

Use **Power → Shut down** before cutting power to a writable SD card.
