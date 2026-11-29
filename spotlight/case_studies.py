"""
The sea areas we tested the pipeline on in November 2026, and a runner for them. Skagen is the
case inside Danish waters, where every AIS message is public and radar candidates get a name.

In the product the user picks the area and the period on the map; here they are fixed so the
results can be reproduced.

    python -m spotlight.cli run gof
    python -m spotlight.cli run dublin --steps ais,map
    python -m spotlight.cli run gof --start 2026-11-05 --end 2026-11-12
    python -m spotlight.cli run skagen
    python -m spotlight.cli run belt
    python -m spotlight.cli run langeland
    python -m spotlight.cli run kronstadt

Steps, in order:
    known    lighthouses, buoys, platforms, islands (adapters/known_objects.py)
    detect   ship detection on every pass (pipeline/series.py)
    ais      AIS matching (pipeline/match_gfw.py)
    chance   the same matching on radar ships moved to random spots
    dma      identities from the Danish AIS archive, in Danish waters only (pipeline/match_dma.py)
    vessels  named vessels from Global Fishing Watch events and identities (adapters/gfw/vessels.py)
    history  what changed while each ship of the area was out of sight of Danish AIS (pipeline/draught_history.py)
    map      map data, area list and page (pipeline/map_data.py)
"""

import argparse

from spotlight.pipeline import map_data as bs
from spotlight.pipeline import match_dma as dm
from spotlight.pipeline import draught_history as dh
from spotlight.adapters.gfw import vessels as gv
from spotlight.adapters import known_objects as ko
from spotlight.pipeline import match_gfw as mp
from spotlight.pipeline import series as rs
from spotlight.area import Area

DUBLIN_BAY = Area("dublin", "Dublin Bay", (-6.25, 53.20, -5.80, 53.45), ("5681",))
GULF_OF_FINLAND = Area("gof", "Gulf of Finland", (24.6, 59.65, 25.4, 59.95), ("5676", "5675"))
SKAGEN = Area("skagen", "Skagen anchorage", (10.35, 57.55, 10.95, 57.85))
GREAT_BELT = Area("belt", "Great Belt north", (10.55, 55.55, 11.15, 56.0))
LANGELAND = Area("langeland", "Langeland south", (10.65, 54.55, 11.15, 54.85))
KRONSTADT = Area("kronstadt", "Kronstadt outer roads", (29.15, 59.98, 29.55, 60.2))
AREAS = {a.key: a for a in (DUBLIN_BAY, GULF_OF_FINLAND, SKAGEN, GREAT_BELT, LANGELAND, KRONSTADT)}
PERIOD = {"dublin": ("2026-11-01", "2026-11-23"), "gof": ("2026-11-01", "2026-11-23"),
          "skagen": ("2026-11-24", "2026-11-24"), "belt": ("2026-11-12", "2026-11-23"),
          "langeland": ("2026-11-06", "2026-11-09"), "kronstadt": ("2026-11-13", "2026-11-17")}
STEPS = ["known", "detect", "ais", "chance", "dma", "vessels", "history", "map"]


def main():
    ap = argparse.ArgumentParser(prog="python -m spotlight.cli run", description=__doc__.split("\n\n")[0])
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
    if "dma" in steps:
        d = dm.run(area, start, end)
        print(f"Danish AIS: {d['state']}")
    if "vessels" in steps:
        c = gv.cohort(area, start, end)
        print(f"named vessels: {c['vessels_returned']} returned, {c['vessels_profiled']} profiled, "
              f"{sum(v['is_tanker'] for v in c['vessels'])} tankers")
    if "history" in steps:
        dh.build(area, start, end)
    if "map" in steps:
        bs.build_area(area, start, end)
        bs.write_index()
        bs.build_page()


if __name__ == "__main__":
    main()
