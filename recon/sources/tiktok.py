"""tiktok skeleton. engagement and follows."""

from __future__ import annotations

from ._skeleton import Skeleton
from .capability import CAPABILITY

NAME = "tiktok"
CAPS = (("identity", "activity"))
STATUS, _, WHY = CAPABILITY[NAME]

adapter = Skeleton(NAME, CAPS, STATUS, WHY)
collect = adapter.collect
status = adapter.status
lookup = adapter.lookup
