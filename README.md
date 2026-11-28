# Spotlight

Finds ships that are at sea but not on AIS ("dark" ships, such as shadow-fleet tankers) by
comparing Copernicus Sentinel-1 radar with historical AIS. Radar sees ships through cloud and
at night; a ship the radar sees where no AIS ship could have been is a lead worth checking.

Built at the CASSINI Hackathon, Dublin, November 2026.

## How it works

The user picks a sea area and a period. Every step takes them as parameters
(`area.py`: key, name, bounding box, exclusive economic zones). For each Sentinel-1 pass:

1. **Known objects first.** Lighthouses, buoys and platforms come from OpenStreetMap seamarks,
   small islands from ESA WorldCover. A bright radar spot on one of them is that object, not a ship
   (`known_objects.py`).
2. **Ship detection.** Bright pixels against the local sea background on Sentinel-1 RTC
   (Microsoft Planetary Computer), with a land and coast mask, ship length from the bright core,
   and rejection of objects that sit at the same place on other passes (`ship_detect.py`,
   `run_series.py`).
3. **AIS.** Global Fishing Watch hourly AIS positions with flag and speed for the hour of the image
   and the hours around it (`gfw_presence.py`, `gfw_api.py`).
4. **Matching, AIS first.** Each AIS ship can only reach a radar ship as far as its speed allows in
   the time between its hourly position and the image; fast ships must also lie on their track.
   Pairs are one to one (`match_pass.py`). The same rules applied to radar ships moved to random
   spots show how often a match happens by chance (`run(..., chance=True)`).
5. **Map.** A Leaflet page with the radar picture, ships ringed by AIS confidence, AIS ships the
   radar did not see, known objects and a timeline of passes (`build_site.py`, `site/`).

On the map: solid green ring = radar ship with AIS, sure; dashed green = possible; dashed red =
no AIS ship could have been there; green dot = AIS ship with no radar ship.

## Results (November 2026)

| Area | Passes | Radar vessels | Sure AIS | Possible AIS | No AIS | No AIS at random spots |
|---|---|---|---|---|---|---|
| Dublin Bay | 12 | 52 | 42% | 58% | 0% | 31% |
| Gulf of Finland (Helsinki–Tallinn lane) | 11 | 87 | 0% | 94% | 6% (5 ships) | 45% |

The five Gulf of Finland leads are 130–250 m long. Radar alone cannot tell a tanker from other
large ships, and ships without AIS have no flag or name, so these are leads, not proof.

## Setup

Python 3.12.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # then put your Global Fishing Watch token in GFW_TOKEN
```

A free Global Fishing Watch API token: https://globalfishingwatch.org/our-apis/tokens

## Run

The pipeline is a set of functions that take an `Area` and a period (`start`, `end`). The two
areas we tested, Dublin Bay and the Gulf of Finland, are defined in `case_studies/`
together with a runner:

```bash
.venv/bin/python -m case_studies gof                      # all steps, default period
.venv/bin/python -m case_studies gof --steps ais,map      # only some steps
.venv/bin/python -m case_studies dublin --start 2026-11-05 --end 2026-11-12
.venv/bin/python -m http.server 8766 --directory site                 # open http://localhost:8766/#gof
```

Steps: `known` (lighthouses, buoys, islands), `detect` (ships on every pass), `ais` (matching),
`chance` (matching on random spots), `map` (map data and page).

Downloaded data and intermediate results go to `output/<key>/` (not in git); map data and radar
previews to `site/areas/<key>/`, listed in `site/areas/index.json` for the area switcher.

## Web service

Users draw an area on the map, pick dates and start a search. The page asks the API for progress
every few seconds and shows the result when it is ready.

| Service | What it does |
|---|---|
| `caddy` | HTTPS, serves the map (`site/`) and search results, passes `/api/` to the API |
| `api` | FastAPI (`server/api.py`): start a search, its status and its map data |
| `worker` | RQ worker (`server/jobs.py`): runs the pipeline for one search |
| `redis` | Queue between the API and the worker |
| `db` | PostgreSQL + PostGIS (`server/schema.sql`): searches, map data, detections |

Limits: each side of the area 2-60 km, up to 14 days, from 2017 to 4 days ago (AIS delay).

The worker processes the area widened by 5 km on every side and the map shows only the drawn
area, so a ship just outside the edge still takes part in the AIS pairing.

```bash
cp .env.example .env        # set GFW_TOKEN and DB_PASSWORD; SITE_ADDRESS is your domain or :80
docker compose up -d --build
```

The API is at `/api/health`, `/api/searches`, `/api/searches/<id>` and `/api/reviews`.

## Named vessels and analyst decisions

`gfw_vessels.py` builds a sourced cohort for an area and period: every page of Global Fishing Watch
port-visit, loitering, gap and encounter events, the identity record of each participant (dated
self-reported and registry claims, GFW classifier type and length) and each participant's events
30 days either side, anywhere. Profiles show the last sourced port before and the next after the
period, distinct episodes and the next evidence question. The denominator is "event-associated
vessels returned by this query"; none of them is linked to a radar candidate, and GFW classifier
types can be wrong.

Radar candidates keep no AIS identity: aggregated AIS cells give context ("close", "possible",
"unassociated"), never a name, flag or type. Sentinel-2 crops are labelled context only or
temporally unusable.

Analysts record "closed as explained", "further evidence requested" or "referred for authorised
review" with a note; decisions are appended in Postgres (`review_actions`) and nothing is sent
anywhere.

## Published site (Vercel)

```bash
.venv/bin/python export_site.py     # writes and validates public/
```

`public/` holds the page and the precomputed areas in read-only published mode (`runtime.json`,
no API address): drawing new areas and recording decisions need the local service. The export is
refused when a referenced file is missing or a secret or local path would ship. `vercel.json`
serves `public/` as static files with no build step.

## Data sources

- Copernicus Sentinel-1 RTC via Microsoft Planetary Computer
- ESA WorldCover 2021 (land mask and islands)
- OpenStreetMap seamarks via the Overpass API
- Global Fishing Watch API v3 (AIS presence by hour, flag and speed; about 4 days behind real time)
- Global Fishing Watch events (port visits, loitering, gaps, encounters) and vessel identities:
  the named vessel cohort (`gfw_vessels.py`)
- Copernicus Sentinel-2 L2A via Microsoft Planetary Computer: a cloud-free optical close-up of ships
  without AIS and of large ships, from within 36 hours of the radar image (`sentinel2.py`)

## Validation and case studies

- `validation/`: our detector compared with ESA APEx ship detection, and a close-up review of radar
  targets. Extra packages: `validation/requirements.txt`.
- `case_studies/`: the two test areas, Dublin Bay and the Gulf of Finland, with a fixed period so
  the results above can be reproduced.

## Limitations

- Sentinel-1 at about 20 m resolution gives size and brightness, not ship type; two ships side by
  side can merge into one spot.
- Global Fishing Watch keeps one position per ship per hour and no ship names in this API, so a
  match is "an AIS ship could have been here", not a confirmed identity.
- Passes come every few days, not continuously.
