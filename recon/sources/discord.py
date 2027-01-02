"""discord skeleton. servers and presence are not public, and an email cannot reach them either."""

from __future__ import annotations

from ._skeleton import Skeleton
from .capability import CAPABILITY

NAME = "discord"
CAPS = (("membership",), ("presence",))
STATUS, _, WHY = CAPABILITY[NAME]

adapter = Skeleton(NAME, CAPS, STATUS, WHY)
collect = adapter.collect
status = adapter.status
lookup = adapter.lookup
