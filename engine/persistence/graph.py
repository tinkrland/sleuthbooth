"""entity graph and baseline persistence.

postgres + pgvector is the production target: handles, emails and mutual connections
merge into one target entity, and case embeddings let a repeat lookup surface prior
lore automatically. sqlite is the fallback so the engine runs on a laptop with no
services, and the dossier always says which one it used.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from typing import Any

from .. import config

SQLITE_PATH = os.environ.get("SLEUTH_GRAPH_DB", "engine/.state/graph.sqlite3")

SCHEMA_SQLITE = """
create table if not exists entities (
  case_id text not null, kind text not null, value text not null, source text not null,
  url text, confidence text, discovered_via text, created_at real not null,
  primary key (case_id, kind, value, source)
);
create index if not exists entities_value on entities(value);
create table if not exists snapshots (
  entity_key text not null, source text not null, taken_at real not null, payload text not null,
  primary key (entity_key, source)
);
create table if not exists baselines (
  entity_key text not null, metric text not null, payload text not null, updated_at real not null,
  primary key (entity_key, metric)
);
create table if not exists avatar_tags (
  avatar_url text primary key, tags text not null, updated_at real not null
);
create table if not exists cases (
  case_id text primary key, seed text not null, entity_key text not null,
  score integer, band text, embedding text, created_at real not null
);
"""


class Graph:
    def __init__(self):
        self.mode = "sqlite"
        self._pg = None
        if config.postgres_available():
            try:
                import psycopg

                self._pg = psycopg.connect(config.DATABASE_URL, autocommit=True)
                self.mode = "postgres+pgvector"
            except Exception:
                self._pg = None
        if self._pg is None:
            os.makedirs(os.path.dirname(SQLITE_PATH) or ".", exist_ok=True)
            self._db = sqlite3.connect(SQLITE_PATH, check_same_thread=False)
            self._db.executescript(SCHEMA_SQLITE)
            self._db.commit()

    # ---- entities -----------------------------------------------------------
    def upsert_entities(self, case_id: str, entities: list[dict]) -> None:
        now = time.time()
        rows = [
            (case_id, e["kind"], e["value"], e["source"], e.get("url"), e.get("confidence", "confirmed"),
             e.get("discovered_via", "seed"), now)
            for e in entities
        ]
        if self._pg is not None:
            with self._pg.cursor() as cur:
                cur.executemany(
                    """insert into entities (case_id, kind, value, source, url, confidence, discovered_via, created_at)
                       values (%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing""",
                    rows,
                )
            return
        self._db.executemany("insert or ignore into entities values (?,?,?,?,?,?,?,?)", rows)
        self._db.commit()

    def prior_lore(self, entity_key: str, limit: int = 5) -> list[dict]:
        """repeat lookups surface prior red flags. this is the feature that makes the
        second call cheaper and meaner than the first."""
        if self._pg is not None:
            with self._pg.cursor() as cur:
                cur.execute(
                    "select case_id, seed, score, band, created_at from cases where entity_key=%s "
                    "order by created_at desc limit %s",
                    (entity_key, limit),
                )
                return [
                    {"case_id": c, "seed": s, "score": sc, "band": b, "at": t}
                    for c, s, sc, b, t in cur.fetchall()
                ]
        rows = self._db.execute(
            "select case_id, seed, score, band, created_at from cases where entity_key=? "
            "order by created_at desc limit ?",
            (entity_key, limit),
        ).fetchall()
        return [{"case_id": c, "seed": s, "score": sc, "band": b, "at": t} for c, s, sc, b, t in rows]

    def record_case(self, case_id: str, seed: str, entity_key: str, score: int | None,
                    band: str | None, embedding: list[float] | None) -> None:
        now = time.time()
        blob = json.dumps(embedding) if embedding else None
        if self._pg is not None:
            with self._pg.cursor() as cur:
                cur.execute(
                    """insert into cases (case_id, seed, entity_key, score, band, embedding, created_at)
                       values (%s,%s,%s,%s,%s,%s::vector,%s) on conflict (case_id) do update
                       set score=excluded.score, band=excluded.band, embedding=excluded.embedding""",
                    (case_id, seed, entity_key, score, band, blob, now),
                )
            return
        self._db.execute(
            "insert or replace into cases values (?,?,?,?,?,?,?)",
            (case_id, seed, entity_key, score, band, blob, now),
        )
        self._db.commit()

    # ---- snapshots (following lists, follower lists) -------------------------
    def get_snapshot(self, entity_key: str, source: str) -> dict | None:
        if self._pg is not None:
            with self._pg.cursor() as cur:
                cur.execute("select payload from snapshots where entity_key=%s and source=%s",
                            (entity_key, source))
                row = cur.fetchone()
                return json.loads(row[0]) if row else None
        row = self._db.execute(
            "select payload from snapshots where entity_key=? and source=?", (entity_key, source)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def put_snapshot(self, entity_key: str, source: str, payload: dict) -> None:
        blob = json.dumps(payload)
        now = time.time()
        if self._pg is not None:
            with self._pg.cursor() as cur:
                cur.execute(
                    """insert into snapshots (entity_key, source, taken_at, payload) values (%s,%s,%s,%s)
                       on conflict (entity_key, source) do update set taken_at=excluded.taken_at,
                       payload=excluded.payload""",
                    (entity_key, source, now, blob),
                )
            return
        self._db.execute("insert or replace into snapshots values (?,?,?,?)", (entity_key, source, now, blob))
        self._db.commit()

    # ---- baselines ----------------------------------------------------------
    def get_baseline(self, entity_key: str, metric: str) -> dict | None:
        if self._pg is not None:
            with self._pg.cursor() as cur:
                cur.execute("select payload from baselines where entity_key=%s and metric=%s",
                            (entity_key, metric))
                row = cur.fetchone()
                return json.loads(row[0]) if row else None
        row = self._db.execute(
            "select payload from baselines where entity_key=? and metric=?", (entity_key, metric)
        ).fetchone()
        return json.loads(row[0]) if row else None

    def put_baseline(self, entity_key: str, metric: str, payload: dict) -> None:
        blob = json.dumps(payload)
        now = time.time()
        if self._pg is not None:
            with self._pg.cursor() as cur:
                cur.execute(
                    """insert into baselines (entity_key, metric, payload, updated_at) values (%s,%s,%s,%s)
                       on conflict (entity_key, metric) do update set payload=excluded.payload,
                       updated_at=excluded.updated_at""",
                    (entity_key, metric, blob, now),
                )
            return
        self._db.execute("insert or replace into baselines values (?,?,?,?)", (entity_key, metric, blob, now))
        self._db.commit()

    # ---- avatar tags --------------------------------------------------------
    def get_avatar_tags(self, avatar_url: str) -> list[str] | None:
        if self._pg is not None:
            with self._pg.cursor() as cur:
                cur.execute("select tags from avatar_tags where avatar_url=%s", (avatar_url,))
                row = cur.fetchone()
                return json.loads(row[0]) if row else None
        row = self._db.execute("select tags from avatar_tags where avatar_url=?", (avatar_url,)).fetchone()
        return json.loads(row[0]) if row else None

    def put_avatar_tags(self, avatar_url: str, tags: list[str]) -> None:
        blob = json.dumps(tags)
        now = time.time()
        if self._pg is not None:
            with self._pg.cursor() as cur:
                cur.execute(
                    """insert into avatar_tags (avatar_url, tags, updated_at) values (%s,%s,%s)
                       on conflict (avatar_url) do update set tags=excluded.tags, updated_at=excluded.updated_at""",
                    (avatar_url, blob, now),
                )
            return
        self._db.execute("insert or replace into avatar_tags values (?,?,?)", (avatar_url, blob, now))
        self._db.commit()

    def stats(self) -> dict[str, Any]:
        if self._pg is not None:
            return {"mode": self.mode}
        return {
            "mode": self.mode,
            "entities": self._db.execute("select count(*) from entities").fetchone()[0],
            "cases": self._db.execute("select count(*) from cases").fetchone()[0],
            "snapshots": self._db.execute("select count(*) from snapshots").fetchone()[0],
        }


_GRAPH: Graph | None = None


def graph() -> Graph:
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = Graph()
    return _GRAPH
