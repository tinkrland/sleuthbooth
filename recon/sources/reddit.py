"""reddit skeleton. post and comment history."""

from __future__ import annotations

from ._skeleton import Skeleton
from .capability import CAPABILITY

NAME = "reddit"
CAPS = (("identity", "activity"))
STATUS, _, WHY = CAPABILITY[NAME]

adapter = Skeleton(NAME, CAPS, STATUS, WHY)
collect = adapter.collect
status = adapter.status
lookup = adapter.lookup
