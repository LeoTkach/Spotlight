"""
Run the ship detector on every Sentinel-1 pass that fully covers an area in a period.

Output: output/<key>/series/ships_<time>.csv, one file per pass (passes already done are skipped).
series_files() lists the passes of a period for the next steps.
"""

import csv
import glob
import os

from spotlight.adapters import known_objects as ko
from spotlight.pipeline import detect as sd

MIN_COVERAGE = 0.2

COLS = ["id", "status", "lat", "lon", "pixels", "length_m_est", "peak_vv_db", "dist_to_land_m",
        "pair_with", "known", "status_detector", "vh_contrast_db", "ghost_db", "axis_deg", "elong"]


def series_files(area, start, end):
    """(stamp, csv path) of every processed pass of the area from start to end (YYYY-MM-DD, inclusive)."""
    out = []
    for f in sorted(glob.glob(os.path.join(area.out, "series", "ships_*.csv"))):
        stamp = os.path.basename(f)[6:-4]
        if start <= stamp[:10] <= end:
            out.append((stamp, f))
    return out


def save(ships, stamp, source, area):
    path = area.path("series", f"ships_{stamp}.csv")
    with open(path, "w", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=COLS + ["source"], extrasaction="ignore")
        wr.writeheader()
        for s in ships:
            wr.writerow({**s, "source": source})
    return path


def run(area, start, end, on_pass=None):
    """Detect ships on every pass covering at least MIN_COVERAGE of the work area from start to end
    (YYYY-MM-DD); only the covered part is searched.
    on_pass(done, total) is called after each pass."""
    bbox = list(area.work_bbox)
    known = ko.load(area)
    cat = sd.open_catalog()
    items = [i for i in sd.search(cat, collections=["sentinel-1-rtc"], bbox=bbox,
                                  datetime=f"{start}/{end}T23:59:59Z")
             if sd.coverage(i, bbox) >= MIN_COVERAGE]
    items.sort(key=lambda i: i.properties["datetime"])
    print(f"{len(items)} passes covering at least {MIN_COVERAGE:.0%} of the area on Planetary Computer", flush=True)
    if on_pass:
        on_pass(0, len(items))
    for done, item in enumerate(items, start=1):
        stamp = item.properties["datetime"][:19].replace(":", "")
        if os.path.exists(os.path.join(area.out, "series", f"ships_{stamp}.csv")):
            print(f"  {stamp}: already done", flush=True)
            if on_pass:
                on_pass(done, len(items))
            continue
        try:
            ships, *_ = sd.run_on_item(cat, item, bbox, known)
        except Exception as e:
            print(f"  {stamp}: FAILED ({type(e).__name__}: {e})", flush=True)
            if on_pass:
                on_pass(done, len(items))
            continue
        save(ships, stamp, "planetary-computer", area)
        n = sum(s["status"] == "ship" for s in ships)
        print(f"  {stamp}: {n} candidates at sea", flush=True)
        if on_pass:
            on_pass(done, len(items))
    return len(items)
