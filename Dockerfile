FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    GDAL_HTTP_TIMEOUT=60 \
    GDAL_HTTP_MAX_RETRY=4

RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt requirements-service.txt ./
RUN pip install -r requirements-service.txt

COPY alembic.ini ./
COPY migrations/ migrations/
COPY spotlight/ spotlight/
COPY data/ data/

RUN useradd --create-home spotlight && mkdir -p output searches && chown spotlight output searches
USER spotlight
