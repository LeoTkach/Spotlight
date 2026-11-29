"""The worker's job: run the whole pipeline for one search and store the result."""

import os

from spotlight.pipeline import map_data as bs
from spotlight.pipeline import match_dma as dm
from spotlight.pipeline import draught_history as dh
from spotlight.adapters.gfw import vessels as gv
from spotlight.adapters import known_objects as ko
from spotlight.pipeline import match_gfw as mp
from spotlight.pipeline import series as rs
from spotlight.area import Area
from spotlight.db import store as db

SEARCHES_DIR = os.environ.get("SEARCHES_DIR", "searches")
MARGIN_KM = 5


def run_search(search_id):
    s = db.get_search(search_id)
    area = Area(key=f"search-{search_id}", name=s["name"], bbox=(s["w"], s["s"], s["e"], s["n"]), margin_km=MARGIN_KM)
    start, end = s["start_date"].isoformat(), s["end_date"].isoformat()
    try:
        db.update_search(search_id, status="running", step="known objects", error=None)
        try:
            ko.build(area)
        except Exception as e:
            print(f"known objects unavailable, searching without them: {e}", flush=True)
        db.update_search(search_id, step="ship detection")
        rs.run(area, start, end,
               on_pass=lambda done, total: db.update_search(search_id, passes_done=done, passes_total=total))
        db.update_search(search_id, step="AIS matching")
        mp.run(area, start, end)
        if dm.covered(area):
            db.update_search(search_id, step="Danish AIS identities")
            try:
                dm.run(area, start, end)
            except Exception as e:
                print(f"Danish AIS unavailable: {e}", flush=True)
        db.update_search(search_id, step="named vessels")
        try:
            gv.cohort(area, start, end)
        except Exception as e:
            print(f"named vessel cohort unavailable: {e}", flush=True)
        db.update_search(search_id, step="draught history")
        try:
            dh.build(area, start, end)
        except Exception as e:
            print(f"draught history unavailable: {e}", flush=True)
        db.update_search(search_id, step="map")
        data = bs.build_area(area, start, end, site_dir=os.path.join(SEARCHES_DIR, str(search_id)))
        db.save_results(search_id, data)
        db.update_search(search_id, status="done", step=None)
    except Exception as e:
        db.update_search(search_id, status="failed", error=f"{type(e).__name__}: {e}"[:500])
        raise
