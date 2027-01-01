"""the seam for a source the desk cannot reach yet.

a skeleton exists for two reasons: the registry can state the truth about a source in one
place instead of a comment, and the day someone pays for a provider or hands over a session
there is one file to fill in rather than a matrix to remember.

a skeleton never returns data. `collect` records the refusal on the docket and `lookup`
raises, so a caller that forgets to check `status()` fails loudly instead of scoring a
silent zero as if it had looked.
"""

from __future__ import annotations

import dataclasses


class SourceUnavailable(RuntimeError):
    """raised when a skeleton is called as though it worked."""

    def __init__(self, name: str, why: str) -> None:
        super().__init__(f"{name} cannot be reached: {why}")
        self.name = name
        self.why = why


@dataclasses.dataclass
class Skeleton:
    NAME: str
    CAPS: tuple[str, ...]
    STATUS: str  # blocked | needs-key | unavailable
    WHY: str
    IMPLEMENTED: bool = False  # a skeleton never is, however real its seam

    def status(self) -> tuple[str, str]:
        return self.STATUS, self.WHY

    def collect(self, docket, handle: str):
        """record the refusal where the audit can see it. no network, no pretending."""
        docket.blocked(self.NAME, self.WHY)
        return None

    def lookup(self, *args, **kwargs):
        raise SourceUnavailable(self.NAME, self.WHY)
