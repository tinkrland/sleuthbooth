"""imessage: no last-seen exists to read, and this file says so instead of pretending.

apple publishes nothing about whether a person has opened imessage. read receipts are per
conversation, exchanged inside an end-to-end encrypted thread, and there is no status endpoint, no
public profile, and no web surface to scrape. snapchat's story timestamp and reddit's newest comment
are weak proxies; imessage has no proxy at all.

so the only honest route is the one the caller owns: a chat.db export from their own mac, which
`read_chat_db` parses for the newest message per handle. that is a fact about the caller's own
conversation, not about the subject's phone, and the note says so.
"""

from __future__ import annotations

import datetime as dt
import pathlib
import sqlite3

from ..signals import CONFIRMED, Docket, Signal

NAME = "imessage"
CAPS = ("activity",)
WHY_IMPOSSIBLE = (
    "imessage has no last-seen surface: read receipts are per-conversation and end-to-end encrypted, "
    "and apple publishes no status endpoint. the only route is a chat.db export the caller owns"
)

# apple counts seconds from 2001-01-01, and modern chat.db stores nanoseconds
APPLE_EPOCH = dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc)


def status() -> tuple[str, str]:
    return "unavailable", WHY_IMPOSSIBLE


def collect(docket: Docket, handle: str) -> None:
    docket.blocked(NAME, WHY_IMPOSSIBLE)


def _when(raw) -> dt.datetime | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value > 1e15:  # nanoseconds
        value /= 1e9
    elif value > 1e12:  # milliseconds
        value /= 1e3
    try:
        return APPLE_EPOCH + dt.timedelta(seconds=value)
    except (OverflowError, ValueError):
        return None


def read_chat_db(path: str, limit: int = 25) -> dict:
    """newest message per handle in a chat.db the caller supplied. read-only, never writes."""
    file = pathlib.Path(path)
    if not file.exists():
        return {"read": False, "why": "chat.db path does not exist"}
    try:
        connection = sqlite3.connect(f"file:{file}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        return {"read": False, "why": f"cannot open chat.db: {exc}"}
    try:
        rows = connection.execute(
            """
            SELECT handle.id AS handle, MAX(message.date) AS last, COUNT(*) AS messages
            FROM message
            JOIN handle ON message.handle_id = handle.ROWID
            GROUP BY handle.id
            ORDER BY last DESC
            LIMIT ?
            """,
            (max(1, min(200, limit)),),
        ).fetchall()
    except sqlite3.Error as exc:
        connection.close()
        return {"read": False, "why": f"chat.db has no message/handle tables this can read: {exc}"}
    connection.close()

    conversations = []
    for handle_id, last, messages in rows:
        stamp = _when(last)
        conversations.append({
            "handle": handle_id,
            "last_message": stamp.isoformat(timespec="seconds") if stamp else None,
            "messages": messages,
        })
    return {"read": True, "conversations": conversations,
            "note": "the newest message in the caller's own thread, which is not the subject's last-seen"}


def file_conversations(docket: Docket, path: str) -> Signal | None:
    """file a supplied chat.db as activity evidence. the caller owns the file; that is the whole basis."""
    result = read_chat_db(path)
    if not result.get("read"):
        docket.blocked(NAME, result.get("why", "chat.db could not be read"))
        return None
    signal = Signal(NAME, docket.subject, "activity", result, None, CONFIRMED,
                    "parsed from a chat.db the caller supplied: it proves their thread, not his phone")
    docket.add(signal)
    return signal
