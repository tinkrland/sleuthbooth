"""the docket: everything the desk learns about a subject, normalized.

a signal is one verified observation from one public source. nothing enters the
docket without a url, because the whole product is "we don't predict your future,
we investigate your present" and an investigation without evidence is a vibe.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json

# confidence ladder. the desk never inflates one of these.
CONFIRMED = "confirmed"  # source returned it directly, url in hand
PARTIAL = "partial"      # source returned something adjacent, may not be the same person
BLOCKED = "blocked"      # source exists but refused us this run
UNAVAILABLE = "unavailable"  # no public route exists at all


@dataclasses.dataclass
class Signal:
    source: str
    subject: str
    kind: str  # identity | activity | graph | ledger | manual
    observed: dict
    url: str | None = None
    confidence: str = CONFIRMED
    note: str = ""
    collected_at: str = dataclasses.field(
        default_factory=lambda: dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    )

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)


class Docket:
    """an investigation file. one per caller, one per subject."""

    def __init__(self, subject: str):
        self.subject = subject
        self.signals: list[Signal] = []

    def add(self, signal: Signal) -> Signal:
        self.signals.append(signal)
        return signal

    def blocked(self, source: str, reason: str, url: str | None = None) -> Signal:
        return self.add(Signal(source, self.subject, "identity", {}, url, BLOCKED, reason))

    def unavailable(self, source: str, reason: str) -> Signal:
        return self.add(Signal(source, self.subject, "identity", {}, None, UNAVAILABLE, reason))

    def of(self, kind: str) -> list[Signal]:
        return [s for s in self.signals if s.kind == kind]

    def usable(self) -> list[Signal]:
        return [s for s in self.signals if s.confidence in (CONFIRMED, PARTIAL)]

    def handles(self) -> dict[str, str]:
        """every identifier we can pivot on, gathered from confirmed identity signals."""
        out: dict[str, str] = {}
        for sig in self.of("identity"):
            for key in ("handle", "username", "vanity", "did"):
                if sig.observed.get(key):
                    out[f"{sig.source}:{key}"] = str(sig.observed[key])
        return out

    def to_dict(self) -> dict:
        return {
            "subject": self.subject,
            "collected_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "signal_count": len(self.signals),
            "signals": [s.to_dict() for s in self.signals],
        }

    def save(self, path: str) -> str:
        with open(path, "w") as fh:
            json.dump(self.to_dict(), fh, indent=2)
        return path


def hours_of(post_times: list[dt.datetime]) -> dict:
    """posting-hour histogram. the 02:14am signal is the whole brand, so measure it."""
    if not post_times:
        return {}
    hours: dict[int, int] = {}
    for stamp in post_times:
        hours[stamp.hour] = hours.get(stamp.hour, 0) + 1
    late = sum(count for hour, count in hours.items() if hour >= 1 and hour <= 4)
    return {
        "hours": dict(sorted(hours.items())),
        "late_night_share": round(late / len(post_times), 3),
        "n": len(post_times),
    }
