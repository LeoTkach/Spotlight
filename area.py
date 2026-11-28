"""
A sea area to search: the one parameter every step of the pipeline takes.

    Area(key="gof", name="Gulf of Finland", bbox=(24.6, 59.65, 25.4, 59.95), eez=("5676", "5675"))

key   short id: folder names (output/<key>/, site/areas/<key>/) and the map address (#key)
name  shown on the map
bbox  west, south, east, north in degrees
eez   Marine Regions ids of the exclusive economic zones the area touches; Global Fishing Watch
      gives historical AIS per zone. Without them AIS is asked for the box itself.
margin_km  the pipeline works on the box widened by this much and the map shows only the box, so
      a ship just outside the edge still takes part in the AIS pairing
"""

import math
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Area:
    key: str
    name: str
    bbox: tuple
    eez: tuple = ()
    margin_km: float = 0

    @property
    def work_bbox(self):
        """The box the pipeline works on: bbox widened by margin_km on every side."""
        w, s, e, n = self.bbox
        dy = self.margin_km / 111.32
        dx = dy / math.cos(math.radians((s + n) / 2))
        return (w - dx, s - dy, e + dx, n + dy)

    def contains(self, lat, lon):
        w, s, e, n = self.bbox
        return s <= lat <= n and w <= lon <= e

    @property
    def out(self):
        """Downloaded data and intermediate results of this area (not in git)."""
        return os.path.join("output", self.key)

    def path(self, *parts):
        """A file inside the area's output folder; its folder is created if needed."""
        p = os.path.join(self.out, *parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        return p
