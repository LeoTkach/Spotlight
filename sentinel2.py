"""
Sentinel-2 close-ups of radar ships: the nearest cloud-free optical image of the spot.

Sentinel-2 passes in the late morning (about 11:40 UTC over Ireland, 09:45 UTC over the Gulf of
Finland), hours away from a Sentinel-1 pass: a ship at anchor is still there, a moving ship is
not. Clouds hide the sea on many days, so a close-up is only made when the spot is clear.
"""

from datetime import datetime, timedelta

import numpy as np
import rasterio
from PIL import Image
from rasterio.warp import transform
from rasterio.windows import from_bounds
from shapely.geometry import Point, shape

import ship_detect as sd

MAX_HOURS = 36
HALF_M = 600
MAX_CLOUD = 0.2
CLOUD_CLASSES = [3, 8, 9, 10]
SIZE_PX = 240


def scenes(cat, bbox, start, end):
    """Sentinel-2 L2A scenes over the box from a day and a half before start to after end."""
    first = (datetime.fromisoformat(start) - timedelta(hours=MAX_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    last = (datetime.fromisoformat(end) + timedelta(days=1, hours=MAX_HOURS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return sd.search(cat, collections=["sentinel-2-l2a"], bbox=list(bbox), datetime=f"{first}/{last}")


def _read(href, lat, lon, bands=None):
    with rasterio.open(href) as ds:
        (x,), (y,) = transform("EPSG:4326", ds.crs, [lon], [lat])
        win = from_bounds(x - HALF_M, y - HALF_M, x + HALF_M, y + HALF_M, ds.transform)
        return ds.read(bands, window=win, boundless=True, fill_value=0)


def chip(items, lat, lon, t, out_jpg):
    """Writes the clearest close-up of (lat, lon) taken within MAX_HOURS of t to out_jpg.
    Returns its time, hours from t, satellite and cloud share, or None if every image is cloudy."""
    candidates = []
    for it in items:
        ti = datetime.fromisoformat(it.properties["datetime"].replace("Z", "+00:00"))
        dt = (ti - t).total_seconds() / 3600
        if abs(dt) <= MAX_HOURS and shape(it.geometry).contains(Point(lon, lat)):
            candidates.append((abs(dt), dt, it))
    for _, dt, it in sorted(candidates, key=lambda c: c[0]):
        try:
            scl = sd.retry(_read, it.assets["SCL"].href, lat, lon, 1)
        except Exception:
            continue
        valid = scl > 0
        if valid.mean() < 0.9:
            continue
        cloud = float(np.isin(scl[valid], CLOUD_CLASSES).mean())
        if cloud > MAX_CLOUD:
            continue
        rgb = np.moveaxis(sd.retry(_read, it.assets["visual"].href, lat, lon), 0, -1).astype("float32")
        lo, hi = np.percentile(rgb, 1), np.percentile(rgb, 99.7)
        rgb = np.clip((rgb - lo) / max(hi - lo, 1) * 255, 0, 255).astype("uint8")
        Image.fromarray(rgb).resize((SIZE_PX, SIZE_PX), Image.LANCZOS).save(out_jpg, quality=82)
        return {"t": it.properties["datetime"][:16] + "Z", "dt_h": round(dt, 1), "sat": it.id[:3],
                "cloud": round(cloud, 2)}
    return None
