"""
Static export for the published (read-only) site, e.g. on Vercel.

    python export_site.py            writes and validates public/

public/ holds the page, the precomputed areas (only data.json and the files it references) and
runtime.json in published mode with no API address: live search and analyst decisions need the
local Spotlight service. The export is refused when a referenced file is missing or when a secret
or a local path would ship.
"""

import glob
import json
import os
import shutil
import sys

SRC = "site"
OUT = "public"
SECRET_KEYS = ("GFW_TOKEN", "DB_PASSWORD")


def secrets():
    found = []
    if os.path.exists(".env"):
        for line in open(".env"):
            key, _, value = line.strip().partition("=")
            if key in SECRET_KEYS and len(value.strip()) >= 8:
                found.append(value.strip())
    return found


def referenced(area_dir):
    data = json.load(open(os.path.join(area_dir, "data.json")))
    refs = [p["img"] for p in data["passes"]]
    refs += [p["s2"]["img"] for p in data["passes"] if (p.get("s2") or {}).get("img")]
    refs += [d["s2"]["img"] for d in data["detections"] if (d.get("s2") or {}).get("img")]
    if data.get("vessels"):
        refs.append(data["vessels"]["file"])
    return refs


def main():
    if os.path.exists(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    shutil.copy(os.path.join(SRC, "index.html"), OUT)
    os.makedirs(os.path.join(OUT, "areas"))
    shutil.copy(os.path.join(SRC, "areas", "index.json"), os.path.join(OUT, "areas"))
    json.dump({"mode": "published", "api": None}, open(os.path.join(OUT, "runtime.json"), "w"))

    problems = []
    for area in json.load(open(os.path.join(SRC, "areas", "index.json"))):
        src_dir = os.path.join(SRC, "areas", area["key"])
        out_dir = os.path.join(OUT, "areas", area["key"])
        for ref in ["data.json"] + referenced(src_dir):
            src = os.path.join(src_dir, ref)
            if not os.path.exists(src):
                problems.append(f"missing {area['key']}/{ref}")
                continue
            os.makedirs(os.path.dirname(os.path.join(out_dir, ref)), exist_ok=True)
            shutil.copy(src, os.path.join(out_dir, ref))
    keys = secrets()
    for f in glob.glob(os.path.join(OUT, "**", "*"), recursive=True):
        if os.path.isdir(f) or not f.endswith((".html", ".json")):
            continue
        text = open(f, encoding="utf-8", errors="ignore").read()
        if any(k in text for k in keys):
            problems.append(f"secret in {f}")
        if "/Users/" in text or "/private/" in text:
            problems.append(f"local path in {f}")
    size = sum(os.path.getsize(f) for f in glob.glob(os.path.join(OUT, "**", "*"), recursive=True) if os.path.isfile(f))
    if problems:
        print("EXPORT REFUSED:\n  " + "\n  ".join(problems))
        shutil.rmtree(OUT)
        sys.exit(1)
    print(f"public/ ready: {len(glob.glob(os.path.join(OUT, '**', '*'), recursive=True))} files, {size / 1e6:.1f} MB, "
          f"all references present, no secrets or local paths")


if __name__ == "__main__":
    main()
