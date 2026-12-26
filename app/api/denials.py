"""Log of access denials (ASVS 7.1.3, 7.2.2): a closed code and a reason, nothing else.

No identity, path, address or header is logged (the log would otherwise be a way to learn who
tried what). The rate is limited so that a flood of denied requests cannot flood the log: at most
``LIMIT`` lines per reason and ``WINDOW`` seconds, and one summary line with the count of the
suppressed ones when the window ends.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Final, Literal

from app.logging import log_event

Reason = Literal["gate", "csrf", "level"]
LIMIT: Final = 10
WINDOW: Final = 60.0
_log = logging.getLogger("caudal.access")


class DenialLog:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._state: dict[str, tuple[float, int, int]] = {}  # reason -> (start, logged, dropped)

    def note(self, reason: Reason) -> None:
        now = self._clock()
        summary = 0
        emit = False
        with self._lock:
            start, logged, dropped = self._state.get(reason, (now, 0, 0))
            if now - start >= WINDOW:
                summary = dropped
                start, logged, dropped = now, 0, 0
            if logged < LIMIT:
                logged += 1
                emit = True
            else:
                dropped += 1
            self._state[reason] = (start, logged, dropped)
        if summary:
            log_event(
                _log, logging.WARNING, "ACCESS_DENIED_SUPPRESSED", reason=reason, count=summary
            )
        if emit:
            log_event(_log, logging.WARNING, "ACCESS_DENIED", reason=reason)


DENIALS: Final = DenialLog()
