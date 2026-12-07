"""liveness: a crawl can fetch successfully while saving nothing, which only progress can show."""

from types import SimpleNamespace

import pytest
from pw_foundation.exceptions import InvalidInputError

from pagespring import liveness
from pagespring.liveness import CrawlProgress, ProgressWatchdog


class _Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def test_fresh_watchdog_is_not_stalled():
    clock = _Clock()
    assert ProgressWatchdog(stall_after_s=300, now=clock).stalled() is False


def test_stalls_after_the_window_without_progress():
    clock = _Clock()
    wd = ProgressWatchdog(stall_after_s=300, now=clock)
    clock.advance(299)
    assert wd.stalled() is False
    clock.advance(2)
    assert wd.stalled() is True


def test_progress_resets_the_window():
    clock = _Clock()
    wd = ProgressWatchdog(stall_after_s=300, now=clock)
    clock.advance(299)
    wd.progress()
    clock.advance(299)
    assert wd.stalled() is False, "progress should have reset the clock"
    clock.advance(2)
    assert wd.stalled() is True


def test_zero_disables_the_watchdog():
    """Opting out must not degrade to 'stalls immediately'."""
    clock = _Clock()
    wd = ProgressWatchdog(stall_after_s=0, now=clock)
    clock.advance(10_000)
    assert wd.stalled() is False


def test_negative_is_rejected_rather_than_silently_disabling():
    with pytest.raises(InvalidInputError):
        ProgressWatchdog(stall_after_s=-1)


def test_reports_how_long_it_has_been_idle():
    clock = _Clock()
    wd = ProgressWatchdog(stall_after_s=300, now=clock)
    clock.advance(42)
    assert wd.idle_s() == pytest.approx(42)


class TestCrawlProgress:
    @pytest.fixture
    def events(self, monkeypatch):
        # The whole name, not `log.info`: undoing a patch on the lazy logger can leave it a stale method.
        out: list[tuple[str, dict]] = []
        fake = SimpleNamespace(info=lambda event, **kw: out.append((event, kw)))
        monkeypatch.setattr(liveness, "log", fake)
        return out

    def test_nothing_before_the_interval(self, events):
        clock = _Clock()
        progress = CrawlProgress("sitemap_crawl", now=clock)
        for n in range(5):
            clock.advance(5)
            progress.report(staged=n, lost=0)
        assert events == []

    def test_one_event_after_the_interval_with_the_counts(self, events):
        clock = _Clock()
        progress = CrawlProgress("apple_help", now=clock)
        clock.advance(liveness.PROGRESS_EVERY_S + 1)
        progress.report(staged=12, lost=2)
        progress.report(staged=13, lost=2)
        assert events == [
            ("crawl.progress", {"crawl": "apple_help", "staged": 12, "lost": 2, "elapsed_s": 31})
        ]

    def test_the_interval_restarts_after_each_event(self, events):
        clock = _Clock()
        progress = CrawlProgress("x", now=clock)
        for _ in range(4):
            clock.advance(liveness.PROGRESS_EVERY_S)
            progress.report(staged=1, lost=0)
        assert [kw["elapsed_s"] for _, kw in events] == [30, 60, 90, 120]
