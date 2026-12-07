"""Crawl liveness: a watchdog for queue-driven crawls, which can fetch 200s forever while saving
nothing (a stall surfaces as ``truncated``), and a periodic progress event for long crawls."""

from __future__ import annotations

import time
from collections.abc import Callable

from pw_foundation.exceptions import InvalidInputError
from pw_foundation.log import get_logger

log = get_logger(__name__)

PROGRESS_EVERY_S = 30.0


class ProgressWatchdog:
    """Time since the last real progress; ``stalled()`` past ``stall_after_s`` idle seconds. 0
    disables it, and a negative window raises, so a typo'd config can't silently drop the guard."""

    def __init__(self, *, stall_after_s: float, now: Callable[[], float] = time.monotonic) -> None:
        if stall_after_s < 0:
            raise InvalidInputError(f"stall_after_s must be >= 0 (0 disables), got {stall_after_s}")
        self._window = stall_after_s
        self._now = now
        self._last = now()

    def progress(self) -> None:
        """Call when the crawl produced something — a page saved, not a page fetched."""
        self._last = self._now()

    def idle_s(self) -> float:
        return self._now() - self._last

    def stalled(self) -> bool:
        return bool(self._window) and self.idle_s() > self._window


class CrawlProgress:
    """Logs ``crawl.progress`` (pages staged and lost so far, elapsed seconds) from a crawl loop, at
    most once every ``PROGRESS_EVERY_S`` seconds however often ``report`` is called."""

    def __init__(self, crawl: str, *, now: Callable[[], float] = time.monotonic) -> None:
        self._crawl = crawl
        self._now = now
        self._start = self._last = now()

    def report(self, *, staged: int, lost: int) -> None:
        t = self._now()
        if t - self._last < PROGRESS_EVERY_S:
            return
        self._last = t
        log.info(
            "crawl.progress",
            crawl=self._crawl,
            staged=staged,
            lost=lost,
            elapsed_s=round(t - self._start),
        )
