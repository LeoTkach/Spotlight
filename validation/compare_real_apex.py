"""
Compare the REAL APEx Ship Detection output (GeoTIFF downloaded by validation/run_apex.py)
with our detector (ship_detect.py) and with our copy of the APEx rules (compare_apex.py).

Usage:  python -m validation.compare_real_apex [date]      (default 2026-11-11)
"""

import glob
import sys

import numpy as np
import rasterio
from rasterio.warp import transform
from scipy import ndimage

from validation import compare_apex as ca
from spotlight.pipeline import detect as sd

DATE = sys.argv[1] if len(sys.argv) > 1 else "2026-11-11"
MATCH_M = 150


def real_apex_objects(path):
    with rasterio.open(path) as ds:
        d = ds.read()
        tr, crs = ds.transform, ds.crs
    hit = np.all(d == 1, axis=0)
    labels, n = ndimage.label(hit, structure=np.ones((3, 3)))
    objs = []
    for idx, sl in enumerate(ndimage.find_objects(labels), start=1):
        rr, cc = np.nonzero(labels[sl] == idx)
        r, c = sl[0].start + rr.mean(), sl[1].start + cc.mean()
        x, y = tr * (c + 0.5, r + 0.5)
        lon, lat = transform(crs, "EPSG:4326", [x], [y])
        h = (sl[0].stop - sl[0].start) * abs(tr.e)
        w = (sl[1].stop - sl[1].start) * tr.a
        objs.append({"lat": lat[0], "lon": lon[0], "pixels": len(rr), "row": r, "col": c,
                     "size_m": float(np.hypot(h, w))})
    return objs, d, tr, crs, hit


def main():
    tif = glob.glob(f"output/apex_{DATE}/*.tif")[0]
    apex, rgb, tr, crs, hit = real_apex_objects(tif)
    cat = sd.open_catalog()
    land = sd.read_land_mask(cat, ca.BBOX, hit.shape, tr, crs)
    on_land = [o for o in apex if land[int(o["row"]), int(o["col"])]]
    at_sea = [o for o in apex if not land[int(o["row"]), int(o["col"])]]
    big = [o for o in at_sea if o["size_m"] > sd.MAX_LENGTH_M]

    ours = ca.read_ours(DATE)
    our_ships = [o for o in ours if o["status"] == "ship"]
    our_static = [o for o in ours if o["status"] == "static"]

    found = [s for s in our_ships if ca.nearest(s, apex)[1] <= MATCH_M]
    missed = [s for s in our_ships if ca.nearest(s, apex)[1] > MATCH_M]
    sea_extra = [o for o in at_sea if ca.nearest(o, our_ships + our_static)[1] > MATCH_M]

    print(f"REAL APEx {DATE}: {hit.sum()} ship pixels -> {len(apex)} objects")
    print(f"  on land (WorldCover): {len(on_land)}  |  at sea: {len(at_sea)}  "
          f"(of which larger than {sd.MAX_LENGTH_M} m: {len(big)})")
    print(f"  our ships: {len(our_ships)} -> found by APEx: {len(found)}, missed: {len(missed)}")
    for s in missed:
        print(f"    missed: our #{s['id']} {s['lat']:.4f},{s['lon']:.4f} ~{s['length_m_est']} m "
              f"{s['peak_vv_db']} dB")
    print(f"  APEx sea objects with no ship of ours nearby: {len(sea_extra)}")

    item = sd.find_s1_item(cat, ca.BBOX, DATE)
    clear = [i for i in ca.s2_clear_scenes(cat, "2026-11-12", "2026-11-13")]
    copy_pts, *_ = ca.apex_detect(cat, item, clear)
    agree = [p for p in copy_pts if ca.nearest(p, apex)[1] <= MATCH_M]
    print(f"  our copy of the APEx rules: {len(copy_pts)} objects, "
          f"{len(agree)} of them also in the real APEx output")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    img = np.nan_to_num(np.clip(np.moveaxis(rgb, 0, -1), 0, 1))
    fig, ax = plt.subplots(figsize=(12, 12 * img.shape[0] / img.shape[1]))
    ax.imshow(img)
    xs, ys = transform("EPSG:4326", crs, [o["lon"] for o in ours], [o["lat"] for o in ours])
    for o, x, y in zip(ours, xs, ys):
        c, r = ~tr * (x, y)
        col = {"ship": "red", "static": "deepskyblue"}.get(o["status"])
        if col:
            ax.plot(c, r, "o", mfc="none", mec=col, ms=16, mew=1.8)
    ax.set_title(f"REAL APEx output {DATE} (white = APEx ship pixels, {len(apex)} objects)\n"
                 f"red circles = our {len(our_ships)} ships, blue = our fixed objects")
    ax.axis("off")
    fig.tight_layout()
    out = f"output/compare_real_apex_{DATE}.png"
    fig.savefig(out, dpi=130)
    print(f"  picture: {out}")


if __name__ == "__main__":
    main()
