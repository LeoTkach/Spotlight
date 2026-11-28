"""
Ship detection on Sentinel-1 radar images (works through clouds).

Steps:
  1. Load a Sentinel-1 RTC image (VV polarisation) for the area.
  2. Cut out land using the ESA WorldCover land-cover map (+ a safety buffer
     along the coast).
  3. Find pixels much brighter than the sea around them (CFAR-style test).
  4. Group bright pixels into objects -> one object = one ship candidate.
  5. Save a list of ships (CSV + GeoJSON) and a preview picture (PNG).

Data source for this prototype: Microsoft Planetary Computer, which hosts
Copernicus Sentinel-1 and ESA WorldCover as open data (no account needed).

Usage:
  python -m spotlight.cli detect --date 2026-11-24
  python -m spotlight.cli detect --bbox -6.25 53.20 -5.80 53.45 --date 2026-11-24
"""

import argparse
import csv
import json
import os

import numpy as np
import planetary_computer
import pystac_client
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform, transform_bounds
from rasterio.windows import from_bounds
from scipy import ndimage

STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"

os.environ.setdefault("GDAL_HTTP_TIMEOUT", "60")
os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "4")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "3")
os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")

COAST_BUFFER_M = 300
OPEN_WATER_WINDOW_M = 1000
OPEN_WATER_FACTOR = 2.0
FLATS_MAX_DIST_M = 3000
BG_WINDOW_PX = 61
GUARD_WINDOW_PX = 15
K_SIGMA = 6.0
MIN_RATIO = 6.0
MIN_VV = 0.1
MIN_PIXELS = 3
MAX_LENGTH_M = 450
CORE_DB = 10.0
MERGE_RADIUS_M = 150
FRAGMENT_MAX_PX = 10
FRAGMENT_MAX_SHARE = 0.3
PAIR_RADIUS_M = 300
STATIC_RADIUS_M = 100
STATIC_DB_DROP = 6.0
STATIC_MIN_RATIO = 3.0
STATIC_MIN_FRACTION = 0.6
CLUSTER_RADIUS_M = 300
CLUSTER_MIN = 4
NEAR_SHORE_M = 1500
NEAR_SHORE_MIN_PEAK_DB = 5.0
SHIP_NEAR_SHORE = (0.0, 80, 800)


def retry(fn, *args, tries=4, wait=5, **kwargs):
    """Repeat a network call a few times: cloud services sometimes fail for a moment."""
    import time

    for attempt in range(1, tries + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            if attempt == tries:
                raise
            print(f"  network problem ({type(e).__name__}), retry {attempt}/{tries - 1} ...")
            time.sleep(wait * attempt)


def open_catalog():
    return retry(pystac_client.Client.open, STAC_URL, modifier=planetary_computer.sign_inplace)


def search(cat, **kw):
    return retry(lambda: list(cat.search(**kw).items()))


def coverage(item, bbox):
    from shapely.geometry import box, shape

    area = box(*bbox)
    return shape(item.geometry).intersection(area).area / area.area


def find_s1_item(cat, bbox, date):
    """Pick the newest image that covers (almost) the whole area."""
    items = list(
        search(cat, collections=["sentinel-1-rtc"], bbox=bbox, datetime=date)
    )
    if not items:
        raise SystemExit(f"No Sentinel-1 image found for {date} over {bbox}")
    scored = [(coverage(i, bbox), i) for i in items]
    cov, item = max(scored, key=lambda ci: (ci[0] >= 0.95, ci[1].properties["datetime"]))
    print(f"Coverage of the area: {cov:.0%}")
    return item


def find_reference_items(cat, bbox, item, n, days=24):
    """Other full-coverage images from the previous weeks (for the static check)."""
    from datetime import datetime, timedelta

    t = datetime.fromisoformat(item.properties["datetime"].replace("Z", "+00:00"))
    rng = f"{(t - timedelta(days=days)).date()}/{(t - timedelta(hours=1)).isoformat()}"
    refs = [
        i for i in search(cat, collections=["sentinel-1-rtc"], bbox=bbox, datetime=rng)
        if i.id != item.id and coverage(i, bbox) >= 0.95
    ]
    return refs[:n]


def read_s1(item, bbox, band="vv"):
    return retry(_read_s1, item, bbox, band)


def _read_s1(item, bbox, band):
    with rasterio.open(item.assets[band].href) as ds:
        bounds = transform_bounds("EPSG:4326", ds.crs, *bbox)
        win = from_bounds(*bounds, transform=ds.transform).round_offsets().round_lengths()
        data = ds.read(1, window=win, boundless=True, fill_value=ds.nodata).astype("float32")
        tr = ds.window_transform(win)
        nodata = ds.nodata
        crs = ds.crs
    data[(data == nodata) | ~np.isfinite(data) | (data <= 0)] = np.nan
    return data, tr, crs


def read_land_mask(cat, bbox, shape, tr, crs):
    return retry(_read_land_mask, cat, bbox, shape, tr, crs)


def _read_land_mask(cat, bbox, shape, tr, crs):
    """True = land. Built from ESA WorldCover (class 80 = water, 0 = no data/open sea)."""
    land = np.zeros(shape, dtype=bool)
    items = [
        i for i in search(cat, collections=["esa-worldcover"], bbox=bbox)
        if "2021" in i.id
    ]
    for it in items:
        with rasterio.open(it.assets["map"].href) as src:
            with WarpedVRT(src, crs=crs, transform=tr, width=shape[1], height=shape[0],
                           resampling=Resampling.nearest, nodata=0) as vrt:
                wc = vrt.read(1)
        land |= (wc != 0) & (wc != 80)
    return land


STRIP_ROWS = 1024


def _ring_stats(img, valid, size_out, size_in):
    x = np.where(valid, img, 0.0).astype("float64")
    x2 = x * x
    v = valid.astype("float64")

    def box_sum(a, s):
        return ndimage.uniform_filter(a, size=s, mode="constant") * (s * s)

    n = box_sum(v, size_out) - box_sum(v, size_in)
    s1 = box_sum(x, size_out) - box_sum(x, size_in)
    s2 = box_sum(x2, size_out) - box_sum(x2, size_in)
    n = np.maximum(n, 1)
    mean = s1 / n
    var = np.maximum(s2 / n - mean * mean, 0)
    return mean.astype("float32"), np.sqrt(var).astype("float32"), n.astype("float32")


def local_stats(img, valid, size_out, size_in):
    """Mean and std of the sea in a ring (outer window minus inner guard window).
    Computed in strips of rows that overlap by the window, so large areas fit in memory."""
    rows = img.shape[0]
    halo = size_out // 2 + 1
    mean = np.empty(img.shape, "float32")
    std = np.empty(img.shape, "float32")
    n = np.empty(img.shape, "float32")
    for r0 in range(0, rows, STRIP_ROWS):
        r1 = min(rows, r0 + STRIP_ROWS)
        a0, a1 = max(0, r0 - halo), min(rows, r1 + halo)
        m, sd, k = _ring_stats(img[a0:a1], valid[a0:a1], size_out, size_in)
        mean[r0:r1], std[r0:r1], n[r0:r1] = m[r0 - a0:r1 - a0], sd[r0 - a0:r1 - a0], k[r0 - a0:r1 - a0]
    return mean, std, n


def open_water_mask(vv, sea0, pixel_m):
    """True where the surroundings look like open water.

    Tidal flats, sand banks and harbour clutter are much brighter on average
    than open sea, and the land-cover map does not know the tide.
    """
    win = int(round(OPEN_WATER_WINDOW_M / pixel_m)) | 1
    sea_median = np.nanmedian(vv[sea0])
    x = np.where(sea0, np.minimum(vv, 4 * sea_median), 0.0)
    num = ndimage.uniform_filter(x, size=win, mode="constant")
    den = ndimage.uniform_filter(sea0.astype("float32"), size=win, mode="constant")
    local_mean = num / np.maximum(den, 1e-6)
    return local_mean < OPEN_WATER_FACTOR * sea_median


def detect(vv, land, pixel_m):
    dist_m = ndimage.distance_transform_edt(~land).astype("float32")
    dist_m *= pixel_m
    land_buf = dist_m < COAST_BUFFER_M
    sea0 = np.isfinite(vv) & ~land_buf
    sea = sea0 & (open_water_mask(vv, sea0, pixel_m) | (dist_m > FLATS_MAX_DIST_M))
    land_buf = ~sea & np.isfinite(vv)

    clip = np.nanpercentile(vv[sea], 99.5) if sea.any() else 1.0
    bg_img = np.where(sea, np.minimum(vv, clip), np.nan)
    mean, std, n = local_stats(bg_img, sea, BG_WINDOW_PX, GUARD_WINDOW_PX)
    del bg_img

    hit = (
        sea
        & (n > 0.3 * (BG_WINDOW_PX ** 2 - GUARD_WINDOW_PX ** 2))
        & (vv > mean + K_SIGMA * std)
        & (vv > MIN_RATIO * mean)
        & (vv > MIN_VV)
    )
    hit_joined = ndimage.binary_closing(hit, structure=np.ones((3, 3)))
    labels, nlab = ndimage.label(hit_joined, structure=np.ones((3, 3)))
    return labels, nlab, sea, land_buf, dist_m


def objects_to_ships(labels, nlab, vv, tr, crs, pixel_m):
    ships = []
    slices = ndimage.find_objects(labels)
    for idx, sl in enumerate(slices, start=1):
        if sl is None:
            continue
        mask = labels[sl] == idx
        npx = int(mask.sum())
        if npx < MIN_PIXELS:
            continue
        vals = vv[sl][mask]
        core = mask & (np.nan_to_num(vv[sl]) >= np.nanmax(vals) * 10 ** (-CORE_DB / 10))
        cr, cc_ = np.nonzero(core)
        h = (cr.max() - cr.min() + 1) * pixel_m
        w = (cc_.max() - cc_.min() + 1) * pixel_m
        length = float(np.hypot(h, w)) if core.sum() > 1 else pixel_m
        if length > MAX_LENGTH_M:
            continue
        rr, cc = cr, cc_
        axis_deg, elong = None, 1.0
        if len(rr) >= 3:
            cov = np.cov(np.vstack([cc * pixel_m, -rr * pixel_m]))
            vals_e, vecs = np.linalg.eigh(cov)
            if vals_e[0] > 0 or vals_e[1] > 0:
                vx, vy = vecs[:, 1]
                axis_deg = float((90 - np.degrees(np.arctan2(vy, vx))) % 180)
                elong = float(np.sqrt(vals_e[1] / max(vals_e[0], (pixel_m / 2) ** 2 / 12)))
        r = sl[0].start + rr.mean()
        c = sl[1].start + cc.mean()
        x, y = tr * (c + 0.5, r + 0.5)
        lon, lat = transform(crs, "EPSG:4326", [x], [y])
        ships.append({
            "id": len(ships) + 1,
            "lat": round(lat[0], 6),
            "lon": round(lon[0], 6),
            "pixels": npx,
            "length_m_est": round(length),
            "peak_vv_db": round(float(10 * np.log10(np.nanmax(vals))), 1),
            "row": int(r),
            "col": int(c),
            "axis_deg": round(axis_deg) if axis_deg is not None else "",
            "elong": round(elong, 1),
        })
    return ships


GHOST_KM = (4.5, 7.5)
GHOST_ACROSS_M = 600
INCLINATION_DEG = 98.18


def track_heading(lat, orbit_state):
    """Heading of Sentinel-1's ground track at this latitude, degrees from north."""
    a = np.degrees(np.arcsin(np.clip(np.cos(np.radians(INCLINATION_DEG)) / np.cos(np.radians(lat)), -1, 1)))
    return (a % 360) if orbit_state == "ascending" else (180 - a) % 360


def radar_checks(ships, vv, vh, pixel_m, heading_deg):
    """Per ship: contrast in the VH channel (real ships are bright in both channels), and how much
    brighter the strongest return 4.5-7.5 km along the satellite track is (a much brighter source
    there makes the spot a likely azimuth ambiguity, a radar ghost of that source)."""
    rows, cols = vv.shape
    if heading_deg is not None:
        h = np.radians(heading_deg)
        ux, uy = np.sin(h), np.cos(h)
        along = np.arange(GHOST_KM[0] * 1000, GHOST_KM[1] * 1000 + 1, pixel_m * 3)
        across = np.arange(-GHOST_ACROSS_M, GHOST_ACROSS_M + 1, pixel_m * 3)
        A, X = np.meshgrid(np.concatenate([along, -along]), across)
        dcol = ((A * ux + X * uy) / pixel_m).ravel()
        drow = (-(A * uy - X * ux) / pixel_m).ravel()
    for s in ships:
        r, c = s["row"], s["col"]
        s["vh_contrast_db"] = ""
        s["ghost_db"] = ""
        if vh is not None:
            peak = vh[max(r - 2, 0):r + 3, max(c - 2, 0):c + 3]
            ring = vh[max(r - 40, 0):r + 41, max(c - 40, 0):c + 41]
            if np.isfinite(peak).any() and np.isfinite(ring).any():
                s["vh_contrast_db"] = round(float(10 * np.log10(np.nanmax(peak) / max(np.nanmedian(ring), 1e-6))), 1)
        if heading_deg is not None:
            rr = np.clip(np.round(r + drow).astype(int), 0, rows - 1)
            cc = np.clip(np.round(c + dcol).astype(int), 0, cols - 1)
            src = np.nanmax(vv[rr, cc]) if np.isfinite(vv[rr, cc]).any() else np.nan
            if np.isfinite(src) and src > 0:
                s["ghost_db"] = round(float(10 * np.log10(src) - s["peak_vv_db"]), 1)


def merge_fragments(ships):
    """A tall object (lighthouse, big ship) can show up as a big blob plus small
    side pieces: merge the small pieces into it. Two BIG blobs close together are
    two vessels (e.g. ship-to-ship transfer), so they are kept and marked as a pair."""
    ships = sorted(ships, key=lambda s: -s["pixels"])
    kept = []
    for s in ships:
        s.setdefault("pair_with", "")
        host = None
        for k in kept:
            if _metres(s["lat"], s["lon"], k["lat"], k["lon"]) > MERGE_RADIUS_M:
                continue
            if s["pixels"] < FRAGMENT_MAX_PX or s["pixels"] < FRAGMENT_MAX_SHARE * k["pixels"]:
                host = k
                break
        if host is None:
            kept.append(s)
        else:
            host["pixels"] += s["pixels"]
            host["length_m_est"] = max(host["length_m_est"], s["length_m_est"])
            host["peak_vv_db"] = max(host["peak_vv_db"], s["peak_vv_db"])
    for a in kept:
        mates = [str(b["id"]) for b in kept
                 if b is not a and _metres(a["lat"], a["lon"], b["lat"], b["lon"]) <= PAIR_RADIUS_M]
        a["pair_with"] = " ".join(mates)
    kept.sort(key=lambda s: s["id"])
    return kept


class LocalImage:
    """A Sentinel-1 GeoTIFF on disk (e.g. downloaded from Copernicus Data Space by
    fetch_s1_cdse.py). Band 1 = VV backscatter (linear), band 2 = VH."""

    def __init__(self, path, acquired):
        self.path = path
        self.id = os.path.splitext(os.path.basename(path))[0]
        self.properties = {"datetime": acquired}


def read_local_vv(path):
    with rasterio.open(path) as ds:
        data = ds.read(1).astype("float32")
        tr, crs, nodata = ds.transform, ds.crs, ds.nodata
    if nodata is not None:
        data[data == nodata] = np.nan
    data[~np.isfinite(data) | (data <= 0)] = np.nan
    return data, tr, crs


def run_on_item(cat, item, bbox, known=()):
    """Detect ships on one pass. known: objects from known_objects.load(area), loaded before the
    ship search; a radar spot on one of them is that object, not a ship."""
    from spotlight.adapters import known_objects as ko
    if isinstance(item, LocalImage):
        vv, tr, crs = read_local_vv(item.path)
    else:
        vv, tr, crs = read_s1(item, bbox, "vv")
    pixel_m = abs(tr.a)
    land = read_land_mask(cat, bbox, vv.shape, tr, crs)
    labels, nlab, sea, land_buf, dist_m = detect(vv, land, pixel_m)
    ships = merge_fragments(objects_to_ships(labels, nlab, vv, tr, crs, pixel_m))
    vh, heading = None, None
    if not isinstance(item, LocalImage):
        try:
            vh, _, _ = read_s1(item, bbox, "vh")
            if vh.shape != vv.shape:
                vh = None
        except Exception:
            vh = None
        state = item.properties.get("sat:orbit_state")
        if state in ("ascending", "descending"):
            heading = track_heading((bbox[1] + bbox[3]) / 2, state)
    radar_checks(ships, vv, vh, pixel_m, heading)
    del vh
    for s in ships:
        s["status"] = "ship"
        s["seen_other_days"] = 0
        s["dist_to_land_m"] = int(dist_m[s["row"], s["col"]])
        db_min, len_min, off_min = SHIP_NEAR_SHORE
        ship_like = s["peak_vv_db"] >= db_min and s["length_m_est"] >= len_min and s["dist_to_land_m"] >= off_min
        if s["dist_to_land_m"] < NEAR_SHORE_M and s["peak_vv_db"] < NEAR_SHORE_MIN_PEAK_DB and not ship_like:
            s["status"] = "shore"
        s["status_detector"] = s["status"]
        k = ko.match(s["lat"], s["lon"], known, ko.vessel_size(s["length_m_est"], s["peak_vv_db"]))
        s["known"] = ko.label(k) if k else ""
        if k:
            s["status"] = "known"
    return ships, vv, land_buf, nlab


def _metres(lat1, lon1, lat2, lon2):
    """Approximate distance in metres (fine for a few km)."""
    dy = (lat2 - lat1) * 111_320
    dx = (lon2 - lon1) * 111_320 * np.cos(np.radians(lat1))
    return np.hypot(dx, dy)


def bright_on_reference(ref_item, bbox, ships):
    """For each candidate: was the same spot about as bright on this other day?"""
    vv, tr, crs = read_s1(ref_item, bbox, "vv")
    sea_median = np.nanmedian(vv)
    r_px = max(1, int(round(STATIC_RADIUS_M / abs(tr.a))))
    xs, ys = transform("EPSG:4326", crs, [s["lon"] for s in ships], [s["lat"] for s in ships])
    out = []
    for s, x, y in zip(ships, xs, ys):
        c, r = ~tr * (x, y)
        r, c = int(r), int(c)
        patch = vv[max(0, r - r_px): r + r_px + 1, max(0, c - r_px): c + r_px + 1]
        if not patch.size or not np.isfinite(patch).any():
            out.append(False)
            continue
        peak = np.nanmax(patch)
        same_level = 10 * np.log10(peak) >= s["peak_vv_db"] - STATIC_DB_DROP
        out.append(bool(same_level and peak > STATIC_MIN_RATIO * sea_median))
    return out


def flag_static(ships, bright_lists):
    """Fixed objects are bright on most other days; anchored vessels only on some."""
    n = len(bright_lists)
    for i, s in enumerate(ships):
        days = sum(bl[i] for bl in bright_lists)
        s["seen_other_days"] = int(days)
        if n and days / n >= STATIC_MIN_FRACTION and s["status"] == "ship":
            s["status"] = "static"


def flag_clusters(ships):
    """Mark tight groups of candidates (shore clutter, sand banks)."""
    for s in ships:
        near = sum(
            1 for o in ships
            if _metres(s["lat"], s["lon"], o["lat"], o["lon"]) <= CLUSTER_RADIUS_M
        )
        if near >= CLUSTER_MIN and s["status"] == "ship":
            s["status"] = "shore"


def save_outputs(ships, item, out_dir, vv, land_buf):
    os.makedirs(out_dir, exist_ok=True)
    stamp = item.properties["datetime"][:19].replace(":", "")
    base = os.path.join(out_dir, f"ships_{stamp}")

    with open(base + ".csv", "w", newline="") as f:
        cols = ["id", "status", "lat", "lon", "pixels", "length_m_est", "peak_vv_db",
                "dist_to_land_m", "seen_other_days", "pair_with"]
        wr = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(ships)

    gj = {
        "type": "FeatureCollection",
        "properties": {"source": item.id, "acquired": item.properties["datetime"]},
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [s["lon"], s["lat"]]},
                "properties": {k: s.get(k) for k in ("id", "status", "pixels", "length_m_est",
                                                      "peak_vv_db", "dist_to_land_m",
                                                      "seen_other_days", "pair_with")},
            }
            for s in ships
        ],
    }
    with open(base + ".geojson", "w") as f:
        json.dump(gj, f, indent=1)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    db = 10 * np.log10(np.where(vv > 0, vv, 1e-4))
    fig, ax = plt.subplots(figsize=(12, 12 * vv.shape[0] / vv.shape[1]))
    ax.imshow(db, cmap="gray", vmin=-25, vmax=0)
    ax.imshow(np.ma.masked_where(~land_buf, land_buf), cmap="Greens", alpha=0.35, vmin=0, vmax=1)
    colors = {"ship": "red", "static": "deepskyblue", "shore": "orange"}
    for s in ships:
        col = colors.get(s["status"], "red")
        ax.add_patch(plt.Circle((s["col"], s["row"]), 25, fill=False, color=col, lw=1.2))
        if s["status"] == "ship":
            ax.text(s["col"] + 30, s["row"], str(s["id"]), color="yellow", fontsize=8)
    n_ship = sum(s["status"] == "ship" for s in ships)
    ax.set_title(f"{item.id}\n{n_ship} ships (red) | rejected: static objects (blue), "
                 f"shore clutter (orange) | green = land + coast buffer")
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(base + ".png", dpi=150)
    plt.close(fig)
    return base


def main():
    ap = argparse.ArgumentParser(description="Detect ships on a Sentinel-1 radar image")
    ap.add_argument("--bbox", nargs=4, type=float, default=[-6.25, 53.20, -5.80, 53.45],
                    metavar=("W", "S", "E", "N"), help="area in lon/lat (default: Dublin Bay)")
    ap.add_argument("--date", default="2026-11-24", help="YYYY-MM-DD or range A/B")
    ap.add_argument("--out", default="output")
    ap.add_argument("--static-days", type=int, default=6,
                    help="how many earlier images to use for the static-object check (0 = off)")
    ap.add_argument("--tif", help="use a local Sentinel-1 GeoTIFF instead of searching online")
    ap.add_argument("--time", help="acquisition time of --tif, e.g. 2026-11-29T06:38:39Z")
    args = ap.parse_args()

    cat = open_catalog()
    if args.tif:
        if not args.time:
            raise SystemExit("--tif needs --time (acquisition time, UTC)")
        item = LocalImage(args.tif, args.time)
    else:
        item = find_s1_item(cat, args.bbox, args.date)
    print(f"Image: {item.id}  ({item.properties['datetime']})")

    ships, vv, land_buf, nlab = run_on_item(cat, item, args.bbox)
    print(f"Bright objects: {nlab}  ->  candidates after size filter: {len(ships)}")

    if args.static_days and ships:
        refs = find_reference_items(cat, args.bbox, item, args.static_days)
        bright_lists = []
        for r in refs:
            bl = bright_on_reference(r, args.bbox, ships)
            print(f"  reference {r.properties['datetime'][:16]}: "
                  f"{sum(bl)} of {len(ships)} spots bright there too")
            bright_lists.append(bl)
        flag_static(ships, bright_lists)
    flag_clusters(ships)

    base = save_outputs(ships, item, args.out, vv, land_buf)
    counts = {k: sum(s["status"] == k for s in ships) for k in ("ship", "static", "shore")}
    print(f"Result: {counts['ship']} ships | rejected: {counts['static']} static, "
          f"{counts['shore']} shore clutter")
    print(f"Saved: {base}.csv / .geojson / .png")
    for s in ships:
        if s["status"] == "ship":
            print(f"  #{s['id']:>3}  {s['lat']:.5f}, {s['lon']:.5f}  ~{s['length_m_est']} m"
                  f"  peak {s['peak_vv_db']} dB  {s['dist_to_land_m']} m from land")


if __name__ == "__main__":
    main()
