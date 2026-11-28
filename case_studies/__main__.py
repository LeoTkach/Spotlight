"""
The two sea areas we tested the pipeline on in November 2026, and a runner for them.

In the product the user picks the area and the period on the map; here they are fixed so the
results can be reproduced.

    python -m case_studies gof
    python -m case_studies dublin --steps ais,map
    python -m case_studies gof --start 2026-11-05 --end 2026-11-12

Steps, in order:
    known    lighthouses, buoys, platforms, islands (known_objects.py)
    detect   ship detection on every pass (run_series.py)
    ais      AIS matching (match_pass.py)
    chance   the same matching on radar ships moved to random spots
    vessels  named vessels from Global Fishing Watch events and identities (gfw_vessels.py)
    map      map data, area list and page (build_site.py)
"""

import argparse

import build_site as bs
import gfw_vessels as gv
import known_objects as ko
import match_pass as mp
import run_series as rs
from area import Area

DUBLIN_BAY = Area("dublin", "Dublin Bay", (-6.25, 53.20, -5.80, 53.45), ("5681",))
GULF_OF_FINLAND = Area("gof", "Gulf of Finland", (24.6, 59.65, 25.4, 59.95), ("5676", "5675"))
AREAS = {a.key: a for a in (DUBLIN_BAY, GULF_OF_FINLAND)}
PERIOD = {"dublin": ("2026-11-01", "2026-11-23"), "gof": ("2026-11-01", "2026-11-23")}
STEPS = ["known", "detect", "ais", "chance", "vessels", "map"]


def main():
    ap = argparse.ArgumentParser(prog="python -m case_studies", description=__doc__.split("\n\n")[0])
    ap.add_argument("area", choices=sorted(AREAS))
    ap.add_argument("--start", help="first day, YYYY-MM-DD")
    ap.add_argument("--end", help="last day, YYYY-MM-DD")
    ap.add_argument("--steps", default=",".join(STEPS), help="comma-separated, from: " + ", ".join(STEPS))
    args = ap.parse_args()
    area = AREAS[args.area]
    start = args.start or PERIOD[area.key][0]
    end = args.end or PERIOD[area.key][1]
    steps = args.steps.split(",")
    unknown = set(steps) - set(STEPS)
    if unknown:
        ap.error(f"unknown steps: {', '.join(sorted(unknown))}")

    print(f"== {area.name}, {start} .. {end}: {', '.join(s for s in STEPS if s in steps)}")
    if "known" in steps:
        for k in ko.build(area):
            print(f"  {k['kind']:15s} {k['name'][:30]:30s} {k['lat']:.5f},{k['lon']:.5f}")
    if "detect" in steps:
        rs.run(area, start, end)
    if "ais" in steps:
        mp.run(area, start, end)
    if "chance" in steps:
        mp.run(area, start, end, chance=True)
    if "vessels" in steps:
        c = gv.cohort(area, start, end)
        print(f"named vessels: {c['vessels_returned']} returned, {c['vessels_profiled']} profiled, "
              f"{sum(v['is_tanker'] for v in c['vessels'])} tankers")
    if "map" in steps:
        bs.build_area(area, start, end)
        bs.write_index()
        bs.build_page()


if __name__ == "__main__":
    main()
