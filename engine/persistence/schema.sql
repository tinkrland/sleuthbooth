-- production schema. postgres 16 + pgvector.
-- the engine runs on sqlite without this file; this is the version that keeps lore
-- across restarts and lets a repeat lookup find prior red flags by embedding.

create extension if not exists vector;

create table if not exists entities (
  case_id         text not null,
  kind            text not null,
  value           text not null,
  source          text not null,
  url             text,
  confidence      text default 'confirmed',
  discovered_via  text default 'seed',
  created_at      timestamptz not null default now(),
  primary key (case_id, kind, value, source)
);
create index if not exists entities_value_idx on entities (value);

-- following/follower list snapshots, so set differences survive the 24h case ttl
create table if not exists snapshots (
  entity_key text not null,
  source     text not null,
  taken_at   timestamptz not null default now(),
  payload    jsonb not null,
  primary key (entity_key, source)
);

create table if not exists baselines (
  entity_key text not null,
  metric     text not null,
  payload    jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (entity_key, metric)
);

create table if not exists avatar_tags (
  avatar_url text primary key,
  tags       jsonb not null,
  updated_at timestamptz not null default now()
);

create table if not exists cases (
  case_id    text primary key,
  seed       text not null,
  entity_key text not null,
  score      integer,
  band       text,
  embedding  vector(384),
  created_at timestamptz not null default now()
);
create index if not exists cases_entity_idx on cases (entity_key);
create index if not exists cases_embedding_idx on cases using ivfflat (embedding vector_cosine_ops);

-- repeat lookups: nearest prior cases by embedding, filtered to the same entity
-- select case_id, seed, score, band, 1 - (embedding <=> $1) as similarity
-- from cases where entity_key = $2 order by embedding <=> $1 limit 5;
