"""
Named vessels around an area: a sourced cohort from Global Fishing Watch events and identities.

1. Discover: every page of port-visit, loitering, gap and encounter events in the area and period.
2. Identify: the GFW vessel identity records of every participant (self-reported AIS identity,
   registry where present, and GFW's classifier type and length).
3. History: each participant's events from HISTORY_DAYS before to after the period, anywhere,
   so earlier and later ports outside the area appear.
4. Profile: dated claims, sourced type, last port before and next port after the period, episodes
   and the next evidence question.

These are event-associated vessels returned by this query, not every ship that passed, and
nothing here links a vessel to a radar candidate: event and anchorage positions are not vessel
positions at the image time.
"""

import json
import os
from datetime import datetime, timedelta

import requests

from spotlight.adapters.gfw import client as gfw
from spotlight.pipeline import detect as sd

DATASETS = {
    "port_visit": "public-global-port-visits-events:latest",
    "loitering": "public-global-loitering-events:latest",
    "gap": "public-global-gaps-events:latest",
    "encounter": "public-global-encounters-events:latest",
}
IDENTITY = "public-global-vessel-identity:latest"
PAGE = 200
MAX_PAGES = 25
HISTORY_DAYS = 30
MAX_VESSELS = 80
TYPE_PRIORITY = ("tanker", "cargo", "carrier", "other", "non_fishing", "passenger")
BATCH = 20
TANKER_WORDS = ("tanker",)


def _box(bbox):
    w, s, e, n = bbox
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def _day_after(day):
    return (datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat()


def _events(body):
    """All pages of one events query: (entries, dataset versions, complete)."""
    out, versions, offset = [], set(), 0
    for _ in range(MAX_PAGES):
        r = sd.retry(requests.post, f"{gfw.API}/events", headers=gfw.headers(), timeout=120,
                     params={"limit": PAGE, "offset": offset}, json=body)
        if r.status_code not in (200, 201):
            return out, sorted(versions), f"HTTP {r.status_code}"
        j = r.json()
        versions.update((j.get("metadata") or {}).get("datasets") or [])
        out += j.get("entries", [])
        offset = j.get("nextOffset")
        if not offset or len(out) >= j.get("total", 0):
            return out, sorted(versions), "complete"
    return out, sorted(versions), "partial: page limit"


def _event(ev, kind):
    v = ev.get("vessel") or {}
    pv = ev.get("port_visit") or {}
    places = [pv.get(k) or {} for k in ("intermediateAnchorage", "startAnchorage", "endAnchorage")]
    anchorage = next((a for a in places if a.get("name")), places[0] if places else {})
    rec = {"id": ev.get("id"), "kind": kind, "start": ev.get("start"), "end": ev.get("end"),
           "position": ev.get("position"), "position_semantics": "representative event point, not a vessel position at a given time",
           "vessel_id": v.get("id")}
    if kind == "port_visit":
        label = anchorage.get("name") or (f"unnamed anchorage {anchorage.get('id')}" if anchorage.get("id") else None)
        rec.update({"port": label, "anchorage_id": anchorage.get("id"), "port_country": anchorage.get("flag"),
                    "at_dock": anchorage.get("atDock"), "confidence": pv.get("confidence"), "hours": pv.get("durationHrs")})
    elif kind == "gap":
        g = ev.get("gap") or {}
        rec.update({"hours": g.get("durationHours"), "intentional_disabling": g.get("intentionalDisabling"),
                    "distance_km": g.get("distanceKm")})
    elif kind == "loitering":
        lo = ev.get("loitering") or {}
        rec.update({"hours": lo.get("totalTimeHours"), "distance_km": lo.get("totalDistanceKm")})
    elif kind == "encounter":
        other = (ev.get("encounter") or {}).get("vessel") or {}
        rec.update({"other_vessel": {"id": other.get("id"), "name": other.get("name"), "mmsi": other.get("ssvid"),
                                     "flag": other.get("flag"), "type": other.get("type")},
                    "hours": (ev.get("encounter") or {}).get("duration")})
    return rec


def _identities(ids):
    out = {}
    for i in range(0, len(ids), BATCH):
        params = {"datasets[0]": IDENTITY}
        for k, v in enumerate(ids[i:i + BATCH]):
            params[f"ids[{k}]"] = v
        r = sd.retry(requests.get, f"{gfw.API}/vessels", headers=gfw.headers(), params=params, timeout=120)
        if r.status_code != 200:
            continue
        for ent in r.json().get("entries", []):
            for c in ent.get("combinedSourcesInfo") or []:
                out[c.get("vesselId")] = ent
    return out


def _latest(values):
    return max(values, key=lambda x: x.get("yearTo") or 0) if values else None


def _profile(vid, ident, events, start, end):
    selfrep = sorted((ident or {}).get("selfReportedInfo") or [], key=lambda x: x.get("transmissionDateTo") or "")
    registry = (ident or {}).get("registryInfo") or []
    combined = next((c for c in (ident or {}).get("combinedSourcesInfo") or [] if c.get("vesselId") == vid), {})
    claims = [{"name": s.get("shipname"), "mmsi": s.get("ssvid"), "imo": s.get("imo"), "flag": s.get("flag"),
               "callsign": s.get("callsign"), "from": s.get("transmissionDateFrom"), "to": s.get("transmissionDateTo"),
               "source": "AIS self-reported (GFW identity)"} for s in selfrep]
    claims += [{"name": r.get("shipname"), "imo": r.get("imo"), "flag": r.get("flag"), "mmsi": r.get("ssvid"),
                "from": r.get("transmissionDateFrom"), "to": r.get("transmissionDateTo"),
                "source": "registry (GFW identity)"} for r in registry]
    vclass = _latest(combined.get("vesselClassSc") or [])
    stype = _latest(combined.get("shiptypes") or [])
    length = _latest(combined.get("bestLengthM") or [])
    type_text = (vclass or {}).get("value") or ((stype or {}).get("name") or "").lower() or None
    current = claims[-1] if claims else {}
    ports = sorted((e for e in events if e["kind"] == "port_visit"), key=lambda e: e["start"] or "")
    before = [e for e in ports if (e["end"] or "") < start]
    after = [e for e in ports if (e["start"] or "") >= _day_after(end)]
    in_period = [e for e in events if (e["start"] or "") < _day_after(end) and (e["end"] or "9999") >= start]
    episodes = [e for e in in_period if e["kind"] in ("gap", "loitering", "encounter")]
    if not ident:
        disposition, question = "not_assessed", "Resolve the vessel identity: GFW returned no identity record for this provider ID."
    elif any(e["kind"] == "gap" and e.get("intentional_disabling") for e in episodes):
        disposition = "review"
        question = "GFW classifies an AIS gap in this period as likely intentional disabling: request terrestrial and satellite AIS and VTS records for the gap interval."
    elif episodes:
        disposition = "review"
        kinds = ", ".join(sorted({e["kind"] for e in episodes}))
        question = f"Explain the {kinds} event(s) in this period: request detailed AIS around their intervals and any port or pilot records."
    else:
        disposition = "no_lead_detected"
        question = "No gap, loitering or encounter event returned for this period; port visits only. This is not a clean record: detailed AIS and documents were not assessed."
    return {
        "id": vid,
        "name": current.get("name"), "imo": current.get("imo"), "mmsi": current.get("mmsi"),
        "flag": current.get("flag"), "callsign": current.get("callsign"),
        "type": type_text, "type_source": (vclass or stype or {}).get("source"),
        "is_tanker": bool(type_text and any(w in type_text.lower() for w in TANKER_WORDS)),
        "length_m": round(length["value"]) if length and length.get("value") else None,
        "length_source": (length or {}).get("source"),
        "claims": claims,
        "last_port_before": ({"port": before[-1]["port"], "country": before[-1].get("port_country"),
                              "start": before[-1]["start"], "end": before[-1]["end"]} if before else None),
        "next_port_after": ({"port": after[0]["port"], "country": after[0].get("port_country"),
                             "start": after[0]["start"], "end": after[0]["end"]} if after else None),
        "events": sorted(events, key=lambda e: e["start"] or ""),
        "episodes": [e["id"] for e in episodes],
        "disposition": disposition,
        "question": question,
    }


def cohort(area, start, end):
    """The sourced vessel cohort for the area's visible box and the period (YYYY-MM-DD, inclusive)."""
    path = area.path("gfw", f"vessels_{start}_{end}.json")
    if os.path.exists(path):
        return json.load(open(path))
    first, last = start, _day_after(end)
    discovery, by_vessel = {}, {}
    for kind, ds in DATASETS.items():
        entries, versions, state = _events({"datasets": [ds], "startDate": first, "endDate": last,
                                            "geometry": _box(area.bbox)})
        discovery[kind] = {"dataset": ds, "versions": versions, "returned": len(entries), "state": state}
        for ev in entries:
            rec = _event(ev, kind)
            if rec["vessel_id"]:
                by_vessel.setdefault(rec["vessel_id"], {})[rec["id"]] = rec
    all_ids = sorted(by_vessel)
    identities = _identities(all_ids)

    def rank(v):
        combined = next((c for c in (identities.get(v) or {}).get("combinedSourcesInfo") or [] if c.get("vesselId") == v), {})
        t = ((_latest(combined.get("vesselClassSc") or []) or {}).get("value") or "").lower()
        return next((i for i, w in enumerate(TYPE_PRIORITY) if w in t), len(TYPE_PRIORITY)), v
    ids = sorted(all_ids, key=rank)
    truncated = len(ids) > MAX_VESSELS
    ids = ids[:MAX_VESSELS]
    h_first = (datetime.fromisoformat(start) - timedelta(days=HISTORY_DAYS)).date().isoformat()
    h_last = (datetime.fromisoformat(end) + timedelta(days=HISTORY_DAYS + 1)).date().isoformat()
    history = {}
    for kind, ds in DATASETS.items():
        for i in range(0, len(ids), BATCH):
            entries, versions, state = _events({"datasets": [ds], "startDate": h_first, "endDate": h_last,
                                                "vessels": ids[i:i + BATCH]})
            history.setdefault(kind, []).append(state)
            for ev in entries:
                rec = _event(ev, kind)
                if rec["vessel_id"] in by_vessel:
                    by_vessel[rec["vessel_id"]][rec["id"]] = rec
    profiles = [_profile(v, identities.get(v), list(by_vessel[v].values()), start, end) for v in ids]
    profiles.sort(key=lambda p: (not p["is_tanker"], p["disposition"] != "review", p["name"] or "~"))
    out = {
        "source": "Global Fishing Watch API v3: events and vessel identity",
        "retrieved": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "area_bbox": list(area.bbox), "period": [start, end],
        "history_window": [h_first, h_last],
        "discovery": discovery,
        "history_pages": {k: ("complete" if all(s == "complete" for s in v) else "partial") for k, v in history.items()},
        "vessels_returned": len(by_vessel), "vessels_profiled": len(ids), "truncated": truncated,
        "profile_order": "tankers first, then cargo and other large types, within the history budget",
        "identity_resolved": sum(1 for v in all_ids if v in identities),
        "denominator": "event-associated vessels returned by this query; not every ship that passed",
        "vessels": profiles,
    }
    json.dump(out, open(path, "w"))
    return out


def load(area, start, end):
    """The cohort built earlier for this area and period, or None."""
    path = os.path.join(area.out, "gfw", f"vessels_{start}_{end}.json")
    return json.load(open(path)) if os.path.exists(path) else None
