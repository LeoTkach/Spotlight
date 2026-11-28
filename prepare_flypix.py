"""
Prepare a Sentinel-1 radar scene of Dublin Bay for testing in FlyPix AI, plus our own
detections of the same scene for comparison (compare_flypix.py).

Outputs in flypix/:
  S1_DublinBay_<date>_VV_VH_dBx100_int16.tif  2 bands int16 = dB x 100 (VV, VH), 10 m, UTM 30N
  S1_DublinBay_<date>_visual.tif          3 bands 8-bit greyscale picture (VV), 10 m, UTM 30N
  S1_DublinBay_<date>_offshore_crop_visual.tif   ~14 x 14 km crop of open sea with several ships
  our_detections_<date>.geojson / .csv     what our detector found (ships, fixed objects, clutter)
  preview_<date>.png                       picture with our detections circled

Usage:  python prepare_flypix.py 2026-11-17
"""

import csv
import glob
import json
import os
import sys

import numpy as np
import rasterio
from rasterio.transform import rowcol
from rasterio.warp import transform

from spotlight.pipeline import detect as sd

BBOX = [-6.25, 53.20, -5.80, 53.45]
CROP = [-6.08, 53.28, -5.88, 53.40]     # open sea east of Dublin Bay, several ships, Kish lighthouse
OUT = "flypix"


def to_u8(db):
    g = np.clip((db + 25) / 30, 0, 1)
    return np.where(np.isfinite(g), g * 255, 0).astype("uint8")


def write(path, arrays, tr, crs, dtype, nodata=None):
    prof = {"driver": "GTiff", "height": arrays[0].shape[0], "width": arrays[0].shape[1],
            "count": len(arrays), "dtype": dtype, "crs": crs, "transform": tr,
            "compress": "deflate", "tiled": True, "blockxsize": 512, "blockysize": 512}
    if nodata is not None:
        prof["nodata"] = nodata
    with rasterio.open(path, "w", **prof) as dst:
        for i, a in enumerate(arrays, start=1):
            dst.write(a.astype(dtype), i)


def main():
    date = sys.argv[1] if len(sys.argv) > 1 else "2026-11-17"
    os.makedirs(OUT, exist_ok=True)
    cat = sd.open_catalog()
    item = sd.find_s1_item(cat, BBOX, date)
    vv, tr, crs = sd.read_s1(item, BBOX, "vv")
    vh, _, _ = sd.read_s1(item, BBOX, "vh")
    vv_db, vh_db = 10 * np.log10(vv), 10 * np.log10(vh)
    base = f"{OUT}/S1_DublinBay_{date}"

    write(f"{base}_VV_VH_dB.tif", [np.nan_to_num(vv_db, nan=-99), np.nan_to_num(vh_db, nan=-99)],
          tr, crs, "float32", nodata=-99)
    g = to_u8(vv_db)
    write(f"{base}_visual.tif", [g, g, g], tr, crs, "uint8")

    # crop of open sea
    xs, ys = transform("EPSG:4326", crs, [CROP[0], CROP[2]], [CROP[3], CROP[1]])
    r0, c0 = rowcol(tr, xs[0], ys[0])
    r1, c1 = rowcol(tr, xs[1], ys[1])
    r0, r1 = sorted((max(0, r0), min(g.shape[0], r1)))
    c0, c1 = sorted((max(0, c0), min(g.shape[1], c1)))
    crop_tr = tr * rasterio.Affine.translation(c0, r0)
    gc = g[r0:r1, c0:c1]
    write(f"{base}_offshore_crop_visual.tif", [gc, gc, gc], crop_tr, crs, "uint8")

    # our detections for the same scene
    stamp = item.properties["datetime"][:19].replace(":", "")
    det_csv = f"output/ships_{stamp}.csv"
    rows = list(csv.DictReader(open(det_csv)))
    feats = []
    for r in rows:
        feats.append({"type": "Feature",
                      "geometry": {"type": "Point", "coordinates": [float(r["lon"]), float(r["lat"])]},
                      "properties": {"id": int(r["id"]), "status": r["status"],
                                     "length_m_est": int(float(r["length_m_est"])),
                                     "peak_vv_db": float(r["peak_vv_db"]),
                                     "dist_to_land_m": int(float(r["dist_to_land_m"]))}})
    with open(f"{OUT}/our_detections_{date}.geojson", "w") as fh:
        json.dump({"type": "FeatureCollection", "features": feats,
                   "properties": {"scene": item.id, "acquired": item.properties["datetime"]}}, fh, indent=1)
    with open(f"{OUT}/our_detections_{date}.csv", "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        wr.writeheader()
        wr.writerows(rows)

    # preview
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(10, 10 * g.shape[0] / g.shape[1]))
    ax.imshow(g, cmap="gray")
    colors = {"ship": "red", "static": "deepskyblue", "shore": "orange"}
    xs2, ys2 = transform("EPSG:4326", crs, [float(r["lon"]) for r in rows], [float(r["lat"]) for r in rows])
    for r, x, y in zip(rows, xs2, ys2):
        rr, cc = rowcol(tr, x, y)
        ax.add_patch(plt.Circle((cc, rr), 30, fill=False, color=colors.get(r["status"], "red"), lw=1.3))
        if r["status"] == "ship":
            ax.text(cc + 35, rr, r["id"], color="yellow", fontsize=8)
    ax.add_patch(plt.Rectangle((c0, r0), c1 - c0, r1 - r0, fill=False, color="lime", ls="--", lw=1))
    ax.set_title(f"Sentinel-1 {item.id[:3]} {item.properties['datetime'][:16]}Z: our detections "
                 f"(red ships, blue fixed, orange shore clutter); dashed = offshore crop")
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(f"{OUT}/preview_{date}.png", dpi=120)
    plt.close(fig)

    for f in sorted(glob.glob(f"{OUT}/*{date}*")):
        print(f"  {f}  ({os.path.getsize(f) / 1e6:.1f} MB)")
    n = sum(r["status"] == "ship" for r in rows)
    print(f"scene {item.id} | our detections: {n} ships, "
          f"{sum(r['status'] == 'static' for r in rows)} fixed, {sum(r['status'] == 'shore' for r in rows)} shore clutter")


if __name__ == "__main__":
    main()
