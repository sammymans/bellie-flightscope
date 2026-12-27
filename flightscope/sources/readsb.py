"""Local receiver: readsb's aircraft.json. Zero-cost when readsb isn't running."""
from __future__ import annotations
import json, os, time

class ReadsbSource:
    name = "local"

    def __init__(self, cfg):
        self.path = cfg.readsb_json
        self.stamp = 0.0
        self._rows: list[dict] = []

    @property
    def present(self) -> bool:
        return os.path.exists(self.path)

    @property
    def ok(self) -> bool:
        return bool(self._rows) and 0 <= time.time() - self.stamp < 10

    def refresh(self):
        try:
            m = os.stat(self.path).st_mtime
            if m != self.stamp:
                with open(self.path) as fh:
                    d = json.load(fh)
                self._rows = [r for r in d.get("aircraft") or []
                              if r.get("lat") is not None and r.get("lon") is not None
                              and (r.get("seen_pos") or 0) < 75]
                self.stamp = m
        except (OSError, ValueError):
            self._rows = []
            self.stamp = 0.0

    def snapshot(self) -> list[dict]:
        return list(self._rows)
