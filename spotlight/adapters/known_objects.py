"""
Step 1 of the pipeline, BEFORE looking for ships: known objects at sea.

  - lighthouses, lights, buoys, beacons, platforms, wind turbines: OpenStreetMap seamarks (Overpass API)
  - small islands: ESA WorldCover land patches under 1 km2 (named from OpenStreetMap when possible).
    On radar an island with a lighthouse looks just like a bright ship.

A radar spot within an object's radius is that object, not a ship (ship_detect.run_on_item tags it
with status "known" and the object's name).

Output: output/<key>/known_objects.json (build(area)); load(area) reads it back.
retag(area) applies it to series CSVs made before this step existed.
"""

import csv
import glob
import json
import math
import os
import sys
import urllib.parse
import urllib.request

import numpy as np
from rasterio.transform import from_origin
from scipy import ndimage


OSM_CACHE_DIRS = ["output/osm", "data/osm"]
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://lz4.overpass-api.de/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
POINT_M = 150
ISLAND_MAX_KM2 = 1.0
ISLAND_PAD_M = 300
NAME_M = 500
RES = 0.0005


def kind_of(tags):
    t = tags.get("seamark:type", "")
    if tags.get("man_made") == "lighthouse" or t == "light_major":
        return "lighthouse"
    if t in ("light_vessel", "light_float"):
        return "light vessel"
    if t.startswith("light"):
        return "light"
    if t.startswith("buoy"):
        return "buoy"
    if t.startswith("beacon") or t == "daymark" or tags.get("man_made") == "beacon":
        return "beacon"
    if t == "platform" or tags.get("man_made") == "offshore_platform":
        return "platform"
    if t in ("pile", "mooring", "dolphin"):
        return "pile / mooring"
    if tags.get("generator:source") == "wind":
        return "wind turbine"
    if tags.get("place") in ("island", "islet"):
        return "island"
    return None


def _shared_cache(box):
    """An earlier OpenStreetMap answer whose box covers this one (output/osm/ or the shipped data/osm/)."""
    w, s, e, n = box
    for d in OSM_CACHE_DIRS:
        for f in glob.glob(os.path.join(d, "*.json")):
            try:
                cw, cs, ce, cn = map(float, os.path.basename(f)[:-5].split("_"))
            except ValueError:
                continue
            if cw <= w and cs <= s and ce >= e and cn >= n:
                return json.load(open(f))
    return None


def fetch_osm(area):
    cache = area.path("osm_seamarks.json")
    if os.path.exists(cache):
        return json.load(open(cache))
    w, s, e, n = area.work_bbox
    box = (round(w - 0.05, 4), round(s - 0.05, 4), round(e + 0.05, 4), round(n + 0.05, 4))
    shared = _shared_cache(box)
    if shared:
        json.dump(shared, open(cache, "w"))
        return shared
    b = f"{box[1]},{box[0]},{box[3]},{box[2]}"
    q = f"""[out:json][timeout:25];
(
  node["seamark:type"~"^(light|buoy|beacon|daymark|platform|pile|mooring|dolphin)"]({b});
  way["seamark:type"="platform"]({b});
  nwr["man_made"~"^(lighthouse|offshore_platform|beacon)$"]({b});
  node["generator:source"="wind"]({b});
  nwr["place"~"^(island|islet)$"]({b});
);
out center tags;"""
    import time
    data, err = None, None
    for url in OVERPASS:
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": "spotlight/0.1"})
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.load(r)
            break
        except Exception as e:
            err = e
            print(f"  Overpass {url}: {e}, retrying", flush=True)
            time.sleep(3)
    if data is None:
        raise RuntimeError(f"OpenStreetMap Overpass unavailable: {err}")
    json.dump(data, open(cache, "w"))
    os.makedirs(OSM_CACHE_DIRS[0], exist_ok=True)
    json.dump(data, open(os.path.join(OSM_CACHE_DIRS[0], "_".join(map(str, box)) + ".json"), "w"))
    return data


def _metres(lat1, lon1, lat2, lon2):
    dy = (lat2 - lat1) * 111_320
    dx = (lon2 - lon1) * 111_320 * math.cos(math.radians(lat1))
    return math.hypot(dx, dy)


def build(area):
    from spotlight.pipeline import detect as sd
    osm = []
    for el in fetch_osm(area)["elements"]:
        tags = el.get("tags", {})
        k = kind_of(tags)
        lat = el.get("lat", el.get("center", {}).get("lat"))
        lon = el.get("lon", el.get("center", {}).get("lon"))
        if k and lat is not None:
            osm.append({"kind": k, "name": tags.get("name:en") or tags.get("name") or tags.get("seamark:name") or "",
                        "lat": lat, "lon": lon})

    w, s, e, n = area.work_bbox
    shape = (int(round((n - s) / RES)), int(round((e - w) / RES)))
    land = sd.read_land_mask(sd.open_catalog(), list(area.work_bbox), shape, from_origin(w, n, RES, RES), "EPSG:4326")
    ky, kx = 111320 * RES, 111320 * math.cos(math.radians((s + n) / 2)) * RES
    lab, _ = ndimage.label(land, structure=np.ones((3, 3)))
    slices = ndimage.find_objects(lab)
    d_land = ndimage.distance_transform_edt(~land, sampling=(ky, kx))

    def cell(lat, lon):
        return (min(max(int((n - lat) / RES), 0), shape[0] - 1), min(max(int((lon - w) / RES), 0), shape[1] - 1))

    known = []
    names = [o for o in osm if o["kind"] == "island" and o["name"]]
    for i, sl in enumerate(slices, start=1):
        if sl is None:
            continue
        m = lab[sl] == i
        size_m2 = m.sum() * kx * ky
        if size_m2 > ISLAND_MAX_KM2 * 1e6 or m.sum() < 2:
            continue
        r, c = ndimage.center_of_mass(m)
        lat, lon = n - (sl[0].start + r + 0.5) * RES, w + (sl[1].start + c + 0.5) * RES
        near = sorted((_metres(lat, lon, o["lat"], o["lon"]), o["name"]) for o in names)
        name = near[0][1] if near and near[0][0] <= NAME_M else ""
        if not name:
            others = (lab != i) & land
            if float(ndimage.distance_transform_edt(~others, sampling=(ky, kx))[sl][m].min()) < NAME_M:
                continue
        known.append({"kind": "island", "name": name, "lat": round(lat, 5), "lon": round(lon, 5),
                      "km2": round(size_m2 / 1e6, 3), "r": int(math.sqrt(size_m2 / math.pi) + ISLAND_PAD_M),
                      "src": "ESA WorldCover" + (" + OpenStreetMap" if name else "")})
    known.sort(key=lambda k: -k["km2"])
    keep = []
    for k in known:
        if not k["name"] and any(_metres(k["lat"], k["lon"], o["lat"], o["lon"]) <= o["r"] + NAME_M for o in keep):
            continue
        keep.append(k)

    for o in osm:
        if o["kind"] == "island" or not (s <= o["lat"] <= n and w <= o["lon"] <= e):
            continue
        dl = float(d_land[cell(o["lat"], o["lon"])])
        if dl < sd.COAST_BUFFER_M:
            continue
        keep.append({"kind": o["kind"], "name": o["name"], "lat": round(o["lat"], 5), "lon": round(o["lon"], 5),
                     "r": POINT_M, "land_m": int(dl), "src": "OpenStreetMap"})
    json.dump(keep, open(area.path("known_objects.json"), "w"), indent=1)
    return keep


def land_distance(area, res=0.001):
    """Distance to land in metres for any point of the region (ESA WorldCover on a ~100 m grid).
    Returns (function(lat, lon) -> metres, STAC catalog)."""
    from spotlight.pipeline import detect as sd
    cat = sd.open_catalog()
    w, s, e, n = area.work_bbox
    shape = (int((n - s) / res), int((e - w) / res))
    land = sd.read_land_mask(cat, list(area.work_bbox), shape, from_origin(w, n, res, res), "EPSG:4326")
    kx = 111320 * math.cos(math.radians((s + n) / 2))
    dist = ndimage.distance_transform_edt(~land, sampling=(res * 111320, res * kx))

    def at(lat, lon):
        r = min(max(int((n - lat) / res), 0), shape[0] - 1)
        c = min(max(int((lon - w) / res), 0), shape[1] - 1)
        return float(dist[r, c])
    return at, cat


def load(area):
    path = os.path.join(area.out, "known_objects.json")
    return json.load(open(path)) if os.path.exists(path) else []


SMALL_KINDS = ("buoy", "beacon", "pile / mooring", "light")


def vessel_size(length_m, peak_db):
    """Same size rule as the matching (match_pass.vessel_class)."""
    return peak_db >= 3 or (length_m >= 100 and peak_db >= 0)


def match(lat, lon, known, big=False):
    """The known object this radar spot sits on, or None. A buoy or beacon is small: a ship-sized
    return next to one is a ship passing it, so for big returns only lighthouses, platforms and
    islands count."""
    best = None
    for k in known:
        if big and k["kind"] in SMALL_KINDS:
            continue
        d = _metres(lat, lon, k["lat"], k["lon"])
        if d <= k["r"] and (best is None or d < best[0]):
            best = (d, k)
    return best[1] if best else None


def label(k):
    return f"{k['kind']}{': ' + k['name'] if k['name'] else ''}"


def retag(area):
    """Apply the known objects to series CSVs made before this step existed."""
    known = load(area)
    for f in sorted(glob.glob(os.path.join(area.out, "series", "ships_*.csv"))):
        rows = list(csv.DictReader(open(f)))
        if not rows:
            continue
        cols = list(rows[0].keys()) + [c for c in ("known", "status_detector") if c not in rows[0]]
        n = 0
        for r in rows:
            r.setdefault("status_detector", r["status"])
            k = match(float(r["lat"]), float(r["lon"]), known,
                      vessel_size(float(r["length_m_est"]), float(r["peak_vv_db"])))
            r["known"] = label(k) if k else ""
            r["status"] = "known" if k else r["status_detector"]
            n += bool(k)
        with open(f, "w", newline="") as fh:
            wr = csv.DictWriter(fh, fieldnames=cols)
            wr.writeheader()
            wr.writerows(rows)
        print(f"  {os.path.basename(f)}: {n} radar spots on known objects")
