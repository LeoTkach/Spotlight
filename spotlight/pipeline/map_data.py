"""
Build the data and radar images for the interactive map (site/).

  site/areas/<key>/data.json       passes, detections, AIS matches, known objects
  site/areas/<key>/history.json    draught history of ships identified by Danish AIS
  site/areas/<key>/img/<pass>.jpg  radar image of each pass, warped to Web Mercator for the map
  site/areas/index.json            the areas the map can show (its area switcher)
  site/index.html                  built from site/template.html (+ inlined Leaflet CSS)

build_area(area, start, end) for one area and period, write_index() and build_page() for the page.
Usage:  python -m spotlight.cli map      (rebuild index.json and index.html only)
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

from spotlight.pipeline import match_dma as dm
from spotlight.pipeline import draught_history as dh
from spotlight.adapters.gfw import vessels as gv
from spotlight.adapters import known_objects as ko
import pycountry
from spotlight.pipeline import series as rs
from spotlight.adapters.copernicus import sentinel2 as s2
from spotlight.pipeline import detect as sd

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
    s2_items = s2.scenes(cat, bbox, start, end) if optical and with_images else []
    mpath = os.path.join(area.out, "matches.json")
    matches = json.load(open(mpath)) if os.path.exists(mpath) else {}
    dma = dm.load(area) or {}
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
                       "satellite": pc[stamp].id[:3] if stamp in pc else "S1",
                       "coverage": round(sd.coverage(pc[stamp], bbox), 2) if stamp in pc else None})
        if optical and with_images:
            passes[-1]["s2"] = pass_optical(s2_items, stamp, tr, shape, SITE)
        mt = matches.get(stamp)
        if mt:
            passes[-1]["gfw"] = {}
            passes[-1]["ais_only"] = [{**x, **flag_info(x["flag"])} for x in mt["ais_only"]
                                      if area.contains(x["lat"], x["lon"])]
        dp = (dma.get("passes") or {}).get(stamp)
        if dp:
            passes[-1]["dma"] = {"ais_ships": dp["ais_ships"],
                                 "ais_only": [x for x in dp["ais_only"] if area.contains(x["lat"], x["lon"])]}
        for r in rows:
            if not area.contains(float(r["lat"]), float(r["lon"])):
                continue
            det = {"p": stamp, "lat": round(float(r["lat"]), 5), "lon": round(float(r["lon"]), 5),
                   "len": int(float(r["length_m_est"])), "db": round(float(r["peak_vv_db"]), 1),
                   "land_m": int(float(r["dist_to_land_m"])), "status": r["status"]}
            if r.get("known"):
                det["known"] = r["known"]
            det["radar"] = {k: float(r[c]) for k, c in (("vh", "vh_contrast_db"), ("ghost", "ghost_db"),
                                                         ("axis", "axis_deg"), ("elong", "elong")) if r.get(c) not in (None, "")}
            if mt and r["status"] == "ship":
                g = next((x for x in mt["radar"] if abs(x["lat"] - float(r["lat"])) < 1e-6
                          and abs(x["lon"] - float(r["lon"])) < 1e-6), None)
                if g:
                    m = g.get("m")
                    cell = {}
                    if m:
                        info = flag_info(m["flag"])
                        cell = {"cell_flag": m["flag"], "cell_flag_name": info.get("flag_name"), "cell_flag2": info.get("flag2"),
                                "dist": m["dist"], "still": m["still"], "speed": m["speed"], "reach": m["reach"],
                                "gap_min": m.get("gap_min"), "hour": m.get("hour")}
                    det["gfw"] = {"s": ("unconfirmed" if g.get("check") else "lead") if not m else ("ais" if m["conf"] == "sure" else "unclear"),
                                  "check": g.get("check"), **cell}
            if dp and r["status"] == "ship":
                x = next((x for x in dp["radar"] if abs(x["lat"] - float(r["lat"])) < 1e-6
                          and abs(x["lon"] - float(r["lon"])) < 1e-6), None)
                if x:
                    det["dma"] = {k: v for k, v in x.items() if k not in ("lat", "lon")}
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
    if dma:
        data["dma"] = {"source": dma["source"], "state": dma["state"], "days": dma["days"], "rules": dma["rules"]}
    vessels = gv.load(area, start, end)
    if vessels:
        with open(f"{SITE}/vessels.json", "w") as fh:
            json.dump(vessels, fh, separators=(",", ":"))
        data["vessels"] = {"file": "vessels.json", "returned": vessels["vessels_returned"],
                           "profiled": vessels["vessels_profiled"],
                           "tankers": sum(v["is_tanker"] for v in vessels["vessels"])}
    history = dh.load(area)
    if history:
        with open(f"{SITE}/history.json", "w") as fh:
            json.dump(history, fh, separators=(",", ":"), ensure_ascii=False)
        data["history"] = {"file": "history.json", "ships": len(history["ships"])}
    with open(f"{SITE}/data.json", "w") as fh:
        json.dump(data, fh, separators=(",", ":"))
    print(f"data.json: {len(passes)} passes, {len(detections)} detections "
          f"({os.path.getsize(f'{SITE}/data.json') // 1024} KB)")
    return data


def pass_optical(items, stamp, tr, shape, site):
    """Sentinel-2 image of the whole area nearest to this radar pass, cached next to the radar image."""
    rel = f"s2/pass_{stamp}.jpg"
    meta_path = os.path.join(site, f"s2/pass_{stamp}.json")
    if os.path.exists(meta_path):
        return json.load(open(meta_path))
    os.makedirs(os.path.join(site, "s2"), exist_ok=True)
    meta = s2.area_image(items, datetime.fromisoformat(stamp_to_iso(stamp)), tr, shape, os.path.join(site, rel))
    meta = {**meta, "img": rel} if meta else {"none": True}
    json.dump(meta, open(meta_path, "w"))
    print(f"  Sentinel-2 for {stamp}: {meta.get('t', 'none')}", flush=True)
    return meta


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
        d["s2"] = {**meta, "img": rel} if "t" in meta else meta
    print(f"Sentinel-2: {sum('img' in d['s2'] for d in targets)} of {len(targets)} candidates had a clear image", flush=True)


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


def main():
    write_index()
    build_page()


if __name__ == "__main__":
    main()
