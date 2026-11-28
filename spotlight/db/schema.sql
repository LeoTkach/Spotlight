CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS searches (
    id           serial PRIMARY KEY,
    name         text NOT NULL,
    area         geometry(Polygon, 4326) NOT NULL,
    start_date   date NOT NULL,
    end_date     date NOT NULL,
    status       text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    step         text,
    passes_done  int NOT NULL DEFAULT 0,
    passes_total int,
    error        text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS search_results (
    search_id int PRIMARY KEY REFERENCES searches (id) ON DELETE CASCADE,
    data      jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS detections (
    id         bigserial PRIMARY KEY,
    search_id  int NOT NULL REFERENCES searches (id) ON DELETE CASCADE,
    pass_time  timestamptz NOT NULL,
    geom       geometry(Point, 4326) NOT NULL,
    length_m   int,
    peak_db    real,
    status     text NOT NULL,
    ais        text,
    ais_flag   text
);

CREATE INDEX IF NOT EXISTS detections_geom ON detections USING gist (geom);
CREATE INDEX IF NOT EXISTS detections_search ON detections (search_id);

CREATE TABLE IF NOT EXISTS review_actions (
    id           bigserial PRIMARY KEY,
    scope        text NOT NULL,
    subject_kind text NOT NULL CHECK (subject_kind IN ('vessel', 'radar_candidate')),
    subject_id   text NOT NULL,
    decision     text NOT NULL CHECK (decision IN ('explained', 'needs_more_evidence', 'referred')),
    note         text NOT NULL DEFAULT '',
    reviewer     text NOT NULL DEFAULT 'local analyst',
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS review_actions_subject ON review_actions (scope, subject_kind, subject_id);
