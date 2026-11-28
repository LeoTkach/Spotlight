# Ghost Fleet Hunter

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

## Data sources

- Copernicus Sentinel-1 RTC via Microsoft Planetary Computer
- ESA WorldCover 2021 (land mask and islands)
- OpenStreetMap seamarks via the Overpass API
- Global Fishing Watch API v3 (AIS presence by hour, flag and speed; about 4 days behind real time)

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
