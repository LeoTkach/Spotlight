"""
Association of radar candidates with identified AIS positions at the image time (Danish AIS).

For each Sentinel-1 pass, every AIS ship with reports bracketing the image time gets an
interpolated position; radar candidates and these positions are paired one to one, nearest first.
A pair is accepted within ASSOC_BASE_M plus the azimuth shift a moving ship can show on a SAR image
(about SAR_SHIFT_S seconds of its speed). Vessel-size candidates are paired first, so a small
fragment beside a moving hull (wake, sidelobe) cannot take that hull's AIS identity. A candidate with a second AIS ship nearly as close is
'ambiguous'; one with none in reach is 'unassociated'. These are tests against a reference with
exact identities, not guesses from aggregated cells.
"""

import csv
import json
import os
import re
from datetime import datetime, timedelta

import requests

from spotlight.adapters import dma as dma
from spotlight.pipeline import match_gfw as mp
from spotlight.pipeline import series as rs
from spotlight.pipeline import detect as sd

ASSOC_BASE_M = 300
SAR_SHIFT_S = 120
MAX_ASSOC_M = 2500
RIVAL_RATIO = 1.5
KNOT = 0.5144
COVERAGE = (2.5, 53.0, 17.0, 59.5)
MAX_DAYS = 7
TRACK_WINDOW_S = 1200
TRACK_STEP_S = 30
SHIP_KEYS = ("mmsi", "imo", "name", "callsign", "ship_type", "cargo", "length", "width", "draught", "destination",
             "mobile", "sog", "age_s", "lat", "lon")


def reach_m(sog):
    return min(MAX_ASSOC_M, ASSOC_BASE_M + SAR_SHIFT_S * (sog or 0) * KNOT)


def covered(area):
    """Does the area overlap the waters the Danish AIS archive covers?"""
    w, s, e, n = area.bbox
    cw, cs, ce, cn = COVERAGE
    return w < ce and e > cw and s < cn and n > cs


def published_days(year_month):
    """Days of a month (YYYY-MM) the archive has published."""
    r = requests.get(dma.ARCHIVE + "/", params={"list-type": "2", "prefix": f"aisdk-{year_month}", "max-keys": "100"},
                     timeout=60)
    r.raise_for_status()
    return sorted(set(re.findall(r"<Key>aisdk-([0-9-]{10})\.zip</Key>", r.text)))


def _days(start, end):
    d, last = datetime.fromisoformat(start), datetime.fromisoformat(end)
    while d <= last:
        yield d.date().isoformat()
        d += timedelta(days=1)


def _cached(day, area, folder="output/dma"):
    """Is the day's AIS for this area already on disk (the area's extract or the day's zip)?"""
    return any(os.path.exists(os.path.join(folder, f)) for f in (f"{area.key}_{day}.csv.gz", f"aisdk-{day}.zip"))


def _track(track, t):
    """The ship's reports TRACK_WINDOW_S before and after t, thinned to one every TRACK_STEP_S."""
    out, last = [], None
    for r in track["reports"]:
        dt = (r[0] - t).total_seconds()
        if abs(dt) > TRACK_WINDOW_S:
            continue
        if last is None or dt - last >= TRACK_STEP_S:
            out.append([round(r[1], 5), round(r[2], 5), int(dt)])
            last = dt
    return out


def _ship(a):
    return {k: a[k] for k in SHIP_KEYS if a.get(k) not in (None, "")}


def ais_at(tracks, t, bbox, pad_deg=0.05):
    w, s, e, n = bbox
    out = []
    for v in tracks.values():
        p = dma.position_at(v, t)
        if not p:
            continue
        lat, lon, age = p
        if s - pad_deg <= lat <= n + pad_deg and w - pad_deg <= lon <= e + pad_deg:
            sog = next((r[3] for r in reversed(v["reports"]) if r[0] <= t and r[3] is not None), None)
            out.append({"mmsi": v["mmsi"], "lat": lat, "lon": lon, "age_s": round(age), "sog": sog, **v["claims"]})
    return out


def associate(radar, ships):
    pairs = []
    for j, r in enumerate(radar):
        for i, a in enumerate(ships):
            d = sd._metres(r["lat"], r["lon"], a["lat"], a["lon"])
            if d <= reach_m(a["sog"]):
                pairs.append((not r.get("vessel", True), d, i, j))
    pairs.sort()
    pairs = [(d, i, j) for _, d, i, j in pairs]
    used_a, used_r, out = set(), set(), {}
    for d, i, j in pairs:
        if i in used_a or j in used_r:
            continue
        used_a.add(i)
        used_r.add(j)
        rivals = [x for x in pairs if x[2] == j and x[1] != i and x[0] <= max(d * RIVAL_RATIO, d + 200)]
        out[j] = {"ship": ships[i], "dist_m": round(d), "state": "ambiguous" if rivals else "supported",
                  "rivals": [ships[x[1]].get("name") or ships[x[1]]["mmsi"] for x in rivals]}
    return out, used_a


def run(area, start, end):
    """Pair radar candidates with Danish AIS on every pass of the area from start to end (YYYY-MM-DD).
    Output: output/<key>/dma_matches.json, or a reason why the step did not run."""
    path = area.path("dma_matches.json")
    days = list(_days(start, end))
    out = {"source": "Danish Maritime Authority historical AIS (aisdata.ais.dk), every received message",
           "rules": {"base_m": ASSOC_BASE_M, "sar_shift_s": SAR_SHIFT_S, "max_m": MAX_ASSOC_M, "rival_ratio": RIVAL_RATIO,
                     "max_report_gap_s": dma.MAX_GAP_S},
           "days": {}, "passes": {}}
    if not covered(area):
        out["state"] = "outside Danish AIS coverage"
    elif sum(not _cached(d, area) for d in days) > MAX_DAYS:
        out["state"] = f"more than {MAX_DAYS} days to download: about 0.6 GB of Danish AIS per day"
    else:
        published = set()
        for ym in sorted({d[:7] for d in days}):
            published.update(published_days(ym))
        bbox = area.work_bbox
        series = rs.series_files(area, start, end)
        for day in days:
            passes = [(stamp, f) for stamp, f in series if stamp[:10] == day]
            if day not in published:
                out["days"][day] = "not published yet (the archive is about 3 days behind)"
                continue
            if not passes:
                out["days"][day] = "no Sentinel-1 pass"
                continue
            tracks = dma.tracks(dma.extract(day, bbox, area.key))
            out["days"][day] = f"{len(tracks)} ships with AIS in the area"
            for stamp, f in passes:
                t = datetime.strptime(stamp, "%Y-%m-%dT%H%M%S")
                rows = [r for r in csv.DictReader(open(f)) if r["status"] == "ship"]
                radar = [{"lat": float(r["lat"]), "lon": float(r["lon"]), "len": int(float(r["length_m_est"])),
                          "vessel": mp.vessel_class(r)} for r in rows]
                ships = ais_at(tracks, t, bbox, pad_deg=0)
                pairs, used = associate(radar, ships)
                res = []
                for j, r in enumerate(radar):
                    rec = {"lat": r["lat"], "lon": r["lon"]}
                    if j in pairs:
                        a = pairs[j]["ship"]
                        rec.update({"state": pairs[j]["state"], "dist_m": pairs[j]["dist_m"], "rivals": pairs[j]["rivals"],
                                    "ship": _ship(a), "track": _track(tracks[a["mmsi"]], t)})
                    else:
                        rec["state"] = "unassociated"
                    res.append(rec)
                left = [{**_ship(a), "track": _track(tracks[a["mmsi"]], t)} for i, a in enumerate(ships) if i not in used]
                out["passes"][stamp] = {"t": t.isoformat() + "Z", "ais_ships": len(ships), "radar": res, "ais_only": left}
                n = sum(1 for x in res if x["state"] != "unassociated")
                print(f"  {stamp}: Danish AIS {len(ships)} ships at the image time, {n} of {len(res)} radar candidates identified",
                      flush=True)
        out["state"] = "done" if out["passes"] else "no pass with published Danish AIS"
    json.dump(out, open(path, "w"), separators=(",", ":"))
    return out


def load(area):
    path = os.path.join(area.out, "dma_matches.json")
    return json.load(open(path)) if os.path.exists(path) else None
