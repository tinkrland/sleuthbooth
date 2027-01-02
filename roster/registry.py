"""who called, what they asked about, and whose file is still open.

the engine forgets a dossier after 24 hours on purpose. that is right for evidence about a real
person, and wrong for the front desk. a caller who rings back next week should not have to
re-explain that aron is over, that joshua is not, and that the third name on the list is the
same man under a second handle.

so this is the part that survives. one client per caller, one docket per client, one target per
person they are actually asking about, and a status on each: active, muted, closed. muting is
not deletion. a muted target keeps its file, its cases and its notes, and drops off the board
the desk reads from, because "he is not in my life anymore" is a change of attention, not a
change of fact. unmuting puts him back without re-collecting anything.

the ttl still holds where it belongs. the docket remembers what the desk concluded and when,
never the raw evidence, which is exactly the part that is supposed to evaporate. a case id on a
target may point at a dossier the store has already dropped; the profile says so instead of
pretending the file is still there.

sqlite, stdlib only, because the voice desk runs without the engine's dependencies and both of
them have to agree about who emma is. postgres ddl sits beside the engine schema for the day
the desk needs a second process.
"""

from __future__ import annotations

import datetime as dt
import os
import pathlib
import re
import sqlite3
import threading

DEFAULT_DB = os.environ.get("SLEUTH_ROSTER_DB", ".state/roster.sqlite3")

ACTIVE = "active"
MUTED = "muted"
CLOSED = "closed"
STATUSES = (ACTIVE, MUTED, CLOSED)

SCHEMA_SQLITE = """
create table if not exists clients (
  client_id  text primary key,
  name       text not null default '',
  aliases    text not null default '[]',
  notes      text not null default '',
  created_at real not null,
  first_seen real,
  last_seen  real,
  calls      integer not null default 0
);

create table if not exists calls (
  id        integer primary key autoincrement,
  client_id text not null,
  at        real not null,
  channel   text not null default 'voice',
  subject   text not null default '',
  note      text not null default ''
);
create index if not exists calls_client on calls(client_id, at);

create table if not exists targets (
  target_id   text primary key,
  client_id   text not null,
  label       text not null,
  aliases     text not null default '[]',
  status      text not null default 'active',
  status_note text not null default '',
  status_at   real,
  created_at  real not null,
  updated_at  real not null,
  checks      integer not null default 0,
  last_checked real,
  last_score  integer,
  last_band   text
);
create index if not exists targets_client on targets(client_id, status);

create table if not exists target_cases (
  case_id   text not null,
  target_id text not null,
  seed      text not null,
  score     integer,
  band      text,
  status    text,
  signals   integer,
  sources   text not null default '[]',
  filed_at  real not null,
  primary key (case_id, target_id)
);

create table if not exists target_notes (
  id         integer primary key autoincrement,
  target_id  text not null,
  at         real not null,
  kind       text not null default 'context',
  body       text not null,
  url        text,
  confidence text not null default 'caller-supplied'
);
create index if not exists notes_target on target_notes(target_id, at);

create table if not exists target_status_log (
  id        integer primary key autoincrement,
  target_id text not null,
  status    text not null,
  note      text not null default '',
  at        real not null
);
create index if not exists status_target on target_status_log(target_id, at);
"""


# ---- small normalisers -------------------------------------------------------
def norm(value: str) -> str:
    """handles, emails and numbers as the desk compares them. never as it displays them."""
    text = (value or "").strip().lower()
    if not text:
        return ""
    if text.startswith("@"):
        text = text[1:]
    if re.fullmatch(r"[\d\s\-\+\(\)]+", text):
        return re.sub(r"[^\d\+]", "", text)
    return text.rstrip("/")


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", norm(value)).strip("-") or "unknown"


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return dt.datetime.fromtimestamp(float(ts), dt.timezone.utc).isoformat(timespec="seconds")


def _now() -> float:
    return dt.datetime.now(dt.timezone.utc).timestamp()


def _loads(raw: str | None) -> list:
    import json

    try:
        return list(json.loads(raw or "[]"))
    except (TypeError, ValueError):
        return []


def _dumps(values) -> str:
    import json

    return json.dumps(sorted({norm(v) for v in values if norm(v)}))


class Registry:
    """clients, their dockets, and the targets on them. one file, one lock, no daemon."""

    def __init__(self, path: str = DEFAULT_DB):
        self.path = path
        if path != ":memory:":
            pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA_SQLITE)
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # ---- clients: who called ------------------------------------------------
    def upsert_client(self, client_id: str, name: str = "", alias: str = "") -> dict:
        """find or create. an alias the desk has seen before resolves to the same person."""
        existing = self.client(client_id) or (self.who_called(alias) if alias else None)
        now = _now()
        if existing:
            aliases = _loads(self._row(existing["client_id"])["aliases"])
            if alias and norm(alias) not in aliases:
                aliases.append(norm(alias))
            with self._lock:
                self._db.execute(
                    "update clients set name = coalesce(nullif(?,''), name), aliases = ? where client_id = ?",
                    (name or "", _dumps(aliases), existing["client_id"]),
                )
                self._db.commit()
            return self.client(existing["client_id"])

        key = slug(client_id or name or alias)
        with self._lock:
            self._db.execute(
                "insert or ignore into clients (client_id, name, aliases, created_at, first_seen) "
                "values (?,?,?,?,?)",
                (key, name or client_id or alias, _dumps([alias] if alias else []), now, now),
            )
            self._db.commit()
        return self.client(key)

    def who_called(self, alias: str) -> dict | None:
        """the maintenance question: this number rang, whose docket is it."""
        wanted = norm(alias)
        if not wanted:
            return None
        with self._lock:
            rows = self._db.execute("select * from clients").fetchall()
        for row in rows:
            if row["client_id"] == wanted or wanted in _loads(row["aliases"]):
                return self._client(row)
        return None

    def client(self, client_id: str) -> dict | None:
        row = self._row(slug(client_id))
        if row is None:
            row = self.who_called(client_id)
            return row
        return self._client(row)

    def clients(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "select * from clients order by coalesce(last_seen, created_at) desc"
            ).fetchall()
        return [self._client(row) for row in rows]

    def touch(self, client_id: str, alias: str = "", subject: str = "", note: str = "",
              channel: str = "voice") -> dict:
        """a call happened. the counter, the timestamp and the line about what it was about."""
        client = self.upsert_client(client_id, alias=alias)
        now = _now()
        with self._lock:
            self._db.execute(
                "insert into calls (client_id, at, channel, subject, note) values (?,?,?,?,?)",
                (client["client_id"], now, channel, subject or "", note or ""),
            )
            self._db.execute(
                "update clients set calls = calls + 1, last_seen = ? where client_id = ?",
                (now, client["client_id"]),
            )
            self._db.commit()
        return self.client(client["client_id"])

    def calls(self, client_id: str, limit: int = 20) -> list[dict]:
        client = self.client(client_id)
        if not client:
            return []
        with self._lock:
            rows = self._db.execute(
                "select at, channel, subject, note from calls where client_id = ? order by at desc limit ?",
                (client["client_id"], int(limit)),
            ).fetchall()
        return [{"at": iso(r["at"]), "channel": r["channel"], "subject": r["subject"], "note": r["note"]}
                for r in rows]

    def note_client(self, client_id: str, body: str) -> dict:
        client = self.upsert_client(client_id)
        with self._lock:
            self._db.execute("update clients set notes = ? where client_id = ?", (body, client["client_id"]))
            self._db.commit()
        return self.client(client["client_id"])

    # ---- docket: what is on their board ------------------------------------
    def docket(self, client_id: str, create: bool = False) -> dict | None:
        client = self.client(client_id)
        if client is None and create:
            client = self.upsert_client(client_id)
        if client is None:
            return None
        with self._lock:
            rows = self._db.execute(
                "select * from targets where client_id = ? order by "
                "case status when 'active' then 0 when 'muted' then 1 else 2 end, updated_at desc,"
                " label asc",
                (client["client_id"],),
            ).fetchall()
        targets = [self._target(r) | {"last_note": self._last_note(r["target_id"])} for r in rows]
        board = {status: [t for t in targets if t["status"] == status] for status in STATUSES}
        return {
            "client": client,
            "targets": board,
            "counts": {status: len(board[status]) for status in STATUSES} | {"total": len(targets)},
            "last_call": self.calls(client["client_id"], limit=1)[0] if client["calls"] else None,
        }

    def add_target(self, client_id: str, label: str, aliases: list[str] | None = None,
                   note: str = "", status: str = ACTIVE) -> dict:
        """a name on the docket. idempotent: the same label twice is the same target."""
        client = self.upsert_client(client_id)
        label = (label or "").strip()
        if not label:
            raise ValueError("a target needs a label the client actually uses")
        found = self.target(client["client_id"], label)
        if found:
            if aliases:
                self.add_aliases(found["target_id"], aliases)
            return self.target_by_id(found["target_id"])

        now = _now()
        target_id = f"tgt_{client['client_id']}_{slug(label)}"
        with self._lock:
            self._db.execute(
                "insert or ignore into targets (target_id, client_id, label, aliases, status, status_note,"
                " status_at, created_at, updated_at) values (?,?,?,?,?,?,?,?,?)",
                (target_id, client["client_id"], label, _dumps(aliases or []), status, "", now, now, now),
            )
            self._db.execute(
                "insert into target_status_log (target_id, status, note, at) values (?,?,?,?)",
                (target_id, status, "opened", now),
            )
            self._db.commit()
        if note:
            self.note(target_id, note, kind="context")
        return self.target_by_id(target_id)

    def add_aliases(self, target_id: str, aliases: list[str]) -> dict:
        target = self.target_by_id(target_id)
        if target is None:
            raise KeyError(target_id)
        merged = _loads(self._row_target(target_id)["aliases"]) + [norm(a) for a in aliases if norm(a)]
        with self._lock:
            self._db.execute("update targets set aliases = ?, updated_at = ? where target_id = ?",
                             (_dumps(merged), _now(), target_id))
            self._db.commit()
        return self.target_by_id(target_id)

    def target(self, client_id: str, label_or_alias: str) -> dict | None:
        """resolve within one docket by label or by any handle the desk has seen for them."""
        client = self.client(client_id)
        if client is None:
            return None
        wanted = norm(label_or_alias)
        if not wanted:
            return None
        with self._lock:
            rows = self._db.execute("select * from targets where client_id = ?",
                                    (client["client_id"],)).fetchall()
        for row in rows:
            if norm(row["label"]) == wanted or wanted in _loads(row["aliases"]):
                return self._target(row)
        for row in rows:  # the "josh" / "joshua" case, once, and only within this docket
            if norm(row["label"]).startswith(wanted) or wanted.startswith(norm(row["label"])):
                return self._target(row)
        return None

    def target_by_id(self, target_id: str) -> dict | None:
        row = self._row_target(target_id)
        return self._target(row) if row else None

    def targets(self, client_id: str, status: str | None = None) -> list[dict]:
        client = self.client(client_id)
        if client is None:
            return []
        query = "select * from targets where client_id = ?"
        params: list = [client["client_id"]]
        if status:
            query += " and status = ?"
            params.append(status)
        with self._lock:
            rows = self._db.execute(query + " order by updated_at desc", params).fetchall()
        return [self._target(r) for r in rows]

    def set_status(self, target_id: str, status: str, why: str = "") -> dict:
        """mute, unmute, close. the file, the cases and the notes are untouched."""
        status = (status or "").strip().lower()
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        target = self.target_by_id(target_id)
        if target is None:
            raise KeyError(target_id)
        now = _now()
        with self._lock:
            self._db.execute(
                "update targets set status = ?, status_note = ?, status_at = ?, updated_at = ? "
                "where target_id = ?",
                (status, why or "", now, now, target_id),
            )
            self._db.execute(
                "insert into target_status_log (target_id, status, note, at) values (?,?,?,?)",
                (target_id, status, why or "", now),
            )
            self._db.commit()
        return self.target_by_id(target_id)

    def mute(self, target_id: str, why: str = "") -> dict:
        return self.set_status(target_id, MUTED, why)

    def unmute(self, target_id: str, why: str = "") -> dict:
        return self.set_status(target_id, ACTIVE, why)

    def close_target(self, target_id: str, why: str = "") -> dict:
        return self.set_status(target_id, CLOSED, why)

    # ---- profile: what the desk actually collected on one target ------------
    def link_case(self, target_id: str, case_id: str, seed: str = "", score: int | None = None,
                  band: str | None = None, status: str | None = None, signals: int | None = None,
                  sources: list[str] | None = None) -> dict:
        """file a case on a target. the seed joins the aliases, so the next call finds him."""
        target = self.target_by_id(target_id)
        if target is None:
            raise KeyError(target_id)
        now = _now()
        with self._lock:
            self._db.execute(
                "insert into target_cases (case_id, target_id, seed, score, band, status, signals, sources,"
                " filed_at) values (?,?,?,?,?,?,?,?,?) on conflict(case_id, target_id) do update set"
                " score = coalesce(excluded.score, score), band = coalesce(excluded.band, band),"
                " status = coalesce(excluded.status, status), signals = coalesce(excluded.signals, signals),"
                " sources = excluded.sources",
                (case_id, target_id, seed or target["label"], score, band, status, signals,
                 _dumps(sources or []), now),
            )
            self._db.execute(
                "update targets set checks = checks + 1, last_checked = ?, updated_at = ?,"
                " last_score = coalesce(?, last_score), last_band = coalesce(?, last_band)"
                " where target_id = ?",
                (now, now, score, band, target_id),
            )
            self._db.commit()
        if seed:
            self.add_aliases(target_id, [seed])
        return self.profile(target_id)

    def update_case(self, target_id: str, case_id: str, score: int | None = None,
                    band: str | None = None, status: str | None = None,
                    signals: int | None = None) -> None:
        """called when a case finishes, so the profile has the verdict after the dossier is gone."""
        target = self.target_by_id(target_id)
        if target is None:
            return
        with self._lock:
            self._db.execute(
                "update target_cases set score = coalesce(?, score), band = coalesce(?, band),"
                " status = coalesce(?, status), signals = coalesce(?, signals)"
                " where case_id = ? and target_id = ?",
                (score, band, status, signals, case_id, target_id),
            )
            self._db.execute(
                "update targets set last_score = coalesce(?, last_score), last_band = coalesce(?, last_band),"
                " updated_at = ? where target_id = ?",
                (score, band, _now(), target_id),
            )
            self._db.commit()

    def targets_for_case(self, case_id: str) -> list[str]:
        """which dockets a case was filed on. empty is the normal answer for an unclaimed case."""
        with self._lock:
            rows = self._db.execute("select target_id from target_cases where case_id = ?",
                                    (case_id,)).fetchall()
        return [row["target_id"] for row in rows]

    def note(self, target_id: str, body: str, kind: str = "context", url: str | None = None,
             confidence: str = "caller-supplied") -> dict:
        """the lore that has to outlive the dossier: what the client says, in their own words."""
        target = self.target_by_id(target_id)
        if target is None:
            raise KeyError(target_id)
        if not (body or "").strip():
            raise ValueError("an empty note is not a note")
        with self._lock:
            self._db.execute(
                "insert into target_notes (target_id, at, kind, body, url, confidence) values (?,?,?,?,?,?)",
                (target_id, _now(), kind, body.strip(), url, confidence),
            )
            self._db.execute("update targets set updated_at = ? where target_id = ?", (_now(), target_id))
            self._db.commit()
        return self.profile(target_id)

    def profile(self, target_id: str, live: dict | None = None) -> dict | None:
        """one target, its whole file, and an honest statement about the 24h window."""
        target = self.target_by_id(target_id)
        if target is None:
            return None
        with self._lock:
            cases = self._db.execute(
                "select * from target_cases where target_id = ? order by filed_at desc", (target_id,)
            ).fetchall()
            notes = self._db.execute(
                "select at, kind, body, url, confidence from target_notes where target_id = ?"
                " order by at desc", (target_id,)
            ).fetchall()
            history = self._db.execute(
                "select status, note, at from target_status_log where target_id = ? order by at asc",
                (target_id,)
            ).fetchall()

        rows = [
            {"case_id": c["case_id"], "seed": c["seed"], "score": c["score"], "band": c["band"],
             "status": c["status"], "signals": c["signals"], "sources": _loads(c["sources"]),
             "filed_at": iso(c["filed_at"])}
            for c in cases
        ]
        return {
            "target": target,
            "client": self.client(target["client_id"]),
            "cases": rows,
            "notes": [{"at": iso(n["at"]), "kind": n["kind"], "body": n["body"], "url": n["url"],
                       "confidence": n["confidence"]} for n in notes],
            "status_history": [{"status": h["status"], "note": h["note"], "at": iso(h["at"])}
                               for h in history],
            "live": live,
            "dossier_expired": live is None,
            "summary": self._summary(target, rows, live),
        }

    def attach_live(self, profile: dict, dossier) -> dict:
        """fold a dossier that is still inside its ttl into the profile, without storing it."""
        if dossier is None:
            return profile | {"live": None, "dossier_expired": True,
                              "summary": self._summary(profile["target"], profile["cases"], None)}
        score = getattr(dossier, "score", None)
        live = {
            "case_id": dossier.case_id,
            "status": dossier.status,
            "score": getattr(score, "value", None) if score else None,
            "band": getattr(score, "band", None) if score else None,
            "created_at": dossier.created_at,
            "expires_at": dossier.expires_at,
            "signals": len(dossier.signals),
            "note": "this dossier is still inside its 24h window. after that the profile keeps the"
                    " verdict and the count, not the evidence.",
        }
        return profile | {"live": live, "dossier_expired": False,
                          "summary": self._summary(profile["target"], profile["cases"], live)}

    # ---- rows -> dicts ------------------------------------------------------
    @staticmethod
    def _summary(target: dict, cases: list[dict], live: dict | None) -> str:
        bits = [f"{target['label']} is {target['status']}"
                + (f" ({target['status_note']})" if target.get("status_note") else "")]
        if live:
            bits.append(f"live case {live['case_id']}, {live['status']}"
                        + (f", score {live['score']}" if live.get("score") is not None else ""))
        elif cases:
            last = cases[0]
            bits.append(f"last case {last['filed_at']}, dossier expired"
                        + (f", score {last['score']}" if last.get("score") is not None else ""))
        else:
            bits.append("never collected")
        return ". ".join(bits)

    def _last_note(self, target_id: str) -> str | None:
        with self._lock:
            row = self._db.execute(
                "select body from target_notes where target_id = ? order by at desc limit 1", (target_id,)
            ).fetchone()
        return row["body"] if row else None

    def _row(self, client_id: str):
        with self._lock:
            return self._db.execute("select * from clients where client_id = ?", (client_id,)).fetchone()

    def _row_target(self, target_id: str):
        with self._lock:
            return self._db.execute("select * from targets where target_id = ?", (target_id,)).fetchone()

    @staticmethod
    def _client(row) -> dict:
        return {
            "client_id": row["client_id"],
            "name": row["name"],
            "aliases": _loads(row["aliases"]),
            "notes": row["notes"],
            "calls": row["calls"],
            "created_at": iso(row["created_at"]),
            "first_seen": iso(row["first_seen"]),
            "last_seen": iso(row["last_seen"]),
        }

    @staticmethod
    def _target(row) -> dict:
        return {
            "target_id": row["target_id"],
            "client_id": row["client_id"],
            "label": row["label"],
            "aliases": _loads(row["aliases"]),
            "status": row["status"],
            "status_note": row["status_note"],
            "status_at": iso(row["status_at"]),
            "created_at": iso(row["created_at"]),
            "updated_at": iso(row["updated_at"]),
            "checks": row["checks"],
            "last_checked": iso(row["last_checked"]),
            "last_score": row["last_score"],
            "last_band": row["last_band"],
        }


_REGISTRY: Registry | None = None


def roster_if_present(path: str | None = None) -> Registry | None:
    """the docket only if someone has already opened one.

    synthesis calls this on every case. a case that was never filed on a docket must not create
    one as a side effect of finishing, so absence is answered with None instead of a new file.
    """
    global _REGISTRY
    if _REGISTRY is not None:
        return _REGISTRY
    candidate = pathlib.Path(path or DEFAULT_DB)
    return Registry(str(candidate)) if candidate.exists() else None


def roster(path: str | None = None) -> Registry:
    """the process-wide docket. one file, shared by the engine and the voice desk."""
    global _REGISTRY
    if path is not None:
        return Registry(path)
    if _REGISTRY is None:
        _REGISTRY = Registry()
    return _REGISTRY
