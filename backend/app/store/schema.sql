-- FieldScout schema (Supabase / any Postgres 13+). Applied by `python cli.py init-db`; safe to re-run.
CREATE TABLE IF NOT EXISTS sites (
    key               text PRIMARY KEY,
    name              text NOT NULL DEFAULT '',
    form_domains      text[] NOT NULL DEFAULT '{}',
    seeds             text[] NOT NULL DEFAULT '{}',
    allow             text[] NOT NULL DEFAULT '{}',
    deny              text[] NOT NULL DEFAULT '{}',
    max_pages         integer NOT NULL DEFAULT 300,
    thresholds        jsonb NOT NULL DEFAULT '{}',
    enabled           boolean NOT NULL DEFAULT true,
    updated_at        double precision,
    last_refreshed_at double precision,
    last_checked_at   double precision,
    last_check        jsonb,
    index_version     integer NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pages (
    site_key      text NOT NULL REFERENCES sites(key) ON DELETE CASCADE,
    url           text NOT NULL,
    title         text,
    content_hash  text,
    etag          text,
    last_modified text,
    status        integer,
    fetched_at    double precision,
    links         text[],            -- in-scope outlinks, so 304 (unchanged) pages can still be expanded
    PRIMARY KEY (site_key, url)
);

-- Embeddings are stored as real[] (search runs in memory with numpy, so pgvector is not required).
CREATE TABLE IF NOT EXISTS chunks (
    site_key     text NOT NULL REFERENCES sites(key) ON DELETE CASCADE,
    id           text NOT NULL,
    page_url     text NOT NULL,
    seq          integer NOT NULL,
    data         jsonb NOT NULL,
    embedding    real[],
    PRIMARY KEY (site_key, id)
);
ALTER TABLE pages ADD COLUMN IF NOT EXISTS links text[];
CREATE INDEX IF NOT EXISTS chunks_site_page ON chunks (site_key, page_url);

CREATE TABLE IF NOT EXISTS refresh_jobs (
    id              bigserial PRIMARY KEY,
    site_key        text NOT NULL REFERENCES sites(key) ON DELETE CASCADE,
    kind            text NOT NULL,
    status          text NOT NULL,
    triggered_by    text,
    created_at      double precision,
    started_at      double precision,
    finished_at     double precision,
    pages_new       integer DEFAULT 0,
    pages_changed   integer DEFAULT 0,
    pages_unchanged integer DEFAULT 0,
    pages_removed   integer DEFAULT 0,
    chunks_total    integer,
    error           text,
    log             text DEFAULT ''
);
CREATE INDEX IF NOT EXISTS refresh_jobs_site ON refresh_jobs (site_key, id DESC);

CREATE TABLE IF NOT EXISTS help_cache (
    key        text PRIMARY KEY,
    site_key   text,
    resp       jsonb NOT NULL,
    created_at double precision
);
CREATE INDEX IF NOT EXISTS help_cache_site ON help_cache (site_key);

-- Shared per-client request counters (fixed windows), so every serverless instance enforces one limit.
-- `client` is a salted hash of the IP address, not the address itself.
CREATE TABLE IF NOT EXISTS rate_limits (
    bucket       text NOT NULL,
    client       text NOT NULL,
    window_start bigint NOT NULL,
    hits         integer NOT NULL,
    PRIMARY KEY (bucket, client, window_start)
);

-- The API connects with the database owner role; keep these tables away from Supabase's public REST API.
ALTER TABLE sites ENABLE ROW LEVEL SECURITY;
ALTER TABLE pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE refresh_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE help_cache ENABLE ROW LEVEL SECURITY;
ALTER TABLE rate_limits ENABLE ROW LEVEL SECURITY;
