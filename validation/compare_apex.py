"""
Compare our detector (ship_detect.py) with ESA APEx "Ship Detection (S1/S2 Fusion)".

The APEx algorithm (developmentseed/ship_detection, openEO UDP) does:
  - water mask from Sentinel-2:  NDWI = (B03 - B08) / (B03 + B08) > 0.1
    using only Sentinel-2 scenes with cloud cover <= 30 %
  - ship pixel: water AND (VV > 0.3 OR VH > 0.3)   (Sentinel-1, linear backscatter)
  - everything resampled to 50 m with nearest neighbour
  - output: a raster (no list of ships, no size filter)

Here the same rules are re-created on the same data our detector uses, so both
can be compared on identical images. Small differences remain (APEx uses
Sentinel-1 GRD sigma0 on CDSE; we use the RTC gamma0 product), so read this as
"what the APEx rules do", not a bit-exact replay.

Usage:  python -m validation.compare_apex            (needs output/ from python -m spotlight.cli detect)
"""

import csv
import glob
import os
from datetime import datetime, timedelta

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform
from scipy import ndimage

from spotlight.pipeline import detect as sd

BBOX = [-6.25, 53.20, -5.80, 53.45]
import sys
DATES = sys.argv[1:] or ["2026-11-17", "2026-11-21", "2026-11-23"]
APEX_RES_M = 50
APEX_VV_VH_THRESHOLD = 0.3
APEX_NDWI = 0.1
APEX_MAX_CLOUD = 30
MATCH_M = 150
S2_WINDOW_DAYS = 3


def s2_clear_scenes(cat, start, end):
    items = sd.search(cat, collections=["sentinel-2-l2a"], bbox=BBOX, datetime=f"{start}/{end}")
    return [i for i in items if i.properties["eo:cloud_cover"] <= APEX_MAX_CLOUD]


def s2_water_mask(items, shape, tr, crs):
    """NDWI > 0.1 on the 50 m grid; True = water. Several tiles are mosaicked."""
    green = np.full(shape, np.nan, "float32")
    nir = np.full(shape, np.nan, "float32")
    for it in items:
        baseline = float(it.properties.get("s2:processing_baseline", "0") or 0)
        offset = 1000 if baseline >= 4.0 else 0
        for band, arr in (("B03", green), ("B08", nir)):
            with rasterio.open(it.assets[band].href) as src:
                with WarpedVRT(src, crs=crs, transform=tr, width=shape[1], height=shape[0],
                               resampling=Resampling.nearest, nodata=0) as vrt:
                    d = vrt.read(1).astype("float32")
            d[d == 0] = np.nan
            d = (d - offset) / 10000.0
            fill = np.isnan(arr) & np.isfinite(d)
            arr[fill] = d[fill]
    ndwi = (green - nir) / (green + nir)
    return ndwi > APEX_NDWI


def apex_detect(cat, item, s2_items):
    vv10, tr10, crs = sd.read_s1(item, BBOX, "vv")
    vh10, _, _ = sd.read_s1(item, BBOX, "vh")
    step = APEX_RES_M // 10
    vv = vv10[step // 2::step, step // 2::step]
    vh = vh10[step // 2::step, step // 2::step]
    tr = tr10 * tr10.translation(step // 2, step // 2) * tr10.scale(step, step) if False else \
        rasterio.Affine(tr10.a * step, 0, tr10.c + tr10.a * (step // 2),
                        0, tr10.e * step, tr10.f + tr10.e * (step // 2))
    water = s2_water_mask(s2_items, vv.shape, tr, crs)
    hit = water & ((vv > APEX_VV_VH_THRESHOLD) | (vh > APEX_VV_VH_THRESHOLD))
    labels, n = ndimage.label(hit, structure=np.ones((3, 3)))
    pts = []
    for idx, sl in enumerate(ndimage.find_objects(labels), start=1):
        rr, cc = np.nonzero(labels[sl] == idx)
        r, c = sl[0].start + rr.mean(), sl[1].start + cc.mean()
        x, y = tr * (c + 0.5, r + 0.5)
        lon, lat = transform(crs, "EPSG:4326", [x], [y])
        pts.append({"lat": lat[0], "lon": lon[0], "pixels": len(rr), "row": r, "col": c})
    return pts, vv, water, tr


def read_ours(date):
    f = sorted(glob.glob(f"output/ships_{date}T*.csv"))
    if not f:
        raise SystemExit(f"run ship_detect.py --date {date} first")
    with open(f[-1]) as fh:
        rows = list(csv.DictReader(fh))
    for r in rows:
        r["lat"], r["lon"] = float(r["lat"]), float(r["lon"])
    return rows


def nearest(p, others):
    if not others:
        return None, 1e9
    d = [sd._metres(p["lat"], p["lon"], o["lat"], o["lon"]) for o in others]
    i = int(np.argmin(d))
    return others[i], d[i]


def plot(date, vv, water, tr, crs_note, apex_pts, ours, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from rasterio.warp import transform as tf

    fig, ax = plt.subplots(figsize=(12, 12 * vv.shape[0] / vv.shape[1]))
    ax.imshow(10 * np.log10(vv), cmap="gray", vmin=-25, vmax=0)
    ax.imshow(np.ma.masked_where(water, ~water), cmap="Greens", alpha=0.35, vmin=0, vmax=1)
    for p in apex_pts:
        ax.plot(p["col"], p["row"], "s", mfc="none", mec="orange", ms=9, mew=1.2)
    xs, ys = tf("EPSG:4326", crs_note, [o["lon"] for o in ours], [o["lat"] for o in ours])
    inv = ~tr
    for o, x, y in zip(ours, xs, ys):
        c, r = inv * (x, y)
        col = {"ship": "red", "static": "deepskyblue"}.get(o["status"])
        if col:
            ax.plot(c, r, "o", mfc="none", mec=col, ms=13, mew=1.2)
    ax.set_title(f"{date}: orange squares = APEx rules ({len(apex_pts)} objects) | "
                 f"red circles = our ships, blue = our static\n"
                 f"green = NOT water for APEx (land or cloud in the Sentinel-2 mask)")
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(out, dpi=130)
    plt.close(fig)


def main():
    cat = sd.open_catalog()
    os.makedirs("output", exist_ok=True)
    clear_all = s2_clear_scenes(cat, "2026-11-01", "2026-11-26")
    clear_days = sorted({i.properties["datetime"][:10] for i in clear_all})
    print(f"Sentinel-2 scenes with <= {APEX_MAX_CLOUD}% cloud over the area in November: {clear_days}")

    for date in DATES:
        print(f"\n===== {date}")
        item = sd.find_s1_item(cat, BBOX, date)
        t = datetime.fromisoformat(date)
        w0, w1 = (t - timedelta(days=S2_WINDOW_DAYS)).date(), (t + timedelta(days=S2_WINDOW_DAYS)).date()
        near = s2_clear_scenes(cat, w0, w1)
        print(f"APEx, realistic window {w0}..{w1}: {len(near)} usable Sentinel-2 scenes"
              + ("  ->  NO RESULT (no water mask without a clear optical image)" if not near else ""))

        best_day = clear_days[-1] if clear_days else None
        s2_items = [i for i in clear_all if i.properties["datetime"][:10] == best_day]
        apex_pts, vv50, water, tr50 = apex_detect(cat, item, s2_items)
        ours = read_ours(date)
        our_ships = [o for o in ours if o["status"] == "ship"]
        our_static = [o for o in ours if o["status"] == "static"]

        both = [s for s in our_ships if nearest(s, apex_pts)[1] <= MATCH_M]
        only_ours = [s for s in our_ships if nearest(s, apex_pts)[1] > MATCH_M]
        apex_only = [p for p in apex_pts if nearest(p, our_ships + our_static)[1] > MATCH_M]
        apex_static = [p for p in apex_pts if nearest(p, our_static)[1] <= MATCH_M]
        apex_shore = [p for p in apex_only
                      if nearest(p, [o for o in ours if o["status"] == "shore"])[1] <= MATCH_M]

        print(f"APEx best case (water mask from clear {best_day}): {len(apex_pts)} objects")
        print(f"  our ships: {len(our_ships)} | found by both: {len(both)} | "
              f"only ours: {len(only_ours)} | only APEx: {len(apex_only)}")
        print(f"  APEx objects that we classed as fixed objects (lighthouse etc.): {len(apex_static)}")
        print(f"  APEx-only objects that we rejected as shore clutter: {len(apex_shore)}")
        for s in only_ours:
            print(f"    missed by APEx: our #{s['id']} {s['lat']:.4f},{s['lon']:.4f} "
                  f"~{s['length_m_est']} m {s['peak_vv_db']} dB")
        crs = sd.read_s1.__wrapped__ if hasattr(sd.read_s1, "__wrapped__") else None
        with rasterio.open(item.assets["vv"].href) as ds:
            crs = ds.crs
        out = f"output/compare_apex_{date}.png"
        plot(date, vv50, water, tr50, crs, apex_pts, ours, out)
        print(f"  picture: {out}")


if __name__ == "__main__":
    main()
