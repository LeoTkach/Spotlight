"""
What changed while an identified ship was out of sight of Danish AIS.

For every radar candidate that Danish AIS identified on a pass of the area (match_dma), and for every named
vessel of the area (adapters/gfw/vessels.py) wherever the area is, the ship's own Danish AIS reports up to
the image time (or the end of the period) are searched back to HISTORY_DAYS before the end of the period
for the latest gap of at least MIN_GAP_H:
where and when it was last seen before the gap, where it came back, and the draught and destination it
reported on each side. A draught that rose by LOADED_RISE_M or more means it took on cargo while unseen.

For the gap:
    port visits (Global Fishing Watch, inferred from AIS; none found does not prove it did not stop)
    the ship's entries in OpenSanctions maritime (sanctions lists, shadow fleet reports, detentions)

"lists" also holds those entries for every identified or named ship of the area, by IMO, with or without
Danish AIS: the map shows them on each ship's case.

Draught and destination are typed in by the crew: the result is a question for the analyst.

Input: the area's Danish AIS identities and named vessels, and every Danish AIS day of the history window reduced with
dma.reduce(day). Up to MAX_REDUCE missing days are downloaded and reduced; with more missing the step
stops, because a missing day would look like a gap.
Output: output/<key>/history.json, copied next to the map data by map_data.build_area.

    python -m spotlight.cli run belt --steps history
"""

import csv
import json
import os
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

from spotlight.adapters import dma
from spotlight.adapters.gfw import client as gfw
from spotlight.adapters.gfw import vessels as gv
from spotlight.pipeline import match_dma as dm

HISTORY_DAYS = 45
MIN_GAP_H = 12
SIDE_H = 6
LOADED_RISE_M = 3
MAX_REDUCE = 7
SANCTIONS = "data/opensanctions/maritime.csv"
SANCTIONS_URL = "https://data.opensanctions.org/artifacts/maritime/20261128150306-ewx/maritime.csv"


def sanctions():
    """IMO -> OpenSanctions maritime entries: risk tags and the datasets that list the vessel."""
    if not os.path.exists(SANCTIONS):
        os.makedirs(os.path.dirname(SANCTIONS), exist_ok=True)
        r = requests.get(SANCTIONS_URL, timeout=120)
        r.raise_for_status()
        open(SANCTIONS, "wb").write(r.content)
    out = defaultdict(lambda: {"risk": set(), "datasets": set()})
    for r in csv.DictReader(open(SANCTIONS, encoding="utf-8")):
        if r["type"] == "VESSEL" and r["imo"]:
            e = out[r["imo"].replace("IMO", "")]
            e["risk"] |= set(filter(None, r["risk"].split(";")))
            e["datasets"] |= set(filter(None, r["datasets"].split(";")))
    return out


def _reports(mmsis, first, last):
    days = list(dm._days(first, last))
    missing = [d for d in days if not os.path.exists(os.path.join(dma.REDUCED, f"{d}.pkl"))]
    if len(missing) > MAX_REDUCE:
        raise RuntimeError(f"{len(missing)} days of Danish AIS between {first} and {last} are not reduced; "
                           f"at most {MAX_REDUCE} are downloaded here (about 0.6 GB each)")
    for d in missing:
        dma.reduce(d)
    parts = []
    for d in days:
        x = pd.read_pickle(os.path.join(dma.REDUCED, f"{d}.pkl"))
        parts.append(x[x.mmsi.isin(mmsis)])
    df = pd.concat(parts, ignore_index=True)
    for c in ("imo", "name", "destination"):
        df[c] = df[c].astype(str).replace({"nan": None, "Unknown": None})
    return df.sort_values("t")


def _iso(t):
    return datetime.fromtimestamp(int(t), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _side(r, near):
    dest = near.destination.dropna()
    draught = near.draught.dropna()
    return {"t": _iso(r.t), "lat": round(float(r.lat), 4), "lon": round(float(r.lon), 4),
            "draught_m": round(float(draught.median()), 1) if len(draught) else None,
            "destination": dest.iloc[-1] if len(dest) else None}


def _history(g, t):
    """The ship's latest gap before time t, with its draught and destination on each side."""
    g = g[g.t <= t + 60]
    if g.empty:
        return None
    now = g[g.t >= t - 3600]
    out = {"now": _side(g.iloc[-1], now if len(now) else g.tail(1)), "since": _iso(g.t.iloc[0])}
    gaps = g.t.diff()
    k = gaps[gaps > MIN_GAP_H * 3600].index
    if not len(k):
        out["gap"] = None
        return out
    i = g.index.get_loc(k[-1])
    before, after = g.iloc[i - 1], g.iloc[i]
    out["gap"] = {"hours": round((after.t - before.t) / 3600, 1),
                  "last_seen": _side(before, g[(g.t >= before.t - SIDE_H * 3600) & (g.t <= before.t)]),
                  "back": _side(after, g[(g.t >= after.t) & (g.t <= after.t + SIDE_H * 3600)])}
    b, n = out["gap"]["last_seen"]["draught_m"], out["now"]["draught_m"]
    out["draught_change_m"] = round(n - b, 1) if b is not None and n is not None else None
    out["loaded_unseen"] = out["draught_change_m"] is not None and out["draught_change_m"] >= LOADED_RISE_M
    return out


def _ports(imo, first, last):
    """GFW port visits of the vessel (by IMO) starting between first and last (ISO times)."""
    r = requests.get(f"{gfw.API}/vessels/search", headers=gfw.headers(), timeout=60,
                     params={"query": imo, "datasets[0]": gv.IDENTITY})
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"
    ids = sorted({c["vesselId"] for e in r.json().get("entries", []) for c in e.get("combinedSourcesInfo") or []})
    if not ids:
        return None, "vessel not found in Global Fishing Watch"
    d0 = (datetime.fromisoformat(first[:10]) - timedelta(days=1)).date().isoformat()
    d1 = (datetime.fromisoformat(last[:10]) + timedelta(days=1)).date().isoformat()
    ev, _, state = gv._events({"datasets": [gv.DATASETS["port_visit"]], "vessels": ids, "startDate": d0, "endDate": d1})
    visits = [gv._event(e, "port_visit") for e in ev]
    visits = [{"port": v["port"], "country": v["port_country"], "start": v["start"], "end": v["end"], "hours": v["hours"]}
              for v in visits if first <= (v["start"] or "") <= last]
    return sorted(visits, key=lambda v: v["start"] or ""), state


def _entry(g, t, mmsi, imo, name, listed):
    h = _history(g, t) if g is not None else None
    if not h:
        return None
    imo = imo or (g.imo.dropna().iloc[-1] if g.imo.notna().any() else None)
    e = listed.get(imo) if imo else None
    return {"mmsi": str(mmsi), "imo": imo, "name": name, **h,
            "listed": {"risk": sorted(e["risk"]), "datasets": sorted(e["datasets"])} if e else None}


def build(area, start, end):
    """Draught history from Danish AIS of every ship of the area from start to end: the radar candidates Danish AIS
    identified (at the image time) and the named vessels of the area (at the end of the period). A ship that was
    never in Danish waters in the window has no entry."""
    matches = dm.load(area) or {}
    seen = [(stamp, p["t"], x["ship"]) for stamp, p in (matches.get("passes") or {}).items() if start <= stamp[:10] <= end
            for x in p["radar"] if x.get("state") == "supported" and x.get("ship")]
    named = []
    for v in (gv.load(area, start, end) or {}).get("vessels", []):
        mmsis = sorted({c["mmsi"] for c in v.get("claims") or [] if c.get("mmsi")} | ({v["mmsi"]} if v.get("mmsi") else set()))
        named += [(v["id"], m, v.get("imo"), v.get("name")) for m in mmsis if str(m).isdigit()]
    first = (datetime.fromisoformat(end) - timedelta(days=HISTORY_DAYS)).date().isoformat()
    reports = _reports({int(s["mmsi"]) for _, _, s in seen} | {int(m) for _, m, _, _ in named}, first, end)
    by_ship = dict(tuple(reports.groupby("mmsi")))
    listed = sanctions()
    ships, vessels = {}, {}
    for stamp, t, ship in seen:
        e = _entry(by_ship.get(int(ship["mmsi"])), datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp(),
                   ship["mmsi"], ship.get("imo"), ship.get("name"), listed)
        if e:
            ships[f"{stamp}:{ship['mmsi']}"] = e
    period_end = (datetime.fromisoformat(end) + timedelta(days=1)).replace(tzinfo=timezone.utc).timestamp()
    for vid, m, imo, name in named:
        e = _entry(by_ship.get(int(m)), period_end, m, imo, name, listed)
        if e and (vid not in vessels or e["now"]["t"] > vessels[vid]["now"]["t"]):
            vessels[vid] = e
    imos = {str(s["imo"]) for _, _, s in seen if s.get("imo")} | {str(imo) for _, _, imo, _ in named if imo}
    imos |= {v["imo"] for v in list(ships.values()) + list(vessels.values()) if v["imo"]}
    lists = {i: {"risk": sorted(listed[i]["risk"]), "datasets": sorted(listed[i]["datasets"])} for i in sorted(imos) if i in listed}
    gaps = [v for v in list(ships.values()) + list(vessels.values()) if v["gap"] and v["imo"]]
    with ThreadPoolExecutor(6) as ex:
        res = ex.map(lambda v: _ports(v["imo"], v["gap"]["last_seen"]["t"], v["gap"]["back"]["t"]), gaps)
        for v, (visits, state) in zip(gaps, res):
            v["gap"]["port_visits"], v["gap"]["port_state"] = visits, state
    data = {"source": "Danish Maritime Authority historical AIS; port visits: Global Fishing Watch API v3; lists: OpenSanctions maritime",
            "sanctions_file": SANCTIONS_URL, "period": [start, end], "history_from": first,
            "rules": {"min_gap_h": MIN_GAP_H, "loaded_rise_m": LOADED_RISE_M, "history_days": HISTORY_DAYS},
            "generated": datetime.now(timezone.utc).isoformat(timespec="minutes"), "ships": ships, "vessels": vessels, "lists": lists}
    json.dump(data, open(area.path("history.json"), "w"), indent=1, ensure_ascii=False)
    loaded = sorted({v["name"] or v["mmsi"] for v in list(ships.values()) + list(vessels.values()) if v.get("loaded_unseen")})
    print(f"draught history: {len(ships)} identified sightings, {len(vessels)} of {len({x[0] for x in named})} named vessels "
          f"seen in Danish AIS; {len(lists)} on OpenSanctions maritime; loaded while unseen: {', '.join(loaded) or 'none'}")
    return data


def load(area):
    path = os.path.join(area.out, "history.json")
    return json.load(open(path)) if os.path.exists(path) else None
