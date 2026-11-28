"""
Historical AIS from Global Fishing Watch: where AIS ships were, hour by hour.

GFW does not give per-ship tracks in this API, but for every hour and every 0.01-degree cell
(~1.1 x 0.7 km) it gives how many AIS ships were there, their flag and, with a filter, their
speed bucket. Data arrives about 4 days after real time.

Requests go per exclusive economic zone (area.eez) and are cached per day in output/<key>/gfw/.
"""

import json
import math
import os
from datetime import datetime, timedelta

import requests

import gfw_api as gfw
import ship_detect as sd

SPEED_BUCKETS = [("<2", 2), ("2-4", 4), ("4-6", 6), ("6-10", 10), ("10-15", 15), ("15-25", 25), (">25", 35)]


def fetch_day_speed(day, area):
    """Hourly AIS presence cells for one day, each tagged with its speed bucket (knots)."""
    path = area.path("gfw", f"eez{'+'.join(area.eez)}_{day}_speed.json")
    if os.path.exists(path):
        return json.load(open(path))
    nxt = (datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat()
    out = []
    for (bucket, vmax), eez in [(b, e) for b in SPEED_BUCKETS for e in area.eez]:
        r = sd.retry(requests.get, f"{gfw.API}/4wings/report", headers=gfw.headers(), timeout=300, params={
            "datasets[0]": "public-global-presence:latest", "date-range": f"{day},{nxt}", "format": "JSON",
            "region-id": eez, "region-dataset": "public-eez-areas", "filters[0]": f"speed IN ('{bucket}')",
            "spatial-resolution": "HIGH", "temporal-resolution": "HOURLY", "group-by": "FLAG"})
        if r.status_code != 200:
            raise SystemExit(f"GFW {day} {bucket}: HTTP {r.status_code} {r.text[:200]}")
        for row in gfw.flatten_entries(r.json()):
            row["speed"] = bucket
            row["vmax_kn"] = vmax
            out.append(row)
    json.dump(out, open(path, "w"))
    return out


def seg_dist(p, a, b):
    """Metres from point p to segment a-b, and the segment length (local flat approximation)."""
    k = math.cos(math.radians(p[0]))
    ax, ay = (a[1] - p[1]) * 111320 * k, (a[0] - p[0]) * 111320
    bx, by = (b[1] - p[1]) * 111320 * k, (b[0] - p[0]) * 111320
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, -(ax * dx + ay * dy) / L))
    return math.hypot(ax + t * dx, ay + t * dy), math.sqrt(L)
