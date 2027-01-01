"""lastfm skeleton. scrobble history, which would be a third clock for stage 3."""

from __future__ import annotations

from ._skeleton import Skeleton
from .capability import CAPABILITY

NAME = "lastfm"
CAPS = (("activity",))
STATUS, _, WHY = CAPABILITY[NAME]

adapter = Skeleton(NAME, CAPS, STATUS, WHY)
collect = adapter.collect
status = adapter.status
lookup = adapter.lookup
