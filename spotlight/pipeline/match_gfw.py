"""
One matching between AIS and radar for every Sentinel-1 pass, AIS first, using ship speed.

1. AIS ships: Global Fishing Watch hourly cells (~1 km) for the hour of the pass, with flag,
   number of ships and SPEED bucket (<2, 2-4, 4-6, 6-10, 10-15, 15-25, >25 knots).
   GFW keeps one position per ship per hour; its minute inside the hour is unknown, so the
   gap between that position and the radar image can be up to GAP = max(T-H, H+1h-T).
2. Reach of an AIS ship = top speed of its bucket x GAP + TOL (cell size and the radar's
   along-track shift of moving ships).
3. Pairs, one-to-one, most certain first:
     sure      slow ship (<= 4 kn) and the radar ship within SURE_M of its AIS cell
     probable  radar ship within reach; for ships faster than 6 kn it must also lie on the
               line towards the ship's position in the next hour (same flag, similar speed)
4. Leftovers: radar ships without AIS partner ("no AIS"), AIS ships without radar partner.

Output: output/<key>/matches.json
run(area, start, end)               real matching
run(area, start, end, chance=True)  same rules on radar ships moved 3-8 km at random
"""

import csv
import json
import math
import random
from datetime import datetime, timedelta, timezone

from spotlight.adapters.gfw import presence as gp
from spotlight.adapters import known_objects as ko
from spotlight.pipeline import series as rs
from spotlight.pipeline import detect as sd

SURE_M = 1000
TOL_M = 1200
LINE_M = 2000
KNOT = 1852.0
BUCKET_ORDER = [b for b, _ in gp.SPEED_BUCKETS]
GHOST_DB = 15
VH_MIN_DB = 6


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


VMIN_KN = {"<2": 0, "2-4": 2, "4-6": 4, "6-10": 6, "10-15": 10, "15-25": 15, ">25": 25}


def _xy(lat0, lon0, lat, lon):
    return ((lon - lon0) * 111320 * math.cos(math.radians(lat0)), (lat - lat0) * 111320)


def on_route(r, c, others, t, cell_hour, vmin, vmax):
    """Is radar point r where an AIS ship seen in cell c during cell_hour could be at time t?
    The ship sails along the line between c and its position in a neighbouring hour; the time of
    each AIS position is unknown within its hour, which bounds how far ahead or behind c it can be."""
    hour = 3600.0
    early = (t - cell_hour).total_seconds() / hour
    late = (cell_hour + timedelta(hours=1) - t).total_seconds() / hour
    v1, v0 = vmax * KNOT, vmin * KNOT
    if early >= 0 and late >= 0:
        lo, hi = -v1 * late, v1 * early
    elif late < 0:
        lo, hi = v0 * -late, v1 * early
    else:
        lo, hi = -v1 * late, -v0 * -early
    rx, ry = _xy(c["lat"], c["lon"], r["lat"], r["lon"])
    for o in others:
        ox, oy = _xy(c["lat"], c["lon"], o["lat"], o["lon"])
        length = math.hypot(ox, oy)
        if length < 500:
            continue
        ux, uy = ox / length, oy / length
        if o["date"] < c["date"]:
            ux, uy = -ux, -uy
            a_lo, a_hi = max(lo, -length), min(hi, 0.0)
        else:
            a_lo, a_hi = max(lo, 0.0), min(hi, length)
        along = rx * ux + ry * uy
        across = abs(rx * uy - ry * ux)
        if across <= LINE_M and a_lo - TOL_M <= along <= a_hi + TOL_M and a_lo <= a_hi + TOL_M:
            return True
    return False


def vessel_class(r):
    L, db = float(r["length_m_est"]), float(r["peak_vv_db"])
    return r["status"] == "ship" and (db >= 3 or (L >= 100 and db >= 0))


def near_bucket(a, b):
    return abs(BUCKET_ORDER.index(a) - BUCKET_ORDER.index(b)) <= 1


def neighbour_hour(t):
    """The hour of the image and the nearest other hour, with the longest possible time gap between
    an AIS position in each and the image (GFW keeps one position per ship per hour)."""
    H = t.replace(minute=0, second=0, microsecond=0)
    hour = timedelta(hours=1)
    into = (t - H).total_seconds() / 3600
    N = H + hour if into >= 0.5 else H - hour
    gap_h = max(into, 1 - into)
    gap_n = (2 - into) if N > H else (1 + into)
    return H, N, gap_h, gap_n


def match_one(stamp, radar, rows, bbox):
    t = datetime.strptime(stamp, "%Y-%m-%dT%H%M%S").replace(tzinfo=timezone.utc)
    H, N, gap_h, gap_n = neighbour_hour(t)
    hour = timedelta(hours=1)

    def cells(h, pad):
        key = h.strftime("%Y-%m-%d %H:00")
        return [r for r in rows if r["date"] == key and bbox[1] - pad <= r["lat"] <= bbox[3] + pad
                and bbox[0] - 1.5 * pad <= r["lon"] <= bbox[2] + 1.5 * pad]

    def track(c, others):
        return [o for o in others if o["flag"] == c["flag"]
                and sd._metres(c["lat"], c["lon"], o["lat"], o["lon"]) <= c["vmax_kn"] * KNOT * 1.0 + TOL_M]

    hours = sorted({H - hour, H, H + hour, N - hour, N + hour})
    wide = {h: cells(h, 0.6) for h in hours}
    ais = []
    for h, gap in ((H, gap_h), (N, gap_n)):
        around = wide[h - hour] + wide[h + hour]
        for c in cells(h, 0.3):
            reach = c["vmax_kn"] * KNOT * gap + TOL_M
            for _ in range(c["vesselIDs"]):
                ais.append({"cell": c, "reach": reach, "nxt": track(c, around), "gap": gap,
                            "hour": "image" if h == H else "neighbour", "cell_hour": h})

    group = list(range(len(ais)))
    taken = set()
    for i, a in enumerate(ais):
        if a["hour"] != "neighbour":
            continue
        c = a["cell"]
        same = sorted((sd._metres(c["lat"], c["lon"], o["cell"]["lat"], o["cell"]["lon"]), k)
                      for k, o in enumerate(ais) if o["hour"] == "image" and k not in taken
                      and o["cell"]["flag"] == c["flag"])
        if same and same[0][0] <= c["vmax_kn"] * KNOT * 1.0 + TOL_M:
            group[i] = same[0][1]
            taken.add(same[0][1])

    pairs = []
    for i, a in enumerate(ais):
        if group[i] != i:
            continue
        c = a["cell"]
        for j, r in enumerate(radar):
            d = sd._metres(r["lat"], r["lon"], c["lat"], c["lon"])
            if c["vmax_kn"] <= 4 and d <= SURE_M:
                pairs.append((0, d, i, j))
                continue
            if d > a["reach"]:
                continue
            moving = [o for o in a["nxt"] if sd._metres(c["lat"], c["lon"], o["lat"], o["lon"]) >= 500]
            if c["vmax_kn"] <= 6 and a["hour"] == "image":
                pairs.append((1, d / a["reach"], i, j))
            elif moving and a["hour"] == "image":
                on_line = [gp.seg_dist((r["lat"], r["lon"]), (c["lat"], c["lon"]), (o["lat"], o["lon"]))[0]
                           for o in moving]
                if on_line and min(on_line) <= LINE_M:
                    pairs.append((1, d / a["reach"], i, j))
            elif moving and on_route(r, c, moving, t, a["cell_hour"], VMIN_KN.get(c["speed"], 0), c["vmax_kn"]):
                pairs.append((1, d / a["reach"], i, j))
    pairs.sort()
    used_g, used_r, m = set(), set(), {}
    for grade, score, i, j in pairs:
        if group[i] in used_g or j in used_r:
            continue
        used_g.add(group[i])
        used_r.add(j)
        a = ais[i]
        c = a["cell"]
        m[j] = {"conf": "sure" if grade == 0 else "probable", "flag": c["flag"], "speed": c["speed"],
                "dist": int(sd._metres(radar[j]["lat"], radar[j]["lon"], c["lat"], c["lon"])),
                "reach": int(a["reach"]), "still": c["vmax_kn"] <= 2,
                "hour": c["date"][11:16], "gap_min": round(a["gap"] * 60)}
    left = {}
    for i, a in enumerate(ais):
        if a["hour"] != "image" or group[i] in used_g:
            continue
        c = a["cell"]
        if not (bbox[1] <= c["lat"] <= bbox[3] and bbox[0] <= c["lon"] <= bbox[2]):
            continue
        k = (c["lat"], c["lon"], c["flag"], c["speed"])
        left.setdefault(k, {"lat": c["lat"], "lon": c["lon"], "flag": c["flag"], "speed": c["speed"],
                            "n": 0, "still": c["vmax_kn"] <= 2})
        left[k]["n"] += 1
    return m, list(left.values()), max(gap_h, gap_n)


def run(area, start, end, chance=False):
    """Match radar ships and AIS on every pass of the area from start to end (YYYY-MM-DD)."""
    bbox = list(area.work_bbox)
    random.seed(7)
    dist_land, _ = ko.land_distance(area)
    out, tot = {}, {"sure": 0, "probable": 0, "dark": 0, "unconfirmed": 0, "ais_only": 0}
    for stamp, f in rs.series_files(area, start, end):
        t = datetime.strptime(stamp, "%Y-%m-%dT%H%M%S").replace(tzinfo=timezone.utc)
        rows = gp.fetch_day_speed(t.date().isoformat(), area)
        radar = []
        for r in csv.DictReader(open(f)):
            if not vessel_class(r):
                continue
            la, lo = float(r["lat"]), float(r["lon"])
            if chance:
                for _ in range(100):
                    dd, ang = random.uniform(3000, 8000), random.uniform(0, 2 * math.pi)
                    la2 = la + dd * math.cos(ang) / 111320
                    lo2 = lo + dd * math.sin(ang) / (111320 * math.cos(math.radians(la)))
                    if bbox[1] < la2 < bbox[3] and bbox[0] < lo2 < bbox[2] and dist_land(la2, lo2) > 1500:
                        la, lo = la2, lo2
                        break
            radar.append({"lat": la, "lon": lo, "len": int(float(r["length_m_est"])), "db": float(r["peak_vv_db"]),
                          "vh": _num(r.get("vh_contrast_db")), "ghost": _num(r.get("ghost_db"))})
        m, left, gap_h = match_one(stamp, radar, rows, bbox)
        for j, r in enumerate(radar):
            if j not in m:
                if r["ghost"] is not None and r["ghost"] >= GHOST_DB:
                    r["check"] = "ghost"
                elif VH_MIN_DB is not None and r["vh"] is not None and r["vh"] < VH_MIN_DB:
                    r["check"] = "weak VH"
            if j in m:
                r["m"] = m[j]
        for x in left:
            x["land_m"] = int(dist_land(x["lat"], x["lon"]))
        out[stamp] = {"radar": radar, "ais_only": left, "gap_min": round(gap_h * 60)}
        k = {"sure": sum(1 for r in radar if r.get("m", {}).get("conf") == "sure"),
             "probable": sum(1 for r in radar if r.get("m", {}).get("conf") == "probable"),
             "dark": sum(1 for r in radar if "m" not in r and "check" not in r),
             "unconfirmed": sum(1 for r in radar if "check" in r)}
        for key in k:
            tot[key] += k[key]
        tot["ais_only"] += sum(x["n"] for x in left)
        if not chance:
            print(f"{stamp} (max gap {gap_h*60:.0f} min): radar ships {len(radar)} -> sure {k['sure']}, "
                  f"probable {k['probable']}, no AIS {k['dark']} | AIS ships without radar partner {sum(x['n'] for x in left)}")
            for r in radar:
                mm = r.get("m")
                tag = (f"{mm['conf']}: {mm['flag']} {mm['speed']} kn, {mm['dist']} m (reach {mm['reach']} m)"
                       if mm else "NO AIS")
                print(f"     {r['lat']:.4f},{r['lon']:.4f} ~{r['len']} m {r['db']:+.1f} dB -> {tag}")
    n = max(1, tot["sure"] + tot["probable"] + tot["dark"] + tot["unconfirmed"])
    label = "RANDOM SPOTS" if chance else "REAL RADAR SHIPS"
    print(f"\n{label}: {n} | sure {tot['sure']} ({tot['sure']/n:.0%}) | probable {tot['probable']} "
          f"({tot['probable']/n:.0%}) | no AIS {tot['dark']} ({tot['dark']/n:.0%}) | ghost or weak {tot['unconfirmed']}")
    if not chance:
        json.dump(out, open(area.path("matches.json"), "w"), indent=1)
    return tot
