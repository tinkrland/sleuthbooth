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

-- the docket: who called, whose board, which target. the roster runs on sqlite today
-- (roster/registry.py, .state/roster.sqlite3); this is the shape for the day the desk needs a
-- second process. the dossier still expires in 24h, these rows do not.
create table if not exists clients (
  client_id  text primary key,
  name       text not null default '',
  aliases    jsonb not null default '[]',
  notes      text not null default '',
  created_at timestamptz not null default now(),
  first_seen timestamptz,
  last_seen  timestamptz,
  calls      integer not null default 0
);

create table if not exists calls (
  id        bigserial primary key,
  client_id text not null references clients(client_id),
  at        timestamptz not null default now(),
  channel   text not null default 'voice',
  subject   text not null default '',
  note      text not null default ''
);
create index if not exists calls_client_idx on calls (client_id, at desc);

create table if not exists targets (
  target_id    text primary key,
  client_id    text not null references clients(client_id),
  label        text not null,
  aliases      jsonb not null default '[]',
  status       text not null default 'active' check (status in ('active', 'muted', 'closed')),
  status_note  text not null default '',
  status_at    timestamptz,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  checks       integer not null default 0,
  last_checked timestamptz,
  last_score   integer,
  last_band    text
);
create index if not exists targets_client_idx on targets (client_id, status);

-- a case can be filed on more than one target; the dossier is the evidence, this is the index
create table if not exists target_cases (
  case_id   text not null,
  target_id text not null references targets(target_id),
  seed      text not null,
  score     integer,
  band      text,
  status    text,
  signals   integer,
  sources   jsonb not null default '[]',
  filed_at  timestamptz not null default now(),
  primary key (case_id, target_id)
);

create table if not exists target_notes (
  id         bigserial primary key,
  target_id  text not null references targets(target_id),
  at         timestamptz not null default now(),
  kind       text not null default 'context',
  body       text not null,
  url        text,
  confidence text not null default 'caller-supplied'
);
create index if not exists target_notes_idx on target_notes (target_id, at desc);

create table if not exists target_status_log (
  id        bigserial primary key,
  target_id text not null references targets(target_id),
  status    text not null,
  note      text not null default '',
  at        timestamptz not null default now()
);
create index if not exists target_status_idx on target_status_log (target_id, at);
