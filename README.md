# Spotlight

**Satellite radar meets AIS: a maritime investigation tool that finds ships the radar sees but AIS
can't explain, and builds the evidence an analyst needs to follow them up.**

Spotlight compares Copernicus Sentinel-1 radar with historical AIS for any sea area and period. Radar
sees ships through cloud and at night; a ship the radar sees where no AIS ship could have been, or a
named tanker that disappears from AIS and comes back loaded, is a lead worth checking for customs
and sanctions avoidance. Every lead is
shown with its evidence, its uncertainty and a place to record the analyst's decision.

Built in a team of two at the **CASSINI Hackathon, Dublin, November 2026** (EU Space Programme:
Copernicus data for maritime security).

**Live demo:** https://spotlight-gamma-two.vercel.app (read-only published mode, six precomputed areas)

![Statistics view of the Skagen anchorage search: 20 radar candidates, 14 identified by Danish AIS, 4 ambiguous, 2 with no AIS in reach](docs/img/skagen-statistics.png)

<sub>Statistics view of the Skagen anchorage search, 24 November 2026: radar candidates per pass by AIS
result, named vessels seen on both passes and the observations still open for review.</sub>

---

## Why

Customs and sanctions avoidance at sea rarely shows up in a declaration. A ship passing through
lawfully owes nothing, so a transit on its own is not a lead. The cases worth an analyst's time are
narrower: a listed vessel apparently entering a covered port or anchorage, receiving a restricted
service such as bunkering or a ship-to-ship transfer, or moving in a way that doesn't fit an import
declaration (a tanker that leaves AIS coverage light and comes back loaded, with no port call on
record). When a real import is involved, the stakes are high: European prosecutors estimated over
€60 million in EU budget damage from a single alleged origin-fraud scheme.

The evidence for those questions is hard to get. AIS is self-reported, so a ship can switch it off
or broadcast false details. Synthetic aperture radar can't be switched off: Sentinel-1 images
Europe's seas every few days, day and night, through cloud. Spotlight puts radar, AIS, port visits,
draught changes and sanctions lists side by side and turns the mismatches into specific questions
for a customs or maritime analyst. It never claims a violation: "possible", "ambiguous" and
"unresolved" are normal answers, and the analyst decides what to follow up.

## Key features

- **Ship detection on Sentinel-1 radar** with land and coast masking, length estimation and removal
  of fixed objects (lighthouses, buoys, platforms, islets) that appear at the same spot on every pass.
- **Physics-aware AIS matching.** Each AIS ship can only reach a radar return as far as its speed
  allows between its last position and the image; pairs are one to one, and a chance baseline
  (the same rules on random spots) shows how often a match happens by accident.
- **Named identities in Danish waters.** With the Danish Maritime Authority archive, positions are
  interpolated to the second of the image, so radar returns get a name, IMO and type, or are flagged
  as ambiguous when two ships are nearly as close.
- **Draught history and sanctions lists.** "Investigate" shows when a ship left AIS coverage, how much
  deeper it sat when it came back (cargo loaded somewhere unseen) and whether it is on a sanctions list.
- **Vessel cohorts from Global Fishing Watch.** Port visits, loitering, AIS gaps and encounters for
  every vessel that visited a port of the area, with dated identity claims and events plotted on the map.
- **Analyst workflow.** Case windows with the evidence, filters, follow-up searches around an
  observation, and decisions ("closed as explained", "further evidence requested", "referred for
  authorised review") stored in PostgreSQL or in the browser.
- **Statistics view** of the whole search: coverage, observations per pass by AIS result, vessels
  seen more than once, open observations by reason and recorded decisions.
- **Draw any area.** "Capture area" starts a new search on a self-hosted service (FastAPI, RQ worker,
  PostGIS), and a validated static export publishes the results to Vercel.

## How it works

The user picks a sea area and a period; every step takes them as parameters (`spotlight/area.py`).
For each Sentinel-1 pass:

```
 OpenStreetMap seamarks ─┐
 ESA WorldCover islands ─┴─► 1. Known objects ─┐
                                               ▼
 Sentinel-1 RTC (Planetary Computer) ──► 2. Ship detection ──► radar candidates
                                                                     │
 Global Fishing Watch hourly AIS ──────► 3–4. AIS matching ◄─────────┤
 Danish Maritime Authority AIS ────────► 6. Named identities ◄───────┘
                                                                     │
 GFW events · Sentinel-2 · draught ────► 5. Map, cases, statistics ◄─┘
```

1. **Known objects first.** Lighthouses, buoys and platforms come from OpenStreetMap seamarks,
   small islands from ESA WorldCover. A bright radar spot on one of them is that object, not a ship
   (`spotlight/adapters/known_objects.py`).
2. **Ship detection.** Bright pixels against the local sea background on Sentinel-1 RTC
   (Microsoft Planetary Computer), with a land and coast mask, ship length from the bright core,
   and rejection of objects that sit at the same place on other passes
   (`spotlight/pipeline/detect.py`, `spotlight/pipeline/series.py`).
3. **AIS.** Global Fishing Watch hourly AIS positions with flag and speed for the hour of the image
   and the hours around it (`spotlight/adapters/gfw/`). In Danish waters, the Danish Maritime
   Authority archive adds every received AIS message with the ship's name, IMO and type
   (`spotlight/adapters/dma.py`).
4. **Matching, AIS first.** Each AIS ship can only reach a radar ship as far as its speed allows in
   the time between its hourly position and the image; fast ships must also lie on their track.
   Pairs are one to one (`spotlight/pipeline/match_gfw.py`). The same rules applied to radar ships
   moved to random spots show how often a match happens by chance.
5. **Map.** A Leaflet page with the radar picture, ships ringed by AIS confidence, AIS ships the
   radar did not see, known objects and a timeline of passes (`spotlight/pipeline/map_data.py`, `site/`).
6. **Identities in Danish waters.** Each AIS ship's position is interpolated to the second of the
   image and paired one to one with radar candidates, vessel-size candidates first, within 300 m
   plus the shift a moving ship shows on radar (120 s of its speed). A second ship nearly as close
   makes the pair ambiguous (`spotlight/pipeline/match_dma.py`).

On the map: solid blue ring = radar ship with AIS, sure; dashed blue = possible; dashed red = no AIS
ship could have been there; dotted grey = likely ghost or weak return; blue dot = AIS ship with no
radar ship; black square, diamond and ring = known lighthouse, buoy and the radar return of a known
object. The legend switches each of these on its own. Design rules for the page are in
[DESIGN.md](DESIGN.md).

## Results (November 2026)

Six areas were processed end to end and are published on the demo site.

| Area | Passes | Radar vessels | Sure AIS | Possible AIS | No AIS | No AIS at random spots |
|---|---|---|---|---|---|---|
| Dublin Bay | 12 | 52 | 42% | 58% | 0% | 31% |
| Gulf of Finland (Helsinki–Tallinn lane) | 11 | 87 | 0% | 94% | 6% (5 ships) | 45% |

The five Gulf of Finland leads are 130–250 m long. Radar alone cannot tell a tanker from other
large ships, and ships without AIS have no flag or name, so these are leads, not proof.

**Skagen anchorage, 24 November 2026: named radar candidates**, against the Danish AIS archive:

| Pass (UTC) | AIS ships at the image second | Vessel-size radar candidates | Identified | Ambiguous | No AIS ship in reach |
|---|---|---|---|---|---|
| 05:40:05 | 103 | 21 | 19 | 2 | 0 |
| 16:53:10 (94% of the area) | 100 | 20 | 15 | 4 | 1 (+2.5 dB, weak) |

Anchored ships pair within 5–130 m; moving ships 200–490 m along the satellite track, the known
radar shift of moving targets. Ambiguous pairs are ships alongside each other, such as a bunker
tanker beside a product tanker.

### Case studies

- **Great Belt north, 12–23 November: loaded while out of sight.** The radar sees a 274 m tanker that
  Danish AIS identifies as HALA LIGHT. Its draught history shows it left Danish AIS east of Bornholm
  at 7.3 m ("Tallinn for orders") and came back 9.3 days later at 15.0 m, with no port visit known to
  Global Fishing Watch in between: it loaded somewhere unseen. In this area 13 ships came back 3 m or
  more deeper.
- **Langeland south, 6–9 November: a sanctioned convoy.** Danish AIS identifies three Russian cargo
  ships sailing together, all on US, EU and UK sanctions lists (OpenSanctions maritime), with a Danish
  patrol ship behind them. Beside the convoy the radar has a 92 m candidate with no AIS ship in reach
  that is gone by the next pass.
- **Kronstadt outer roads, 13–17 November: two hulls side by side.** Outside Danish waters, so nothing
  is named. Both passes on 14 November show a 228–256 m return only 2.3–3.0 times as long as it is
  wide (others: about 4), consistent with two hulls alongside, such as a ship-to-ship transfer;
  the next day a single hull of normal shape lies there.

These areas, with fixed periods so the results can be reproduced, are in `spotlight/case_studies.py`.

## Validation

- **ESA APEx comparison** (`validation/compare_apex.py`, `run_apex.py`, `compare_real_apex.py`): our
  detector against the ESA APEx "Ship Detection (S1/S2 Fusion)" openEO service, both as a re-creation
  of its rules on the same images and against its real GeoTIFF output.
- **Target review** (`validation/target_review.py`): a contact sheet of every radar target with its
  length, VV/VH brightness and size, grouped by AIS outcome.
- **Chance baseline:** every area reports the share of random sea spots with no AIS in reach, so a
  "no AIS" rate can be read against what chance alone would give.
- **FlyPix AI cross-check** (`prepare_flypix.py`, `compare_flypix.py`, `flypix/`): our detections on a
  Dublin Bay pass exported for comparison with a commercial AI detector.

## Tech stack

| Layer | Technologies |
|---|---|
| Earth observation | Sentinel-1 RTC and Sentinel-2 L2A (Microsoft Planetary Computer, STAC), ESA WorldCover, ESA APEx / openEO |
| Processing | Python 3.12, NumPy, SciPy, rasterio, Shapely, pystac-client |
| AIS and vessel data | Global Fishing Watch API v3, Danish Maritime Authority AIS archive, OpenSanctions, OpenStreetMap Overpass |
| Backend | FastAPI, Redis + RQ, PostgreSQL + PostGIS, Alembic |
| Frontend | Leaflet, vanilla HTML/CSS/JS (single template, no build step) |
| Deployment | Docker Compose, Caddy (HTTPS), Vercel (static export), optional ngrok tunnel |

## Quickstart

Python 3.12 and a free [Global Fishing Watch API token](https://globalfishingwatch.org/our-apis/tokens).

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env                                   # put your token in GFW_TOKEN

.venv/bin/python -m spotlight.cli doctor               # what works here, no secrets printed
.venv/bin/python -m spotlight.cli run gof              # all steps for the Gulf of Finland
.venv/bin/python -m spotlight.cli run dublin --start 2026-11-05 --end 2026-11-12
.venv/bin/python -m http.server 8766 --directory site  # open http://localhost:8766/#gof
```

Other areas: `skagen`, `belt`, `langeland`, `kronstadt`. Steps can be chosen with `--steps`:
`known` (lighthouses, buoys, islands), `detect` (ships on every pass), `ais` (matching), `chance`
(matching on random spots), `dma` (Danish AIS identities, about 0.6 GB of AIS per day), `vessels`
(named vessel cohort), `history` (draught history), `map` (map data and page). Downloads and
intermediate results go to `output/<key>/`; map data to `site/areas/<key>/`.

### Web service

```bash
cp .env.example .env        # set GFW_TOKEN and DB_PASSWORD; SITE_ADDRESS is your domain or :80
docker compose up -d --build
docker compose exec api python -m spotlight.cli doctor   # database and queue checks too
```

| Service | What it does |
|---|---|
| `caddy` | HTTPS, serves the map and search results; load balancer for `/api/` that skips a failing API copy |
| `migrate` | Applies database migrations once, before the API and workers start |
| `api` | FastAPI (`spotlight/api/app.py`), 3 copies of 2 processes: start a search, its status, map data, reviews |
| `worker` | RQ worker (`spotlight/worker/jobs.py`): runs the pipeline for one search, with Danish identities in Danish waters |
| `redis` | Queue between the API and the worker |
| `db` | PostgreSQL + PostGIS: searches, map data, detections, review actions (schema in `migrations/`) |

Searches are limited to 2–60 km per side, up to 14 days, from 2017 to 4 days ago (AIS delay). The
worker processes the area widened by 5 km on every side so ships just outside the edge still take
part in AIS pairing. Live searches are rate-limited: a new search is turned away while 6 are queued or
running and after 3 from one visitor in an hour (`SPOTLIGHT_MAX_QUEUE`, `SPOTLIGHT_SEARCHES_PER_IP`).
Measured locally, the API answered 3,000 requests at 150 concurrent, about 2,300 a second. Endpoints: `/api/health`, `/api/searches`, `/api/searches/<id>`, `/api/reviews`.

### Publishing

```bash
.venv/bin/python -m spotlight.cli export     # writes and validates public/
```

`public/` holds the page and precomputed areas in read-only mode; decisions are kept in the browser.
The export is refused if a referenced file is missing or a secret or local path would ship.
`vercel.json` serves `public/` as static files with no build step.

## Project structure

```
spotlight/
  adapters/          Global Fishing Watch (gfw/), Sentinel-2 (copernicus/), Danish AIS (dma.py), seamarks and land
  pipeline/          detector, passes, AIS association (GFW and Danish), draught history, map data
  api/ worker/ db/   the web service
  export/            validated static site for publishing
  case_studies.py    the six reproducible test areas
  cli.py, doctor.py  command line entry point and environment checks
validation/          comparison with ESA APEx and radar target review
migrations/          Alembic revisions of the database schema
site/                map page (template.html is the source) and precomputed areas
public/              published copy served by Vercel
```

## Data sources

- Copernicus Sentinel-1 RTC and Sentinel-2 L2A via Microsoft Planetary Computer
- ESA WorldCover 2021 (land mask and islands)
- OpenStreetMap seamarks via the Overpass API
- Global Fishing Watch API v3: hourly AIS presence, events and vessel identities (about 4 days behind real time)
- Danish Maritime Authority historical AIS (http://aisdata.ais.dk), published about 3 days later
- OpenSanctions maritime lists

Contains modified Copernicus Sentinel data (2026).

## Limitations

- Sentinel-1 at about 20 m resolution gives size and brightness, not ship type; two ships side by
  side can merge into one return.
- Global Fishing Watch keeps one position per ship per hour and no names in this API, so outside
  Danish waters a match means "an AIS ship could have been here", not a confirmed identity.
- AIS names, types, destinations and draughts are what each ship broadcasts; they can be false.
- Passes come every few days, not continuously. Results are leads for an analyst, not findings.

## Roadmap

- Detailed, named AIS beyond Danish waters (Finnish, Norwegian or commercial feeds) so identities
  and draught histories work in the Baltic and the North Sea.
- Ship-type cues from radar (length-to-width, VV/VH signature) and automatic Sentinel-2 confirmation.
- More frequent revisits by adding commercial SAR as a further data adapter.
- A secured live bridge from the published site to the processing service, and an automated test suite.

## Team

Built by [Leonid Tkach](https://github.com/LeoTkach) and [Anton Zahrai](https://github.com/widemus)
at the CASSINI Hackathon 2026.

## License

[MIT](LICENSE)
