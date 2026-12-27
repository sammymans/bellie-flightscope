"""Read NMEA from a USB GPS or the Pi's spare UART, without gpsd."""
from __future__ import annotations
import calendar, os, subprocess, threading, time
from pathlib import Path

try:
    import serial
    from serial.tools.list_ports import comports
except ImportError:
    serial = comports = None

def _detect_port() -> str | None:
    # The GT-U7's native USB interface normally appears as a u-blox 7.
    # Don't open unrelated USB serial devices just to see what they send.
    for port in comports():
        if port.vid is None: continue
        label = (port.description or "").lower()
        if port.vid == 0x1546 or any(s in label for s in ("gt-u7", "u-blox", "gps", "gnss")):
            return port.device
    uart = Path("/dev/serial0")
    if uart.exists():
        consoles = Path("/sys/class/tty/console/active").read_text().split()
        if uart.resolve().name not in consoles:
            return str(uart)
    return None

def _deg(v: str, hemi: str) -> float | None:
    """NMEA ddmm.mmmm / dddmm.mmmm -> signed degrees."""
    if not v or "." not in v: return None
    i = v.index(".") - 2
    d = float(v[:i]) + float(v[i:]) / 60.0
    return -d if hemi in ("S", "W") else d

def _nmea_ok(line: str) -> bool:
    """'$...*hh' with the right XOR checksum. UART noise (boot, a loose wire) gives torn or garbled sentences."""
    body, star, cs = line[1:].rpartition("*")
    if not star or len(cs) < 2: return False
    x = 0
    for ch in body: x ^= ord(ch)
    try: return int(cs[:2], 16) == x
    except ValueError: return False

class GpsSource:
    name = "gps"

    def __init__(self, cfg, port=None, baud=9600):
        self._preferred = port
        self.port, self.baud = port, baud
        self.present = False            # the port opened
        self.talking = False            # sentences are arriving (wired up right)
        self.fix = False; self.lat = None; self.lon = None; self.sats = 0; self.hdop = None
        self.speed_kt = 0.0; self.course = None
        self.updated = 0.0; self.sentences = 0; self.bad = 0; self.error = None
        self._sky: dict[tuple, tuple] = {}     # (system, sat) -> (snr or None, time) from GSV: what it can see/hear
        self._clock_set_at = 0.0
        self._stop = threading.Event()
        if serial is None: self.error = "pyserial missing"; return
        threading.Thread(target=self._run, name="gps", daemon=True).start()

    def stop(self): self._stop.set()

    def here(self):
        """(lat, lon) if we have a fix that's less than a minute old."""
        return (self.lat, self.lon) if self.fix and time.time() - self.updated < 60 else None

    def _run(self):
        while not self._stop.is_set():
            try:
                self.port = self._preferred or _detect_port()
                if not self.port:
                    self.error = None
                    self._stop.wait(3)
                    continue
                with serial.Serial(self.port, self.baud, timeout=2) as s:
                    self.present = True; self.error = None; last = time.monotonic()
                    report_at = last + 8
                    while not self._stop.is_set():
                        line = s.readline().decode("ascii", "ignore").strip()
                        if time.monotonic() - last > 10:
                            self.talking = self.fix = False
                            # Check for a newly plugged USB receiver on an idle UART.
                            if not self._preferred and self.port == "/dev/serial0": break
                        if not line.startswith("$"): continue
                        if not _nmea_ok(line): self.bad += 1; continue
                        if not self.talking:
                            print(f"gps: receiving NMEA on {self.port}", flush=True)
                        last = time.monotonic(); self.talking = True
                        self.sentences += 1
                        had_fix = self.fix
                        try: self._parse(line)
                        except (ValueError, IndexError): self.bad += 1
                        if self.fix and not had_fix:
                            print("gps: fix acquired", flush=True)
                        elif had_fix and not self.fix:
                            print("gps: fix lost", flush=True)
                        if not self.fix and last >= report_at:
                            # Allow remote reception checks without logging any coordinates.
                            print(f"gps: waiting for a fix, {self.sats} in use, {self.signal_text()}", flush=True)
                            report_at = last + 60
            except Exception as e:
                self.error = str(e)[:60]
            self.present = self.talking = self.fix = False
            self.sats = 0
            self._sky.clear()
            self._stop.wait(3)

    def _parse(self, line):
        body = line[1:].split("*")[0]; f = body.split(",")
        tag = f[0][2:]                                                  # GP/GN/GL prefix -> RMC, GGA
        if tag == "RMC" and len(f) >= 9:
            ok = f[2] == "A"; la, lo = _deg(f[3], f[4]), _deg(f[5], f[6])
            if ok and la is not None and lo is not None:
                self.lat, self.lon, self.fix, self.updated = la, lo, True, time.time()
                try: self.speed_kt = float(f[7] or 0); self.course = float(f[8]) if f[8] else None
                except ValueError: pass
                if len(f) >= 10: self._set_clock(f[1], f[9])
            elif not ok: self.fix = False
        elif tag == "GSV" and len(f) >= 4:
            now = time.time()
            for i in range(4, len(f) - 3, 4):                           # 4 per sentence: id, elevation, azimuth, SNR
                if f[i]:
                    try: self._sky[(f[0][:2], f[i])] = (int(f[i + 3]) if f[i + 3] else None, now)
                    except ValueError: pass
        elif tag == "GGA" and len(f) >= 9:
            try: self.sats = int(f[7] or 0); self.hdop = float(f[8]) if f[8] else None
            except ValueError: pass

    def _set_clock(self, hms: str, dmy: str):
        """Use GPS time for satellite predictions when network time is unavailable."""
        if os.path.exists("/run/systemd/timesync/synchronized") or time.time() - self._clock_set_at < 600: return
        try:
            gps = calendar.timegm((2000 + int(dmy[4:6]), int(dmy[2:4]), int(dmy[0:2]), int(hms[0:2]), int(hms[2:4]), int(float(hms[4:]))))
        except (ValueError, IndexError): return
        self._clock_set_at = time.time()
        if abs(gps - time.time()) > 30:
            r = subprocess.run(["sudo", "-n", "date", "-u", "-s", f"@{gps}"], capture_output=True, text=True)
            print(f"gps: clock set from GPS ({'ok' if r.returncode == 0 else r.stderr.strip()[:60]})", flush=True)

    def sky(self) -> tuple[int, int, int | None]:
        """(satellites in view, how many it actually hears, best signal in dB) over the last 10 s."""
        now = time.time(); items = list(self._sky.items())               # one atomic copy: the GPS thread writes it
        for k, (_, t) in items:
            if now - t > 10: self._sky.pop(k, None)
        live = [v for _, (v, t) in items if now - t <= 10]; snrs = [v for v in live if v]
        return len(live), len(snrs), max(snrs) if snrs else None

    def signal_text(self) -> str:
        if not self.talking: return "—"
        seen, heard, best = self.sky()
        if not heard: return f"hears none yet  ·  {seen} in view" if seen else "hears none yet"
        word = "good" if heard >= 6 and best >= 35 else "OK" if heard >= 4 and best >= 28 else "weak - needs sky"
        return f"hears {heard} of {seen}  ·  best {best} dB  ·  {word}"

    def status(self) -> str:
        if serial is None: return "no pyserial"
        if not self.present: return "GPS port unavailable" if self.error else "waiting for GPS receiver"
        if not self.talking: return "waiting for GPS data"
        if self.here() is None: return f"waiting for a fix · {self.sats} satellites"
        return f"{self.lat:.4f}, {self.lon:.4f} · {self.sats} satellites"
