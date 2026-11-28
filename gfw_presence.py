"""
Historical AIS from Global Fishing Watch: where AIS ships were, hour by hour.

GFW does not give per-ship tracks in this API, but for every hour and every 0.01-degree cell
(~1.1 x 0.7 km) it gives how many AIS ships were there, their flag and, with a filter, their
speed bucket. Data arrives about 4 days after real time.

Requests go per exclusive economic zone when the area has them (area.eez), otherwise for the area's
box widened by PAD_DEG, so ships about to enter or just leaving are included. Cached per day in
output/<key>/gfw/.
"""

import json
import math
import os
from datetime import datetime, timedelta

import requests

import gfw_api as gfw
import ship_detect as sd

PAD_DEG = (0.9, 0.6)
SPEED_BUCKETS = [("<2", 2), ("2-4", 4), ("4-6", 6), ("6-10", 10), ("10-15", 15), ("15-25", 25), (">25", 35)]


def _box(area):
    w, s, e, n = area.work_bbox
    dx, dy = PAD_DEG
    w, s, e, n = w - dx, s - dy, e + dx, n + dy
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def fetch_day_speed(day, area):
    """Hourly AIS presence cells for one day, each tagged with its speed bucket (knots)."""
    name = f"eez{'+'.join(area.eez)}" if area.eez else "box"
    path = area.path("gfw", f"{name}_{day}_speed.json")
    if os.path.exists(path):
        return json.load(open(path))
    nxt = (datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat()
    regions = [{"region-id": e, "region-dataset": "public-eez-areas"} for e in area.eez] or [None]
    out = []
    for (bucket, vmax), region in [(b, r) for b in SPEED_BUCKETS for r in regions]:
        params = {"datasets[0]": "public-global-presence:latest", "date-range": f"{day},{nxt}", "format": "JSON",
                  "filters[0]": f"speed IN ('{bucket}')", "spatial-resolution": "HIGH",
                  "temporal-resolution": "HOURLY", "group-by": "FLAG"}
        if region:
            r = sd.retry(requests.get, f"{gfw.API}/4wings/report", headers=gfw.headers(), timeout=300,
                         params={**params, **region})
        else:
            r = sd.retry(requests.post, f"{gfw.API}/4wings/report", headers=gfw.headers(), timeout=300,
                         params=params, json={"geojson": _box(area)})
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


def port_visits(area, start, end):
    """GFW port visits around the area over the period: ship name, flag, type, MMSI, port and times.
    The position of a visit is the port's, not the ship's, so a visit names candidates for a radar
    ship of the same flag rather than pinpointing it."""
    path = area.path("gfw", f"port_visits_{start}_{end}.json")
    if os.path.exists(path):
        return json.load(open(path))
    first = (datetime.fromisoformat(start) - timedelta(days=1)).date().isoformat()
    last = (datetime.fromisoformat(end) + timedelta(days=1)).date().isoformat()
    body = {"datasets": ["public-global-port-visits-events:latest"], "startDate": first, "endDate": last,
            "geometry": _box(area)}
    out, offset = [], 0
    while True:
        r = sd.retry(requests.post, f"{gfw.API}/events", headers=gfw.headers(), timeout=120,
                     params={"limit": 200, "offset": offset}, json=body)
        if r.status_code not in (200, 201):
            raise SystemExit(f"GFW port visits: HTTP {r.status_code} {r.text[:200]}")
        j = r.json()
        for ev in j.get("entries", []):
            v, pv = ev.get("vessel") or {}, ev.get("port_visit") or {}
            port = (pv.get("intermediateAnchorage") or pv.get("startAnchorage") or {}).get("name")
            out.append({"name": v.get("name"), "flag": v.get("flag"), "type": v.get("type"), "mmsi": v.get("ssvid"),
                        "port": port, "start": ev["start"], "end": ev["end"]})
        offset = j.get("nextOffset")
        if not offset or len(out) >= j.get("total", 0):
            break
    json.dump(out, open(path, "w"))
    return out

