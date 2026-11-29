# Spotlight

Finds ships that are at sea but not on AIS ("dark" ships, such as shadow-fleet tankers) by
comparing Copernicus Sentinel-1 radar with historical AIS. Radar sees ships through cloud and
at night; a ship the radar sees where no AIS ship could have been is a lead worth checking.

Built at the CASSINI Hackathon, Dublin, November 2026.

## How it works

The user picks a sea area and a period. Every step takes them as parameters
(`spotlight/area.py`: key, name, bounding box, exclusive economic zones). For each Sentinel-1 pass:

1. **Known objects first.** Lighthouses, buoys and platforms come from OpenStreetMap seamarks,
   small islands from ESA WorldCover. A bright radar spot on one of them is that object, not a ship
   (`spotlight/adapters/known_objects.py`).
2. **Ship detection.** Bright pixels against the local sea background on Sentinel-1 RTC
   (Microsoft Planetary Computer), with a land and coast mask, ship length from the bright core,
   and rejection of objects that sit at the same place on other passes (`spotlight/pipeline/detect.py`,
   `spotlight/pipeline/series.py`).
3. **AIS.** Global Fishing Watch hourly AIS positions with flag and speed for the hour of the image
   and the hours around it (`spotlight/adapters/gfw/`).
   In Danish waters, the Danish Maritime Authority archive adds every received AIS message with the
   ship's name, IMO and type (`spotlight/adapters/dma.py`).
4. **Matching, AIS first.** Each AIS ship can only reach a radar ship as far as its speed allows in
   the time between its hourly position and the image; fast ships must also lie on their track.
   Pairs are one to one (`spotlight/pipeline/match_gfw.py`). The same rules applied to radar ships moved to random
   spots show how often a match happens by chance (`run(..., chance=True)`).
5. **Map.** A Leaflet page with the radar picture, ships ringed by AIS confidence, AIS ships the
   radar did not see, known objects and a timeline of passes (`spotlight/pipeline/map_data.py`, `site/`).
6. **Identities in Danish waters.** Each AIS ship's position is interpolated to the second of the
   image and paired one to one with radar candidates, vessel-size candidates first, within 300 m
   plus the shift a moving ship shows on radar (120 s of its speed). A second ship nearly as close
   makes the pair ambiguous (`spotlight/pipeline/match_dma.py`).

On the map: solid blue ring = radar ship with AIS, sure; dashed blue = possible; dashed red = no AIS
ship could have been there; dotted grey = likely ghost or weak return; blue dot = AIS ship with no
radar ship; black square, diamond and ring = known lighthouse, buoy and the radar return of a known
object. The legend on the right of the map switches every one of these on its own and is the only
control of what the map shows.

The map opens empty. "Test cases" opens one of the precomputed areas, "Close case" empties the map
again. The design rules for the page are in [DESIGN.md](DESIGN.md). Hovering a ring shows its key figures, a left click opens its case window with the evidence,
"Investigate" and the analyst decision. The candidates and AIS ships without radar of the pass are
listed under the map; a click on a row opens its case.

Named vessels are shown only as the visitors of a port: when at least one has a port visit inside the
open area and period, "Port detected" appears at the top right of the map and opens the list "Vessels
that visited this port". Without such a visit neither is shown. A vessel known here only from a gap,
loitering or encounter event is not listed.

"Statistics", the last tab under the map, sums up every pass of the open search: coverage, observations per
pass by AIS result, identified vessels seen more than once, observations still open and recorded decisions.
Choosing a pass column opens that pass on the map.

## Results (November 2026)

| Area | Passes | Radar vessels | Sure AIS | Possible AIS | No AIS | No AIS at random spots |
|---|---|---|---|---|---|---|
| Dublin Bay | 12 | 52 | 42% | 58% | 0% | 31% |
| Gulf of Finland (Helsinki–Tallinn lane) | 11 | 87 | 0% | 94% | 6% (5 ships) | 45% |

The five Gulf of Finland leads are 130–250 m long. Radar alone cannot tell a tanker from other
large ships, and ships without AIS have no flag or name, so these are leads, not proof.

### Skagen, 24 November 2026: named radar candidates

Skagen anchorage, where tankers wait and bunker off the tip of Denmark, against the Danish Maritime
Authority archive (every received AIS message, a report every few seconds for a moving ship):

| Pass (UTC) | AIS ships at the image second | Vessel-size radar candidates | Identified | Ambiguous | No AIS ship in reach |
|---|---|---|---|---|---|
| 05:40:05 | 103 | 21 | 19 | 2 | 0 |
| 16:53:10 (94% of the area) | 100 | 20 | 15 | 4 | 1 (+2.5 dB, weak) |

Anchored ships pair within 5–130 m; moving ships 200–490 m along the satellite track, the known
radar shift of moving targets. Among the identified: HILDA KNUTSEN and EAGLE BERGEN (276 m tankers),
HALA LIGHT (274 m tanker, 15 m draught, bound for India). Ambiguous pairs are ships alongside each
other, such as a bunker tanker beside a product tanker. A few large anchored tankers have no radar
candidate of their own (HAFNIA AMETHYST, STI HAMMERSMITH); where a neighbour lies within a few
hundred metres, their returns probably merged.

### Great Belt north, 12–23 November 2026: loaded while out of sight

Eight Sentinel-1 passes over the northern exit of the Great Belt, against the Danish Maritime Authority
archive. On 23 November at 17:00:52 UTC the radar sees a 274 m tanker that Danish AIS identifies as
HALA LIGHT. "Investigate" on its case shows its draught history (`spotlight/pipeline/draught_history.py`):
it was last seen on 13 November east of Bornholm at a draught of 7.3 m, "Tallinn for orders", and came
back into Danish AIS on 22 November at 15.0 m, after 9.3 days out of sight. Global Fishing Watch knows
no port visit in between, and it is not in OpenSanctions maritime: it loaded somewhere unseen.

"Investigate" does this for every ship of every area, test case or captured area alike: radar candidates
identified by Danish AIS and the vessels that visited a port of the area, wherever the area is, as long as
the ship was in Danish waters in the 45 days before the end of the period. In this case 13 ships came back
with a draught 3 m or more deeper. Draught and destination are typed in by the crew, so each is a question
for the analyst. A pass on 16 November covered 27% of the area and only its edge; its returns were
swath-edge noise and it was left out.

### Langeland south, 6–9 November 2026: a sanctioned convoy under watch

Two Sentinel-1 passes south of Langeland. On 7 November at 05:32:41 UTC Danish AIS identifies three
Russian cargo ships sailing together, LADY R, MAIA-1 and LADY D, all on US, EU and UK sanctions lists
(OpenSanctions maritime), with the Danish patrol ship P524 3.6 km behind LADY D. Over the next hours LADY R and
MAIA-1 zig-zagged here at 3.5–5 kn for about 11 hours. "Investigate" on each ship shows its lists and its
draught history. Beside the convoy the radar also has a 92 m candidate with no AIS ship in reach (+5.5 dB,
strong in VH, no brighter source along the satellite track); it is not there on the next morning's pass
and no known object lies nearby. What it was is open.

### Kronstadt outer roads, 13–17 November 2026: two hulls side by side

Outside Danish waters, so only Global Fishing Watch AIS is available and nothing is named. On 14 November
both passes (04:33 and 15:47 UTC) show a 228–256 m return at 60.093°N 29.341°E that is only 2.3–3.0 times
as long as it is wide, the widest large return of either pass (the others: median 4.0–4.2). That is what two
hulls side by side look like at this resolution, for example during a ship-to-ship transfer; it can also be
one hull with a smeared return. On 15 November at 15:40 a single 239 m hull of normal shape lies there, and
on 16 November no large return. These are Russian waters: the case shows what the method can see, not
whether anything there was lawful. Here 62% of the radar ships and 69% of random spots have no AIS within
reach: AIS coverage in this corner of the Gulf of Finland is thin, so "no AIS" says little.

## Setup

Python 3.12.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # then put your Global Fishing Watch token in GFW_TOKEN
```

A free Global Fishing Watch API token: https://globalfishingwatch.org/our-apis/tokens

## Run

The code is the `spotlight` package; every command runs from the repository root through
`python -m spotlight.cli`. The pipeline is a set of functions that take an `Area` and a period
(`start`, `end`). The areas we tested, Dublin Bay, the Gulf of Finland, Skagen, the Great Belt, Langeland and Kronstadt, are defined in
`spotlight/case_studies.py`:

```bash
.venv/bin/python -m spotlight.cli doctor                         # what works here, no secrets printed
.venv/bin/python -m spotlight.cli run gof                        # all steps, default period
.venv/bin/python -m spotlight.cli run gof --steps ais,map        # only some steps
.venv/bin/python -m spotlight.cli run dublin --start 2026-11-05 --end 2026-11-12
.venv/bin/python -m spotlight.cli run skagen                     # Danish waters: named radar candidates
.venv/bin/python -m spotlight.cli run belt                       # Danish waters: draught history on Investigate
.venv/bin/python -m spotlight.cli run langeland                  # Danish waters: a sanctioned convoy
.venv/bin/python -m spotlight.cli run kronstadt                  # two hulls side by side on radar
.venv/bin/python -m http.server 8766 --directory site            # open http://localhost:8766/#gof
```

Steps: `known` (lighthouses, buoys, islands), `detect` (ships on every pass), `ais` (matching),
`chance` (matching on random spots), `dma` (Danish AIS identities, only in Danish waters, up to 7
days to download: about 0.6 GB of AIS per day), `vessels` (named vessel cohort), `history` (draught
history from Danish AIS of the area's identified and named ships; needs the 45 days before the end of
the period reduced with `dma.reduce(day)`, about 90 MB a day; up to 7 missing days are downloaded), `map` (map data and page).

| Package | What it holds |
|---|---|
| `spotlight/adapters/` | Global Fishing Watch (`gfw/`), Sentinel-2 (`copernicus/`), Danish AIS (`dma.py`), seamarks and land (`known_objects.py`) |
| `spotlight/pipeline/` | detector, passes, AIS association (GFW and Danish), map data |
| `spotlight/export/` | the validated static site for publishing |
| `spotlight/api/`, `worker/`, `db/` | the web service |
| `migrations/` | Alembic revisions of the database schema |

Downloaded data and intermediate results go to `output/<key>/` (not in git); map data and radar
previews to `site/areas/<key>/`, listed in `site/areas/index.json` for the "Test cases" menu.

## Web service

"Capture area" (bottom left of the map) lets users draw an area, pick dates at its top left corner and
start a search. The page asks the API for progress every few seconds and shows the result when it is
ready. Dragging the border of the area moves it, dragging a corner resizes it. Its
width and height in km can also be typed; the middle of the area stays in place.
A wrong area or date shows a temporary warning.

| Service | What it does |
|---|---|
| `caddy` | HTTPS, serves the map (`site/`) and search results; load balancer for `/api/`: sends each request to the least busy API copy and skips a failing one for 30 s |
| `migrate` | Applies database migrations once, before the API and workers start |
| `api` | FastAPI (`spotlight/api/app.py`), 3 copies of 2 processes: start a search, its status and its map data |
| `worker` | RQ worker (`spotlight/worker/jobs.py`): runs the pipeline for one search, with Danish AIS identities when the area is in Danish waters |
| `redis` | Queue between the API and the worker |
| `db` | PostgreSQL + PostGIS: searches, map data, detections, review actions; schema in `migrations/` (`spotlight/db/schema.sql` is the first revision) |

Limits: each side of the area 2-60 km, up to 14 days, from 2017 to 4 days ago (AIS delay).

Load: the published page and its test cases come from Vercel and never reach this service; only live
searches do. A new search is turned away with "busy" while 6 are waiting or running
(`SPOTLIGHT_MAX_QUEUE`) and after 3 new searches from one visitor in an hour (`SPOTLIGHT_SEARCHES_PER_IP`);
repeating an existing search is free. Every process keeps at most 8 database connections
(`SPOTLIGHT_DB_POOL`). Measured locally: 3,000 requests for the search list, 150 at a time, all answered,
about 2,300 a second, 49 database connections.

The worker processes the area widened by 5 km on every side and the map shows only the drawn
area, so a ship just outside the edge still takes part in the AIS pairing.

```bash
cp .env.example .env        # set GFW_TOKEN and DB_PASSWORD; SITE_ADDRESS is your domain or :80
docker compose up -d --build                                 # http://localhost:8080 with HTTP_PORT=8080
docker compose exec api python -m spotlight.cli doctor      # database and queue checks too
docker compose exec api alembic current                     # schema revision
```

A schema change is a new revision: `docker compose exec api alembic revision -m "what changes"`,
written by hand (there are no ORM models), then `alembic upgrade head` (the API runs it on start).

The API is at `/api/health`, `/api/searches`, `/api/searches/<id>` and `/api/reviews`.

## Named vessels and analyst decisions

`spotlight/adapters/gfw/vessels.py` builds a sourced cohort for an area and period: every page of Global Fishing Watch
port-visit, loitering, gap and encounter events, the identity record of each participant (dated
self-reported and registry claims, GFW classifier type and length) and each participant's events
30 days either side, anywhere. Profiles show the last sourced port before and the next after the
period, distinct episodes and the next evidence question. The denominator is "event-associated
vessels returned by this query"; none of them is linked to a radar candidate, and GFW classifier
types can be wrong.

Outside Danish waters radar candidates keep no AIS identity: aggregated AIS cells give context
("close", "possible", "unassociated"), never a name, flag or type. Inside them the name, IMO, type
and destination come from the ship's own AIS at the image second, labelled as its claims. Sentinel-2 crops are labelled context only or
temporally unusable.

Analysts record "closed as explained", "further evidence requested" or "referred for authorised
review" with a note; decisions are appended in Postgres (`review_actions`), or kept in the
browser when no service is connected, and nothing is sent
anywhere.

## Investigating a case

- **Filters.** The list of radar candidates on a pass can be filtered by AIS state (the figures above
  the list), by length (100 m or longer) and by the analyst's last decision. These filters change the
  list only, never the map. The vessels that visited the port can be searched by name, IMO or MMSI and
  filtered by sourced type, status and decision. Counts say how many of how many are listed.
- **Dated events on the map.** "Show dated events on the map" in a vessel's case window plots its
  Global Fishing Watch events as numbered points in time order (events in the searched period bright,
  earlier and later ones grey). Points are anchorages or representative event positions. No route is
  drawn between them, because movement between events is unknown.
- **Investigate.** A radar candidate or a single vessel event can prepare a follow-up search: a small area (default 20 km a side) and a few days around the observation, with an
  explicit question. The area and dates are drawn on the map for the analyst to adjust before
  pressing Search. Starting it records "further evidence requested" with the question and the new
  search number on the original case. A follow-up search shows what the radar saw there; it does not
  track the ship, and a candidate found later is not automatically the same object. Without
  the service the area, dates and question are prepared on the map and the search itself is refused.

## Published site (Vercel)

```bash
.venv/bin/python -m spotlight.cli export     # writes and validates public/
```

`public/` holds the page and the precomputed areas in read-only published mode (`runtime.json`,
no API address): searching a new area needs the service, and decisions are kept in the browser. The export is
refused when a referenced file is missing or a secret or local path would ship. `vercel.json`
serves `public/` as static files with no build step.

## Data sources

- Copernicus Sentinel-1 RTC via Microsoft Planetary Computer
- ESA WorldCover 2021 (land mask and islands)
- OpenStreetMap seamarks via the Overpass API
- Global Fishing Watch API v3 (AIS presence by hour, flag and speed; about 4 days behind real time)
- Global Fishing Watch events (port visits, loitering, gaps, encounters) and vessel identities:
  the named vessel cohort (`spotlight/adapters/gfw/vessels.py`)
- Danish Maritime Authority historical AIS (http://aisdata.ais.dk): every received AIS message in
  Danish waters with the ship's name, IMO and type, published about 3 days later
  (`spotlight/adapters/dma.py`)
- Copernicus Sentinel-2 L2A via Microsoft Planetary Computer: a cloud-free optical close-up of ships
  without AIS and of large ships, from within 36 hours of the radar image
  (`spotlight/adapters/copernicus/sentinel2.py`)

## Validation and case studies

- `validation/`: our detector compared with ESA APEx ship detection, and a close-up review of radar
  targets. Extra packages: `validation/requirements.txt`.
- `spotlight/case_studies.py`: the test areas, Dublin Bay, the Gulf of Finland, Skagen, the Great Belt, Langeland and Kronstadt, with a
  fixed period so the results above can be reproduced.

## Limitations

- Sentinel-1 at about 20 m resolution gives size and brightness, not ship type; two ships side by
  side can merge into one spot.
- Global Fishing Watch keeps one position per ship per hour and no ship names in this API, so a
  match is "an AIS ship could have been here", not a confirmed identity. Named identities need
  detailed AIS, which is public for Danish waters only.
- AIS names, types and destinations are what each ship broadcasts; they can be false.
- Passes come every few days, not continuously.
