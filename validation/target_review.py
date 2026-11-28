"""
Look at every radar target of the November passes up close, grouped by what AIS (GFW) said,
and measure its features (length, VV and VH brightness, size in pixels).

Output: output/target_chips.png (contact sheet), output/target_features.csv
"""

import csv
import json

import numpy as np
from rasterio.warp import transform

from spotlight.pipeline import detect as sd

BBOX = [-6.25, 53.20, -5.80, 53.45]
HALF = 30


def main():
    cat = sd.open_catalog()
    gfw = json.load(open("output/gfw_presence_matches.json"))
    pc = {i.properties["datetime"][:19].replace(":", ""): i
          for i in sd.search(cat, collections=["sentinel-1-rtc"], bbox=BBOX, datetime="2026-11-01/2026-11-26")}
    chips, feats = [], []
    for stamp, res in sorted(gfw.items()):
        item = pc[stamp]
        vv, tr, crs = sd.read_s1(item, BBOX, "vv")
        vh, _, _ = sd.read_s1(item, BBOX, "vh")
        sea_vv = np.nanmedian(vv)
        sea_vh = np.nanmedian(vh)
        for s in res["ships"]:
            x, y = transform("EPSG:4326", crs, [s["lon"]], [s["lat"]])
            c, r = ~tr * (x[0], y[0])
            r, c = int(r), int(c)
            win_vv = vv[r - HALF:r + HALF + 1, c - HALF:c + HALF + 1]
            win_vh = vh[r - HALF:r + HALF + 1, c - HALF:c + HALF + 1]
            core_vv = vv[r - 4:r + 5, c - 4:c + 5]
            core_vh = vh[r - 4:r + 5, c - 4:c + 5]
            f = {"pass": stamp, "lat": s["lat"], "lon": s["lon"], "gfw": s["gfw"], "len": s["len"],
                 "vv_peak_db": round(10 * np.log10(np.nanmax(core_vv)), 1),
                 "vh_peak_db": round(10 * np.log10(np.nanmax(core_vh)), 1),
                 "vv_over_sea_db": round(10 * np.log10(np.nanmax(core_vv) / sea_vv), 1),
                 "vh_over_sea_db": round(10 * np.log10(np.nanmax(core_vh) / sea_vh), 1),
                 "bright_px": int(np.sum(core_vv > 8 * sea_vv))}
            feats.append(f)
            if win_vv.shape == (2 * HALF + 1, 2 * HALF + 1):
                chips.append((f, 10 * np.log10(win_vv), 10 * np.log10(win_vh)))
    with open("output/target_features.csv", "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(feats[0].keys()))
        wr.writeheader()
        wr.writerows(feats)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    order = {"ais": 0, "unclear": 1, "lead": 2}
    chips.sort(key=lambda c: (order[c[0]["gfw"]], -c[0]["len"]))
    cols = 12
    rows = int(np.ceil(len(chips) / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(cols * 1.5, rows * 1.75))
    color = {"ais": "#2fae6b", "unclear": "#7fc8a0", "lead": "#d93b54"}
    for ax in axes.ravel():
        ax.axis("off")
    for ax, (f, cvv, _) in zip(axes.ravel(), chips):
        ax.imshow(cvv, cmap="gray", vmin=-25, vmax=5)
        for sp in ax.spines.values():
            sp.set_visible(True)
            sp.set_color(color[f["gfw"]])
            sp.set_linewidth(3)
        ax.axis("on")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(f"{f['gfw']} {f['len']}m\nVV{f['vv_peak_db']:+.0f} VH{f['vh_peak_db']:+.0f}", fontsize=7)
    fig.suptitle("Radar targets, Dublin Bay, November (610 m windows). Border: green = AIS in same cell, "
                 "light green = AIS nearby (unclear), red = no AIS near", fontsize=10)
    fig.tight_layout()
    fig.savefig("output/target_chips.png", dpi=110)
    print("saved output/target_chips.png and output/target_features.csv")

    import statistics as st
    for g in ("ais", "unclear", "lead"):
        sub = [f for f in feats if f["gfw"] == g]
        if not sub:
            continue
        med = lambda k: st.median(x[k] for x in sub)
        print(f"{g:8} n={len(sub):3} | median length {med('len'):5.0f} m | VV peak {med('vv_peak_db'):+5.1f} dB | "
              f"VH peak {med('vh_peak_db'):+5.1f} dB | VH over sea {med('vh_over_sea_db'):4.1f} dB | "
              f"share >=150 m: {sum(x['len'] >= 150 for x in sub) / len(sub):.0%}")


if __name__ == "__main__":
    main()
