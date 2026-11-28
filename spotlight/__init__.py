"""
Spotlight: ships on Sentinel-1 radar compared with AIS, to find vessels that are not transmitting.

    area.py          the sea area every step takes
    adapters/        outside data: Global Fishing Watch (gfw/), Sentinel-2 (copernicus/), Danish
                     AIS archive (dma.py), OpenStreetMap seamarks and land (known_objects.py)
    pipeline/        detection (detect.py), passes (series.py), AIS association (match_gfw.py,
                     match_dma.py) and map data (map_data.py)
    export/          the validated static site for publishing (publish.py)
    api/, worker/,   the web service: FastAPI, the RQ job and PostgreSQL/PostGIS access;
    db/              schema changes are Alembic revisions in migrations/
    case_studies.py  the test areas and periods
    cli.py           python -m spotlight.cli doctor | run | detect | map | export
"""
