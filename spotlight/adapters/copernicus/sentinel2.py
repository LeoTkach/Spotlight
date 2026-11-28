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

from spotlight.pipeline import detect as sd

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


USABLE_HOURS = 0.5
KNOT_KM_H = 1.852


def usefulness(dt_h):
    """Sentinel-2 and Sentinel-1 never image at the same moment: a crop taken more than half an hour
    away cannot confirm or exclude a vessel at the radar time, only show the place."""
    return "context_only" if abs(dt_h) <= USABLE_HOURS else "temporally_unusable"


def chip(items, lat, lon, t, out_jpg):
    """Writes the clearest close-up of (lat, lon) taken within MAX_HOURS of t to out_jpg.
    Returns its time, hours from t, satellite, cloud share and usefulness state, or the state
    'target_clouded' / 'no_scene' when there is no clear image of the spot."""
    candidates = []
    for it in items:
        ti = datetime.fromisoformat(it.properties["datetime"].replace("Z", "+00:00"))
        dt = (ti - t).total_seconds() / 3600
        if abs(dt) <= MAX_HOURS and shape(it.geometry).contains(Point(lon, lat)):
            candidates.append((abs(dt), dt, it))
    clouded = False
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
            clouded = True
            continue
        rgb = np.moveaxis(sd.retry(_read, it.assets["visual"].href, lat, lon), 0, -1).astype("float32")
        lo, hi = np.percentile(rgb, 1), np.percentile(rgb, 99.7)
        rgb = np.clip((rgb - lo) / max(hi - lo, 1) * 255, 0, 255).astype("uint8")
        Image.fromarray(rgb).resize((SIZE_PX, SIZE_PX), Image.LANCZOS).save(out_jpg, quality=82)
        return {"t": it.properties["datetime"][:16] + "Z", "dt_h": round(dt, 1), "sat": it.id[:3],
                "cloud": round(cloud, 2), "state": usefulness(dt)}
    return {"state": "target_clouded" if clouded else "no_scene"}


MAX_AREA_CLOUD = 0.6


def area_image(items, t, tr, shape, out_jpg):
    """Writes the Sentinel-2 image of the whole map area taken nearest to t (within MAX_HOURS) with
    at most MAX_AREA_CLOUD of the area under cloud, on the map's Web Mercator grid tr/shape.
    Returns its time, hours from t, satellite and cloud share, or None."""
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    groups = {}
    for it in items:
        groups.setdefault((it.properties["datetime"][:16], it.id[:3]), []).append(it)
    small = (max(1, shape[0] // 8), max(1, shape[1] // 8))
    small_tr = tr * tr.scale(shape[1] / small[1], shape[0] / small[0])
    candidates = []
    for (when, sat), group in groups.items():
        ti = datetime.fromisoformat(group[0].properties["datetime"].replace("Z", "+00:00"))
        dt = (ti - t).total_seconds() / 3600
        if abs(dt) <= MAX_HOURS:
            candidates.append((abs(dt), dt, when, sat, group))
    for _, dt, when, sat, group in sorted(candidates, key=lambda c: c[0]):
        scl = np.zeros(small, "uint8")
        for it in group:
            try:
                with rasterio.open(it.assets["SCL"].href) as src, WarpedVRT(
                        src, crs="EPSG:3857", transform=small_tr, width=small[1], height=small[0],
                        resampling=Resampling.nearest) as vrt:
                    part = vrt.read(1)
            except Exception:
                continue
            scl = np.where(scl == 0, part, scl)
        valid = scl > 0
        if valid.mean() < 0.9:
            continue
        cloud = float(np.isin(scl[valid], CLOUD_CLASSES).mean())
        if cloud > MAX_AREA_CLOUD:
            continue
        rgb = np.zeros((3, *shape), "uint8")
        for it in group:
            try:
                with rasterio.open(it.assets["visual"].href) as src, WarpedVRT(
                        src, crs="EPSG:3857", transform=tr, width=shape[1], height=shape[0],
                        resampling=Resampling.average) as vrt:
                    part = vrt.read()
            except Exception:
                continue
            empty = rgb.sum(axis=0) == 0
            rgb[:, empty] = part[:, empty]
        img = np.moveaxis(rgb, 0, -1).astype("float32")
        filled = img.sum(axis=-1) > 0
        lo, hi = np.percentile(img[filled], 1), np.percentile(img[filled], 99.5)
        img = np.clip((img - lo) / max(hi - lo, 1) * 255, 0, 255).astype("uint8")
        img[~filled] = 0
        Image.fromarray(img).save(out_jpg, quality=78, optimize=True)
        return {"t": group[0].properties["datetime"][:16] + "Z", "dt_h": round(dt, 1), "sat": sat,
                "cloud": round(cloud, 2), "state": usefulness(dt)}
    return None
