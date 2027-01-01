"""venmo skeleton. payment ledger and transaction notes. the pitch rule it serves stays a caller observation."""

from __future__ import annotations

from ._skeleton import Skeleton
from .capability import CAPABILITY

NAME = "venmo"
CAPS = (("ledger",))
STATUS, _, WHY = CAPABILITY[NAME]

adapter = Skeleton(NAME, CAPS, STATUS, WHY)
collect = adapter.collect
status = adapter.status
lookup = adapter.lookup
