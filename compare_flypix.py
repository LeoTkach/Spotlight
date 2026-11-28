"""
Compare what FlyPix AI found with what our detector found on the same Sentinel-1 scene.

Export the FlyPix detections as GeoJSON (points, boxes or polygons; WGS84 or any CRS
named in the file) and run:

    python compare_flypix.py flypix/flypix_export.geojson 2026-11-17

Each object is reduced to its centre. Same object = centres closer than MATCH_M.
"""

import json
import sys

import numpy as np
from rasterio.warp import transform

from spotlight.pipeline import detect as sd

MATCH_M = 150


def centres(path):
    gj = json.load(open(path))
    crs = (gj.get("crs") or {}).get("properties", {}).get("name", "EPSG:4326")
    crs = crs.replace("urn:ogc:def:crs:EPSG::", "EPSG:").replace("urn:ogc:def:crs:OGC:1.3:CRS84", "EPSG:4326")
    pts = []
    for f in gj.get("features", []):
        g = f.get("geometry") or {}
        coords = np.array(_flatten(g.get("coordinates", [])), dtype=float).reshape(-1, 2)
        if coords.size == 0:
            continue
        x, y = coords[:, 0].mean(), coords[:, 1].mean()
        pts.append({"x": x, "y": y, "props": f.get("properties", {})})
    if crs != "EPSG:4326" and pts:
        lon, lat = transform(crs, "EPSG:4326", [p["x"] for p in pts], [p["y"] for p in pts])
        for p, a, b in zip(pts, lon, lat):
            p["x"], p["y"] = a, b
    return [{"lat": p["y"], "lon": p["x"], "props": p["props"]} for p in pts]


def _flatten(c):
    if c and isinstance(c[0], (int, float)):
        return [c[:2]]
    out = []
    for x in c:
        out += _flatten(x)
    return out


def main():
    path, date = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else "2026-11-17")
    fp = centres(path)
    ours = json.load(open(f"flypix/our_detections_{date}.geojson"))["features"]
    ours = [{"lat": f["geometry"]["coordinates"][1], "lon": f["geometry"]["coordinates"][0], **f["properties"]}
            for f in ours]
    our_ships = [o for o in ours if o["status"] == "ship"]

    def near(p, objs):
        if not objs:
            return None, 1e9
        d = [sd._metres(p["lat"], p["lon"], o["lat"], o["lon"]) for o in objs]
        i = int(np.argmin(d))
        return objs[i], d[i]

    both = [(s, *near(s, fp)) for s in our_ships]
    found = [b for b in both if b[2] <= MATCH_M]
    missed = [b for b in both if b[2] > MATCH_M]
    extra = []
    for p in fp:
        o, d = near(p, ours)
        if d > MATCH_M:
            extra.append((p, "new"))
        elif o["status"] != "ship":
            extra.append((p, f"we called it '{o['status']}'"))

    print(f"FlyPix objects: {len(fp)} | our ships: {len(our_ships)}")
    print(f"  found by both: {len(found)}")
    for s, p, d in found:
        print(f"    our #{s['id']} {s['lat']:.4f},{s['lon']:.4f} ~{s['length_m_est']} m  <-> FlyPix {int(d)} m away {p['props'] or ''}")
    print(f"  only ours (FlyPix missed): {len(missed)}")
    for s, p, d in missed:
        print(f"    our #{s['id']} {s['lat']:.4f},{s['lon']:.4f} ~{s['length_m_est']} m {s['peak_vv_db']} dB")
    print(f"  only FlyPix, or FlyPix calls it a ship where we did not: {len(extra)}")
    for p, why in extra:
        print(f"    {p['lat']:.4f},{p['lon']:.4f} ({why}) {p['props'] or ''}")


if __name__ == "__main__":
    main()
