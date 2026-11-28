FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    GDAL_HTTP_TIMEOUT=60 \
    GDAL_HTTP_MAX_RETRY=4

RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
COPY server/requirements.txt server/
RUN pip install -r server/requirements.txt

COPY *.py ./
COPY server/ server/
COPY data/ data/

RUN useradd --create-home spotlight && mkdir -p output searches && chown spotlight output searches
USER spotlight
