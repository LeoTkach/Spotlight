"""
Build the data and radar images for the interactive map (site/).

  site/areas/<key>/data.json       passes, detections, AIS matches, known objects
  site/areas/<key>/img/<pass>.jpg  radar image of each pass, warped to Web Mercator for the map
  site/areas/index.json            the areas the map can show (its area switcher)
  site/index.html                  built from site/template.html (+ inlined Leaflet CSS)

build_area(area, start, end) for one area and period, write_index() and build_page() for the page.
Usage:  python build_site.py       (rebuild index.json and index.html only)
"""

import csv
import glob
import json
import os
import urllib.request
from datetime import datetime, timezone

import numpy as np
import rasterio
from PIL import Image
from rasterio.enums import Resampling
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT
from rasterio.warp import transform_bounds

import known_objects as ko
import pycountry
import run_series as rs
import sentinel2 as s2
import ship_detect as sd

PAGE_DIR = "site"
AREAS_DIR = "site/areas"
IMG_W = 1300
LEAFLET_CSS = "https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css"


def merc_grid(bbox):
    w, s, e, n = transform_bounds("EPSG:4326", "EPSG:3857", *bbox)
    h = int(round(IMG_W * (n - s) / (e - w)))
    return from_bounds(w, s, e, n, IMG_W, h), (h, IMG_W)


def render(src_path_or_url, out_jpg, land_merc, bbox):
    tr, shape = merc_grid(bbox)
    with rasterio.open(src_path_or_url) as src:
        with WarpedVRT(src, crs="EPSG:3857", transform=tr, width=shape[1], height=shape[0],
                       resampling=Resampling.average) as vrt:
            v = vrt.read(1).astype("float32")
            nd = vrt.nodata
    if nd is not None:
        v[v == nd] = np.nan
    v[~np.isfinite(v) | (v <= 0)] = np.nan
    db = 10 * np.log10(v)
    g = np.clip((db + 25) / 30, 0, 1)
    g = np.where(np.isfinite(g), g, 0)
    g = np.where(land_merc, 0.35 + 0.45 * g, g)
    rgb = np.stack([g * 0.92, g * 0.97, g], -1)
    Image.fromarray((rgb * 255).astype("uint8")).save(out_jpg, quality=72, optimize=True)


def flag_info(iso3):
    c = pycountry.countries.get(alpha_3=iso3) if iso3 else None
    return {"flag_name": getattr(c, "common_name", None) or c.name, "flag2": c.alpha_2} if c else {}


def stamp_to_iso(stamp):
    return datetime.strptime(stamp, "%Y-%m-%dT%H%M%S").replace(tzinfo=timezone.utc).isoformat()


def build_area(area, start, end, with_images=True, site_dir=None, optical=True):
    """Map data and radar images of the area's passes from start to end (YYYY-MM-DD), written to
    site_dir (default site/areas/<key>/). Returns the map data."""
    bbox = list(area.bbox)
    SITE = site_dir or os.path.join(AREAS_DIR, area.key)
    os.makedirs(f"{SITE}/img", exist_ok=True)
    cat = sd.open_catalog()
    tr, shape = merc_grid(bbox)
    land = sd.read_land_mask(cat, bbox, shape, tr, "EPSG:3857") if with_images else None

    pc = {i.properties["datetime"][:19].replace(":", ""): i
          for i in sd.search(cat, collections=["sentinel-1-rtc"], bbox=bbox,
                             datetime=f"{start}/{end}T23:59:59Z")}
    passes, detections = [], []
    mpath = os.path.join(area.out, "matches.json")
    matches = json.load(open(mpath)) if os.path.exists(mpath) else {}
    for stamp, f in rs.series_files(area, start, end):
        rows = list(csv.DictReader(open(f)))
        source = rows[0]["source"] if rows else ("copernicus" if stamp not in pc else "planetary-computer")
        img = f"img/{stamp}.jpg"
        if with_images and not os.path.exists(f"{SITE}/{img}"):
            render(pc[stamp].assets["vv"].href, f"{SITE}/{img}", land, bbox)
            print(f"  image {img}", flush=True)
        hour = int(stamp[11:13])
        passes.append({"id": stamp, "t": stamp_to_iso(stamp), "img": img,
                       "orbit": "morning (descending)" if hour < 12 else "evening (ascending)",
                       "source": "Copernicus Data Space" if source == "copernicus" else "Planetary Computer (Copernicus Sentinel-1 RTC)",
                       "satellite": pc[stamp].id[:3] if stamp in pc else "S1"})
        mt = matches.get(stamp)
        if mt:
            passes[-1]["gfw"] = {}
            passes[-1]["ais_only"] = [{**x, **flag_info(x["flag"])} for x in mt["ais_only"]
                                      if area.contains(x["lat"], x["lon"])]
        for r in rows:
            if not area.contains(float(r["lat"]), float(r["lon"])):
                continue
            det = {"p": stamp, "lat": round(float(r["lat"]), 5), "lon": round(float(r["lon"]), 5),
                   "len": int(float(r["length_m_est"])), "db": round(float(r["peak_vv_db"]), 1),
                   "land_m": int(float(r["dist_to_land_m"])), "status": r["status"]}
            if r.get("known"):
                det["known"] = r["known"]
            if mt and r["status"] == "ship":
                g = next((x for x in mt["radar"] if abs(x["lat"] - float(r["lat"])) < 1e-6
                          and abs(x["lon"] - float(r["lon"])) < 1e-6), None)
                if g:
                    m = g.get("m")
                    det["gfw"] = {"s": "lead" if not m else ("ais" if m["conf"] == "sure" else "unclear"),
                                  "flag": m["flag"] if m else "", "dist": m["dist"] if m else None,
                                  "still": m["still"] if m else None, "speed": m["speed"] if m else None,
                                  "reach": m["reach"] if m else None, "names": m.get("names", []) if m else [],
                                  "gap_min": mt.get("gap_min"), **(flag_info(m["flag"]) if m else {})}
            detections.append(det)

    if optical and with_images:
        add_optical(detections, cat, bbox, start, end, SITE)

    data = {
        "key": area.key,
        "name": area.name,
        "period": [start, end],
        "bbox": bbox,
        "generated": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "passes": passes,
        "detections": detections,
        "known": [k for k in ko.load(area) if area.contains(k["lat"], k["lon"])],
    }
    with open(f"{SITE}/data.json", "w") as fh:
        json.dump(data, fh, separators=(",", ":"))
    print(f"data.json: {len(passes)} passes, {len(detections)} detections "
          f"({os.path.getsize(f'{SITE}/data.json') // 1024} KB)")
    return data


def add_optical(detections, cat, bbox, start, end, site):
    """Sentinel-2 close-ups for ships without AIS and for large ships."""
    targets = [d for d in detections if d["status"] == "ship" and
               ((d.get("gfw") or {}).get("s") == "lead" or (d["len"] >= 150 and d["db"] >= 5))]
    if not targets:
        return
    items = s2.scenes(cat, bbox, start, end)
    os.makedirs(os.path.join(site, "s2"), exist_ok=True)
    for i, d in enumerate(targets):
        rel = f"s2/{d['p']}_{i}.jpg"
        t = datetime.fromisoformat(stamp_to_iso(d["p"]))
        meta = s2.chip(items, d["lat"], d["lon"], t, os.path.join(site, rel))
        d["s2"] = {**meta, "img": rel} if meta else {"none": True}
    print(f"Sentinel-2: {sum('img' in d['s2'] for d in targets)} of {len(targets)} ships had a clear image", flush=True)


def write_index():
    """site/areas/index.json: every area that has map data, for the page's area switcher."""
    areas = []
    for f in sorted(glob.glob(os.path.join(AREAS_DIR, "*", "data.json"))):
        d = json.load(open(f))
        areas.append({"key": d["key"], "name": d["name"], "bbox": d["bbox"], "period": d["period"],
                      "passes": len(d["passes"])})
    with open(os.path.join(AREAS_DIR, "index.json"), "w") as fh:
        json.dump(areas, fh, indent=1)
    print(f"index.json: {', '.join(a['name'] for a in areas)}")


def build_page():
    cache = f"{PAGE_DIR}/.leaflet.min.css"
    if not os.path.exists(cache):
        with urllib.request.urlopen(LEAFLET_CSS, timeout=60) as r:
            open(cache, "wb").write(r.read())
    css = open(cache).read()
    html = open(f"{PAGE_DIR}/template.html").read().replace("/*LEAFLET_CSS*/", css)
    open(f"{PAGE_DIR}/index.html", "w").write(html)
    print(f"index.html built ({os.path.getsize(f'{PAGE_DIR}/index.html') // 1024} KB)")


if __name__ == "__main__":
    write_index()
    build_page()
