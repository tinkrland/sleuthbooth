"""counters that only mean something twice.

"he hasn't replied since tuesday" is a claim about his behaviour. "his story snap count went from 4
to 7 between tuesday and now" is a fact about the public record that either supports the claim or
does not. that comparison needs two readings, so this module keeps the first one.

storage is a single json file, keyed per source and handle, written atomically. it is deliberately
dumb: no database, no ttl, no cleverness. a counter that cannot be read back is not a counter.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import tempfile

DEFAULT_PATH = ".state/counters.json"


def path() -> pathlib.Path:
    """where the readings live. env override exists so tests never touch the real file."""
    return pathlib.Path(os.environ.get("SLEUTH_COUNTERS_FILE") or DEFAULT_PATH)


def load(where: pathlib.Path | str | None = None) -> dict:
    file = pathlib.Path(where) if where else path()
    try:
        return json.loads(file.read_text())
    except (OSError, ValueError):
        return {}


def save(state: dict, where: pathlib.Path | str | None = None) -> None:
    """write the whole file through a temp file, so a crash cannot leave half a reading behind."""
    file = pathlib.Path(where) if where else path()
    file.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=str(file.parent), prefix=".counters-")
    with os.fdopen(handle, "w") as fh:
        json.dump(state, fh, indent=1, sort_keys=True)
    os.replace(temporary, file)


def _numbers(counters: dict) -> dict[str, float]:
    return {key: value for key, value in counters.items()
            if isinstance(value, (int, float)) and not isinstance(value, bool)}


def remember(source: str, handle: str, counters: dict, quiet_since: str | None = None,
             where: pathlib.Path | str | None = None, now: dt.datetime | None = None) -> dict:
    """record this reading and compare it to the last one.

    the first call for a handle is a baseline and says so: `comparable` is false, because one
    reading can describe a person but cannot describe a change. `quiet_since` is the caller's claim
    about when the subject last replied; when counters moved after that, `moved_while_quiet` is the
    finding, and when they did not, that is a finding too.
    """
    key = f"{source}:{handle.strip('@').lower()}"
    state = load(where)
    entry = state.get(key) or {}
    previous = _numbers(entry.get("counters") or {})
    current = _numbers(counters)
    stamp = (now or dt.datetime.now(dt.timezone.utc)).isoformat(timespec="seconds")

    deltas = {name: current[name] - previous[name] for name in current if name in previous}
    moved = sorted(name for name, delta in deltas.items() if delta)

    reading = {
        "checked_at": stamp,
        "previous_checked_at": entry.get("checked_at"),
        "first_seen": entry.get("first_seen") or stamp,
        "comparable": bool(previous),
        "previous": previous or None,
        "current": current,
        "deltas": deltas,
        "moved": moved,
        "quiet_since": quiet_since,
        "moved_while_quiet": bool(quiet_since and moved),
    }

    state[key] = {"counters": current, "checked_at": stamp,
                  "first_seen": reading["first_seen"], "quiet_since": quiet_since}
    save(state, where)
    return reading


def describe(reading: dict) -> str:
    """one sentence a caller can hear mid-call, with no verdict in it."""
    if not reading.get("comparable"):
        return (f"baseline recorded at {reading['checked_at']}: the next check is the one that can say "
                "whether his numbers moved")
    since = reading.get("previous_checked_at") or "the last check"
    if not reading.get("moved"):
        return f"nothing moved since {since}: {reading['current']}"
    moved = ", ".join(f"{name} {reading['deltas'][name]:+g}" for name in reading["moved"])
    if reading.get("quiet_since"):
        return (f"{moved} between {since} and {reading['checked_at']}, while the caller says he has not "
                f"replied since {reading['quiet_since']}")
    return f"{moved} between {since} and {reading['checked_at']}"
