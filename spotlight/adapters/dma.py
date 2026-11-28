"""
Detailed AIS from the Danish Maritime Authority's free historical archive (Danish waters).

Every received AIS message of a day, with its UTC time to the second, MMSI, position, speed,
course, and the ship's own static claims (IMO, name, ship type, length, draught, destination).
This is what Global Fishing Watch's hourly cells cannot give: where an identified ship was at the
minute of a radar image.

    extract(day, bbox)        stream the day's zip and keep the messages inside bbox
    tracks(rows)              messages grouped per MMSI, in time order, with static claims
    position_at(track, t)     a ship's position at time t, interpolated between the two nearest
                              reports, or None when they are too far apart in time

Archive: http://aisdata.ais.dk (files aisdk-YYYY-MM-DD.zip, about 0.6 GB, published ~3 days later).
"""

import csv
import gzip
import io
import math
import os
import zipfile
from datetime import datetime

import requests

ARCHIVE = "http://aisdata.ais.dk.s3.eu-central-1.amazonaws.com"
FIELDS = {"# Timestamp": "t", "MMSI": "mmsi", "Latitude": "lat", "Longitude": "lon", "SOG": "sog", "COG": "cog",
          "Heading": "heading", "Navigational status": "status", "IMO": "imo", "Callsign": "callsign",
          "Name": "name", "Ship type": "ship_type", "Cargo type": "cargo", "Length": "length", "Width": "width",
          "Draught": "draught", "Destination": "destination", "Type of mobile": "mobile",
          "Type of position fixing device": "fix"}
MAX_GAP_S = 600


def download(day, folder="output/dma"):
    path = os.path.join(folder, f"aisdk-{day}.zip")
    if os.path.exists(path):
        return path
    os.makedirs(folder, exist_ok=True)
    part = f"{path}.{os.getpid()}.part"
    with requests.get(f"{ARCHIVE}/aisdk-{day}.zip", stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(part, "wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
    os.replace(part, path)
    return path


def extract(day, bbox, key, folder="output/dma"):
    """Messages of the day inside bbox (west, south, east, north), cached as a gzipped CSV."""
    out = os.path.join(folder, f"{key}_{day}.csv.gz")
    if os.path.exists(out):
        return out
    w, s, e, n = bbox
    with zipfile.ZipFile(download(day, folder)) as z:
        name = next(x for x in z.namelist() if x.endswith(".csv"))
        part = f"{out}.{os.getpid()}.part"
        with z.open(name) as raw, gzip.open(part, "wt", newline="") as fh:
            reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8", errors="replace"))
            writer = csv.DictWriter(fh, fieldnames=list(FIELDS.values()))
            writer.writeheader()
            for row in reader:
                try:
                    lat, lon = float(row["Latitude"]), float(row["Longitude"])
                except (TypeError, ValueError):
                    continue
                if s <= lat <= n and w <= lon <= e:
                    writer.writerow({v: row.get(k, "") for k, v in FIELDS.items()})
    os.replace(part, out)
    return out


def _time(text):
    return datetime.strptime(text, "%d/%m/%Y %H:%M:%S")


def _num(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def tracks(path):
    """Per MMSI: time-ordered position reports (one per second; several receivers repeat a message)
    and the latest non-empty static claims."""
    out = {}
    with gzip.open(path, "rt", newline="") as fh:
        for row in csv.DictReader(fh):
            m = row["mmsi"]
            if not m or not m.isdigit() or len(m) != 9:
                continue
            v = out.setdefault(m, {"mmsi": m, "reports": [], "claims": {}})
            t = _time(row["t"])
            v["reports"].append((t, float(row["lat"]), float(row["lon"]), _num(row["sog"]), _num(row["cog"])))
            for k in ("imo", "name", "callsign", "ship_type", "cargo", "length", "width", "draught", "destination", "mobile"):
                val = (row.get(k) or "").strip()
                if val and val.lower() not in ("unknown", "undefined", "unknown value"):
                    v["claims"][k] = val
    for v in out.values():
        v["reports"].sort()
        v["reports"] = [r for k, r in enumerate(v["reports"]) if k == 0 or r[0] != v["reports"][k - 1][0]]
    return out


def position_at(track, t, max_gap_s=MAX_GAP_S):
    """(lat, lon, seconds to the nearest report) at time t, interpolated between the reports just
    before and after t; None when t is not bracketed by reports within max_gap_s."""
    reps = track["reports"]
    lo, hi = 0, len(reps)
    while lo < hi:
        mid = (lo + hi) // 2
        if reps[mid][0] < t:
            lo = mid + 1
        else:
            hi = mid
    before = reps[lo - 1] if lo > 0 else None
    after = reps[lo] if lo < len(reps) else None
    if before and after:
        span = (after[0] - before[0]).total_seconds()
        if span > 2 * max_gap_s:
            return None
        f = 0 if span == 0 else (t - before[0]).total_seconds() / span
        nearest = min((t - before[0]).total_seconds(), (after[0] - t).total_seconds())
        return before[1] + f * (after[1] - before[1]), before[2] + f * (after[2] - before[2]), nearest
    one = before or after
    if one and abs((one[0] - t).total_seconds()) <= max_gap_s and (one[3] or 0) < 0.5:
        return one[1], one[2], abs((one[0] - t).total_seconds())
    return None


def report_interval(track):
    """Median seconds between consecutive position reports."""
    gaps = sorted((b[0] - a[0]).total_seconds() for a, b in zip(track["reports"], track["reports"][1:]))
    return gaps[len(gaps) // 2] if gaps else None
