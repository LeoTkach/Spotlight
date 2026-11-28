"""
Self-check before a run or a demo: which parts of Spotlight work here, and what is missing.

    python -m spotlight.cli doctor                              on the host
    docker compose exec api python -m spotlight.cli doctor      inside the service (database and Redis reachable)

Prints one line per capability: ok, limited or unavailable, with the reason. Secrets are never
printed; network checks are single small requests.
"""

import os
import shutil
import sys
import time

import requests

TIMEOUT = 30
ROWS = []


def report(name, state, detail):
    ROWS.append((name, state, detail))


def check(name, fn):
    t0 = time.time()
    try:
        state, detail = fn()
    except Exception as e:
        state, detail = "unavailable", f"{type(e).__name__}: {str(e)[:120]}"
    report(name, state, f"{detail} ({time.time() - t0:.1f} s)")


def env_value(key):
    if os.environ.get(key):
        return os.environ[key]
    if os.path.exists(".env"):
        for line in open(".env"):
            k, _, v = line.strip().partition("=")
            if k.strip() == key and v.strip():
                return v.strip()
    return None


def gfw():
    from spotlight.adapters.gfw import client as gfw_api
    r = requests.get(f"{gfw_api.API}/vessels/search", headers=gfw_api.headers(), timeout=TIMEOUT,
                     params={"query": "9332810", "datasets[0]": "public-global-vessel-identity:latest", "limit": 1})
    if r.status_code == 200:
        return "ok", f"vessel identity search answered ({r.json().get('total', 0)} matches for a test IMO)"
    return "unavailable", f"HTTP {r.status_code}"


def gfw_presence():
    from spotlight.adapters.gfw import client as gfw_api
    geo = {"type": "Polygon", "coordinates": [[[10.4, 57.6], [10.5, 57.6], [10.5, 57.7], [10.4, 57.7], [10.4, 57.6]]]}
    r = requests.post(f"{gfw_api.API}/4wings/report", headers=gfw_api.headers(), timeout=TIMEOUT, json={"geojson": geo},
                      params={"datasets[0]": "public-global-presence:latest", "date-range": "2026-11-20,2026-11-21",
                              "format": "JSON", "spatial-resolution": "HIGH", "temporal-resolution": "HOURLY", "group-by": "FLAG"})
    return ("ok", "hourly AIS presence by area answered") if r.status_code == 200 else ("unavailable", f"HTTP {r.status_code}")


def planetary():
    from spotlight.pipeline import detect as sd
    items = sd.search(sd.open_catalog(), collections=["sentinel-1-rtc"], bbox=[10.4, 57.6, 10.5, 57.7],
                      datetime="2026-11-20/2026-11-25")
    return ("ok", f"Sentinel-1 RTC catalogue answered, {len(items)} scenes in a test week") if items else ("limited", "no scenes returned")


def overpass():
    try:
        r = requests.get("https://overpass-api.de/api/status", timeout=TIMEOUT, headers={"User-Agent": "spotlight/0.1"})
        problem = None if r.status_code == 200 else f"HTTP {r.status_code}"
    except requests.RequestException as e:
        problem = type(e).__name__
    return ("ok", "OpenStreetMap Overpass answered") if not problem else (
        "limited", f"{problem}; searches run without known objects, shipped seamarks in data/osm still work for the test areas")


def dma():
    r = requests.get("http://aisdata.ais.dk.s3.eu-central-1.amazonaws.com/", timeout=TIMEOUT,
                     params={"list-type": "2", "prefix": "aisdk-2026-11", "max-keys": "100"})
    if r.status_code != 200:
        return "unavailable", f"HTTP {r.status_code}"
    days = sorted(set(k[6:16] for k in __import__("re").findall(r"<Key>(aisdk-[0-9-]+)\.zip</Key>", r.text)))
    return "ok", f"Danish AIS archive answered, latest day {days[-1] if days else 'none'}"


def database():
    url = os.environ.get("DATABASE_URL")
    if not url:
        return "limited", "DATABASE_URL not set here; run inside the service: docker compose exec api python -m spotlight.cli doctor"
    import psycopg
    with psycopg.connect(url, connect_timeout=10) as c:
        tables = [r[0] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()]
        postgis = c.execute("SELECT extversion FROM pg_extension WHERE extname = 'postgis'").fetchone()
    return "ok", f"PostgreSQL reachable, PostGIS {postgis[0] if postgis else 'missing'}, tables: {', '.join(sorted(tables))}"


def redis_queue():
    url = os.environ.get("REDIS_URL")
    if not url:
        return "limited", "REDIS_URL not set here; run inside the service"
    from redis import Redis
    from rq import Queue
    r = Redis.from_url(url, socket_timeout=10)
    r.ping()
    return "ok", f"Redis reachable, {len(Queue('searches', connection=r))} searches queued"


def main():
    report("Python", "ok" if sys.version_info >= (3, 12) else "limited", sys.version.split()[0])
    for key in ("GFW_TOKEN", "DB_PASSWORD"):
        value = env_value(key)
        report(key, "ok" if value else "unavailable", "set" if value else "missing: copy .env.example to .env and fill it in")
    if env_value("GFW_TOKEN"):
        check("GFW vessel identity and events", gfw)
        check("GFW hourly AIS presence", gfw_presence)
    check("Planetary Computer (Sentinel-1, Sentinel-2)", planetary)
    check("OpenStreetMap seamarks", overpass)
    check("Danish AIS archive (DMA)", dma)
    check("PostgreSQL + PostGIS", database)
    check("Redis queue", redis_queue)
    free = shutil.disk_usage(".").free / 1e9
    report("Disk space", "ok" if free > 10 else "limited", f"{free:.0f} GB free (a day of Danish AIS is about 0.6 GB zipped)")
    try:
        mem = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9
        report("Memory", "ok" if mem >= 4 else "limited", f"{mem:.0f} GB (a 60 km area needs about 2.3 GB per worker)")
    except (ValueError, OSError):
        pass
    width = max(len(r[0]) for r in ROWS)
    for name, state, detail in ROWS:
        print(f"{name:<{width}}  {state:<11}  {detail}")
    sys.exit(1 if any(s == "unavailable" for _, s, _ in ROWS) else 0)


if __name__ == "__main__":
    main()
