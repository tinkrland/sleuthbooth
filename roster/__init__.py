"""the roster: who called, whose docket, which target.

the engine answers questions about one person. the roster is the only part that remembers the
client asking, and it is deliberately dull: three tables and a status field.
"""

from __future__ import annotations

from .registry import (ACTIVE, CLOSED, MUTED, STATUSES, Registry, roster,
                       roster_if_present)

__all__ = ["ACTIVE", "CLOSED", "MUTED", "STATUSES", "Registry", "roster", "roster_if_present"]
