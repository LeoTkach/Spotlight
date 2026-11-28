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

import gfw_presence as gp
import known_objects as ko
import run_series as rs
import ship_detect as sd

SURE_M = 1000
TOL_M = 1200
LINE_M = 2000
KNOT = 1852.0
BUCKET_ORDER = [b for b, _ in gp.SPEED_BUCKETS]


def vessel_class(r):
    L, db = float(r["length_m_est"]), float(r["peak_vv_db"])
    return r["status"] == "ship" and (db >= 3 or (L >= 100 and db >= 0))


def near_bucket(a, b):
    return abs(BUCKET_ORDER.index(a) - BUCKET_ORDER.index(b)) <= 1


def match_one(stamp, radar, rows, bbox):
    t = datetime.strptime(stamp, "%Y-%m-%dT%H%M%S").replace(tzinfo=timezone.utc)
    H = t.replace(minute=0, second=0)
    gap_h = max((t - H).total_seconds(), (H + timedelta(hours=1) - t).total_seconds()) / 3600

    def cells(h, pad):
        key = h.strftime("%Y-%m-%d %H:00")
        return [r for r in rows if r["date"] == key and bbox[1] - pad <= r["lat"] <= bbox[3] + pad
                and bbox[0] - 1.5 * pad <= r["lon"] <= bbox[2] + 1.5 * pad]
    now = cells(H, 0.3)
    nxt = cells(H + timedelta(hours=1), 0.6)
    prv = cells(H - timedelta(hours=1), 0.6)

    ais = []
    for c in now:
        reach = c["vmax_kn"] * KNOT * gap_h + TOL_M
        nxt_same = [o for o in nxt + prv if o["flag"] == c["flag"]
                    and sd._metres(c["lat"], c["lon"], o["lat"], o["lon"]) <= c["vmax_kn"] * KNOT * 1.0 + TOL_M]
        for _ in range(c["vesselIDs"]):
            ais.append({"cell": c, "reach": reach, "nxt": nxt_same})

    pairs = []
    for i, a in enumerate(ais):
        c = a["cell"]
        for j, r in enumerate(radar):
            d = sd._metres(r["lat"], r["lon"], c["lat"], c["lon"])
            if c["vmax_kn"] <= 4 and d <= SURE_M:
                pairs.append((0, d, i, j))
                continue
            if d > a["reach"]:
                continue
            if c["vmax_kn"] <= 6:
                pairs.append((1, d / a["reach"], i, j))
            else:
                on_line = [gp.seg_dist((r["lat"], r["lon"]), (c["lat"], c["lon"]), (o["lat"], o["lon"]))[0]
                           for o in a["nxt"] if sd._metres(c["lat"], c["lon"], o["lat"], o["lon"]) >= 500]
                if on_line and min(on_line) <= LINE_M:
                    pairs.append((1, d / a["reach"], i, j))
    pairs.sort()
    used_a, used_r, m = set(), set(), {}
    for grade, score, i, j in pairs:
        if i in used_a or j in used_r:
            continue
        used_a.add(i)
        used_r.add(j)
        c = ais[i]["cell"]
        m[j] = {"conf": "sure" if grade == 0 else "probable", "flag": c["flag"], "speed": c["speed"],
                "dist": int(sd._metres(radar[j]["lat"], radar[j]["lon"], c["lat"], c["lon"])),
                "reach": int(ais[i]["reach"]), "still": c["vmax_kn"] <= 2}
    left = {}
    for i, a in enumerate(ais):
        if i in used_a:
            continue
        c = a["cell"]
        if not (bbox[1] <= c["lat"] <= bbox[3] and bbox[0] <= c["lon"] <= bbox[2]):
            continue
        k = (c["lat"], c["lon"], c["flag"], c["speed"])
        left.setdefault(k, {"lat": c["lat"], "lon": c["lon"], "flag": c["flag"], "speed": c["speed"],
                            "n": 0, "still": c["vmax_kn"] <= 2})
        left[k]["n"] += 1
    return m, list(left.values()), gap_h


def run(area, start, end, chance=False):
    """Match radar ships and AIS on every pass of the area from start to end (YYYY-MM-DD)."""
    bbox = list(area.work_bbox)
    random.seed(7)
    dist_land, _ = ko.land_distance(area)
    try:
        visits = [] if chance else gp.port_visits(area, start, end)
    except (Exception, SystemExit) as e:
        print(f"port visits unavailable: {e}", flush=True)
        visits = []
    out, tot = {}, {"sure": 0, "probable": 0, "dark": 0, "ais_only": 0}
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
            radar.append({"lat": la, "lon": lo, "len": int(float(r["length_m_est"])), "db": float(r["peak_vv_db"])})
        m, left, gap_h = match_one(stamp, radar, rows, bbox)
        iso = t.strftime("%Y-%m-%dT%H:%M:%S")
        in_port = [v for v in visits if v["name"] and v["start"][:19] <= iso <= v["end"][:19]]
        for j, r in enumerate(radar):
            if j in m:
                r["m"] = m[j]
                small_types = ("fishing", "gear", "insufficient_data", "inactive")
                names = {v["name"]: v for v in in_port if v["flag"] == m[j]["flag"]
                         and not (r["len"] >= 100 and v["type"] in small_types)}
                r["m"]["names"] = [{"name": n, "type": v["type"], "port": v["port"]} for n, v in sorted(names.items())][:6]
        for x in left:
            x["land_m"] = int(dist_land(x["lat"], x["lon"]))
        out[stamp] = {"radar": radar, "ais_only": left, "gap_min": round(gap_h * 60)}
        k = {"sure": sum(1 for r in radar if r.get("m", {}).get("conf") == "sure"),
             "probable": sum(1 for r in radar if r.get("m", {}).get("conf") == "probable"),
             "dark": sum(1 for r in radar if "m" not in r)}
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
    n = max(1, tot["sure"] + tot["probable"] + tot["dark"])
    label = "RANDOM SPOTS" if chance else "REAL RADAR SHIPS"
    print(f"\n{label}: {n} | sure {tot['sure']} ({tot['sure']/n:.0%}) | probable {tot['probable']} "
          f"({tot['probable']/n:.0%}) | no AIS {tot['dark']} ({tot['dark']/n:.0%})")
    if not chance:
        json.dump(out, open(area.path("matches.json"), "w"), indent=1)
    return tot
