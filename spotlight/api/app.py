"""HTTP API: start a search for an area and period, follow it, get its map data.

SPOTLIGHT_ORIGINS   comma-separated page origins allowed to call the API from another site, such
                    as the published page on Vercel reaching this service through a tunnel
SPOTLIGHT_DEMO_KEY  when set, starting a search and recording a decision need this key in the
                    X-Spotlight-Key header; reading stays open
SPOTLIGHT_MAX_QUEUE        searches waiting or running at once before new ones are turned away (default 6)
SPOTLIGHT_SEARCHES_PER_IP  new searches one visitor may start per hour (default 3); repeating a search
                           that already exists is free
"""

import hmac
import math
import os
from datetime import date, datetime, timedelta, timezone

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from typing import Literal

from pydantic import BaseModel, Field
from redis import Redis
from rq import Callback, Queue
from rq.job import Job

from spotlight.db import store as db

MAX_SIDE_KM = 60
MIN_SIDE_KM = 2
MAX_DAYS = 14
FIRST_DAY = date(2017, 1, 1)
AIS_DELAY_DAYS = 4

redis = Redis.from_url(os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
queue = Queue("searches", connection=redis)


ORIGINS = [o.strip() for o in os.environ.get("SPOTLIGHT_ORIGINS", "").split(",") if o.strip()]
DEMO_KEY = os.environ.get("SPOTLIGHT_DEMO_KEY") or None
MAX_QUEUE = int(os.environ.get("SPOTLIGHT_MAX_QUEUE", "6"))
SEARCHES_PER_IP = int(os.environ.get("SPOTLIGHT_SEARCHES_PER_IP", "3"))

app = FastAPI(title="Spotlight API")
if ORIGINS:
    app.add_middleware(CORSMiddleware, allow_origins=ORIGINS, allow_methods=["GET", "POST"],
                       allow_headers=["Content-Type", "X-Spotlight-Key", "ngrok-skip-browser-warning"])


def writer(x_spotlight_key: str | None = Header(default=None)):
    if DEMO_KEY and not hmac.compare_digest((x_spotlight_key or "").encode(), DEMO_KEY.encode()):
        raise HTTPException(401, "This Spotlight service needs the demo key to start searches and record decisions.")


class SearchIn(BaseModel):
    bbox: list[float] = Field(min_length=4, max_length=4, description="west, south, east, north")
    start: date
    end: date
    name: str | None = Field(default=None, max_length=80)


class ReviewIn(BaseModel):
    scope: str = Field(pattern=r"^(search:\d+|area:[a-z0-9-]{1,40})$")
    subject_kind: Literal["vessel", "radar_candidate"]
    subject_id: str = Field(min_length=1, max_length=120)
    decision: Literal["explained", "needs_more_evidence", "referred"]
    note: str = Field(default="", max_length=2000)


def side_km(bbox):
    w, s, e, n = bbox
    return (e - w) * 111.32 * math.cos(math.radians((s + n) / 2)), (n - s) * 111.32


def check(req):
    w, s, e, n = req.bbox
    if not (-180 <= w < e <= 180 and -85 <= s < n <= 85):
        raise HTTPException(422, "The area must be west < east and south < north, in degrees.")
    wk, hk = side_km(req.bbox)
    if max(wk, hk) > MAX_SIDE_KM or min(wk, hk) < MIN_SIDE_KM:
        raise HTTPException(422, f"Each side of the area must be {MIN_SIDE_KM}-{MAX_SIDE_KM} km "
                                 f"(this one is {wk:.0f} x {hk:.0f} km).")
    last_day = datetime.now(timezone.utc).date() - timedelta(days=AIS_DELAY_DAYS)
    if req.start > req.end:
        raise HTTPException(422, "The start date must not be after the end date.")
    if req.start < FIRST_DAY:
        raise HTTPException(422, f"Radar images start on {FIRST_DAY}.")
    if req.end > last_day:
        raise HTTPException(422, f"AIS arrives about {AIS_DELAY_DAYS} days late: the last day you can "
                                 f"search is {last_day}.")
    if (req.end - req.start).days + 1 > MAX_DAYS:
        raise HTTPException(422, f"Search at most {MAX_DAYS} days at a time.")


def public(s):
    return {"id": s["id"], "name": s["name"], "bbox": [s["w"], s["s"], s["e"], s["n"]],
            "start": s["start_date"].isoformat(), "end": s["end_date"].isoformat(),
            **{k: s[k] for k in ("status", "step", "passes_done", "passes_total", "error") if k in s}}


def client_ip(request):
    """The visitor's address: the first X-Forwarded-For entry set by the tunnel and Caddy, else the socket's."""
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def admit(request):
    """Turn a new search away, with a reason, when the workers are full or this visitor has started enough."""
    busy = queue.count + queue.started_job_registry.count
    if busy >= MAX_QUEUE:
        raise HTTPException(429, f"Spotlight is busy: {busy} searches are already waiting or running. "
                                 "Open a test case, or try again in a few minutes.")
    key = f"searches-per-ip:{client_ip(request)}"
    n = redis.incr(key)
    if n == 1:
        redis.expire(key, 3600)
    if n > SEARCHES_PER_IP:
        raise HTTPException(429, f"You have started {SEARCHES_PER_IP} searches in the last hour. "
                                 "Open one of them, or a test case, and try again later.")


@app.post("/api/searches", status_code=201, dependencies=[Depends(writer)])
def create_search(req: SearchIn, request: Request):
    check(req)
    bbox = [round(x, 4) for x in req.bbox]
    existing = db.find_search(bbox, req.start, req.end)
    if existing:
        return {"id": existing}
    admit(request)
    lat, lon = (bbox[1] + bbox[3]) / 2, (bbox[0] + bbox[2]) / 2
    name = req.name or f"{abs(lat):.2f}°{'N' if lat >= 0 else 'S'} {abs(lon):.2f}°{'E' if lon >= 0 else 'W'}"
    search_id = db.create_search(name, bbox, req.start, req.end)
    queue.enqueue("spotlight.worker.jobs.run_search", search_id, job_timeout="2h", job_id=f"search-{search_id}",
                  on_failure=Callback(db.mark_failed))
    return {"id": search_id}


@app.get("/api/searches")
def list_searches():
    return [public(s) for s in db.recent_searches()]


def crashed(search_id):
    """The worker process was killed (for example out of memory), so RQ never ran the failure callback."""
    try:
        job = Job.fetch(f"search-{search_id}", connection=redis)
    except Exception:
        return None
    if job.get_status() not in ("failed", "stopped", "canceled"):
        return None
    info = (job.latest_result().exc_string if job.latest_result() else "") or ""
    if "signal 9" in info or "terminated unexpectedly" in info:
        return "The worker ran out of memory. Draw a smaller area."
    return info.strip().splitlines()[-1][:300] if info.strip() else "The worker stopped."


@app.get("/api/searches/{search_id}")
def get_search(search_id: int):
    s = db.get_search(search_id)
    if not s:
        raise HTTPException(404, "No such search.")
    if s["status"] in ("queued", "running"):
        error = crashed(search_id)
        if error:
            db.update_search(search_id, status="failed", error=error)
            s = db.get_search(search_id)
    return public(s)


@app.get("/api/searches/{search_id}/data")
def get_data(search_id: int):
    s = db.get_search(search_id)
    if not s:
        raise HTTPException(404, "No such search.")
    if s["status"] != "done":
        raise HTTPException(409, f"The search is {s['status']}.")
    return db.get_results(search_id)


@app.post("/api/reviews", status_code=201, dependencies=[Depends(writer)])
def add_review(req: ReviewIn):
    r = db.add_review(req.scope, req.subject_kind, req.subject_id, req.decision, req.note.strip())
    return {**r, "created_at": r["created_at"].isoformat()}


@app.get("/api/reviews")
def list_reviews(scope: str):
    return [{**r, "created_at": r["created_at"].isoformat()} for r in db.reviews(scope)]


@app.get("/api/health")
def health():
    db.ping()
    redis.ping()
    return {"ok": True, "last_day": (datetime.now(timezone.utc).date() - timedelta(days=AIS_DELAY_DAYS)).isoformat(),
            "max_side_km": MAX_SIDE_KM, "min_side_km": MIN_SIDE_KM, "max_days": MAX_DAYS, "first_day": FIRST_DAY.isoformat(),
            "key_required": bool(DEMO_KEY)}
