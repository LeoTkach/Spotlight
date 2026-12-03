"""Postgres (PostGIS) access: searches, their map data, detections and review actions.
The schema is created and changed by Alembic (migrations/), never here."""

import json
import os

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

POOL_SIZE = int(os.environ.get("SPOTLIGHT_DB_POOL", "8"))
_pool = None


def connect():
    """A connection from this process's pool, returned to it when the `with` block ends. Every API copy and
    worker keeps at most POOL_SIZE connections, so many pages polling at once cannot exhaust Postgres."""
    global _pool
    if _pool is None:
        _pool = ConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=POOL_SIZE, timeout=15,
                               kwargs={"row_factory": dict_row, "autocommit": True}, open=True)
    return _pool.connection()


def create_search(name, bbox, start, end):
    w, s, e, n = bbox
    with connect() as c:
        return c.execute(
            "INSERT INTO searches (name, area, start_date, end_date) "
            "VALUES (%s, ST_MakeEnvelope(%s, %s, %s, %s, 4326), %s, %s) RETURNING id",
            (name, w, s, e, n, start, end)).fetchone()["id"]


def find_search(bbox, start, end):
    """An earlier search of the same box and period that is queued, running or done."""
    w, s, e, n = bbox
    with connect() as c:
        row = c.execute(
            "SELECT id FROM searches WHERE start_date = %s AND end_date = %s AND status <> 'failed' "
            "AND ST_Equals(area, ST_MakeEnvelope(%s, %s, %s, %s, 4326)) ORDER BY id DESC LIMIT 1",
            (start, end, w, s, e, n)).fetchone()
    return row["id"] if row else None


def get_search(search_id):
    with connect() as c:
        return c.execute(
            "SELECT id, name, start_date, end_date, status, step, passes_done, passes_total, error, "
            "ST_XMin(area) AS w, ST_YMin(area) AS s, ST_XMax(area) AS e, ST_YMax(area) AS n, "
            "created_at, updated_at FROM searches WHERE id = %s", (search_id,)).fetchone()


def recent_searches(limit=20):
    with connect() as c:
        return c.execute(
            "SELECT id, name, start_date, end_date, ST_XMin(area) AS w, ST_YMin(area) AS s, "
            "ST_XMax(area) AS e, ST_YMax(area) AS n FROM searches WHERE status = 'done' "
            "ORDER BY id DESC LIMIT %s", (limit,)).fetchall()


def update_search(search_id, **fields):
    cols = ", ".join(f"{k} = %s" for k in fields)
    with connect() as c:
        c.execute(f"UPDATE searches SET {cols}, updated_at = now() WHERE id = %s",
                  (*fields.values(), search_id))


def save_results(search_id, data):
    rows = []
    for d in data["detections"]:
        g = d.get("gfw") or {}
        p = next(p for p in data["passes"] if p["id"] == d["p"])
        rows.append((search_id, p["t"], d["lon"], d["lat"], d["len"], d["db"], d["status"],
                     g.get("s"), g.get("cell_flag") or None))
    with connect() as c:
        with c.transaction():
            c.execute("DELETE FROM detections WHERE search_id = %s", (search_id,))
            c.execute("INSERT INTO search_results (search_id, data) VALUES (%s, %s) "
                      "ON CONFLICT (search_id) DO UPDATE SET data = EXCLUDED.data",
                      (search_id, json.dumps(data)))
            with c.cursor() as cur:
                cur.executemany(
                    "INSERT INTO detections (search_id, pass_time, geom, length_m, peak_db, status, ais, ais_flag) "
                    "VALUES (%s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s, %s, %s, %s, %s)", rows)


def get_results(search_id):
    with connect() as c:
        row = c.execute("SELECT data FROM search_results WHERE search_id = %s", (search_id,)).fetchone()
    return row["data"] if row else None


def add_review(scope, subject_kind, subject_id, decision, note):
    """Append an analyst decision; earlier decisions are never changed."""
    with connect() as c:
        return c.execute(
            "INSERT INTO review_actions (scope, subject_kind, subject_id, decision, note) VALUES (%s, %s, %s, %s, %s) "
            "RETURNING id, scope, subject_kind, subject_id, decision, note, reviewer, created_at",
            (scope, subject_kind, subject_id, decision, note)).fetchone()


def reviews(scope):
    with connect() as c:
        return c.execute(
            "SELECT id, scope, subject_kind, subject_id, decision, note, reviewer, created_at FROM review_actions "
            "WHERE scope = %s ORDER BY created_at, id", (scope,)).fetchall()


def mark_failed(job, connection, exc_type, exc_value, tb):
    """RQ failure callback: a job that crashed, even before it started, must not stay queued."""
    update_search(job.args[0], status="failed", error=f"{exc_type.__name__}: {exc_value}"[:500])


def ping():
    with connect() as c:
        c.execute("SELECT 1")
