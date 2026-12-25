"""apple_help: Apple Support User Guides (``support.apple.com/guide/<slug>/``), every topic for the
platform crawled and merged under the welcome page's TOC (see ``_apple_merge``)."""

from __future__ import annotations

import json
import re
import time
from collections import deque
from pathlib import Path
from urllib.parse import urljoin, urlparse

from pw_foundation.exceptions import InvalidInputError
from pw_foundation.log import get_logger
from pw_foundation.utils.io import atomic_write_json

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.config import cfg
from pagespring.liveness import CrawlProgress, ProgressWatchdog
from pagespring.patterns._apple_merge import build_merged_html, toc_topic_slugs

log = get_logger(__name__)

_MAX_PAGES = 6000  # a capped crawl sets truncated
CRAWL_FAILURES = "crawl_failures.json"
# Apple links each topic as `<words>-<token>` and as bare `<token>`, one page; dedup on the token
# (its prefix varies within a guide) or half the crawl re-fetches.
_TOPIC_TOKEN_RE = re.compile(r"^[a-z]{2,6}(?:[0-9a-f]{6,}|_[a-z0-9]+)$")
_VERSION_SEG_RE = re.compile(r"^[0-9.]+$")
# A picture Apple names by id: a changed one gets a new id, never new bytes at this address.
_ID_IMAGE_RE = re.compile(
    r"https://ipcdn(?:-web)?\.apple\.com/assets/v2/web/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
)


def _parse_apple_url(url: str) -> tuple[str, str | None]:
    """(slug, platform) from a support.apple.com/guide/<slug>/<topic>/[<ver>/]<platform> URL.

    The platform is None when the path names none.
    """
    parts = [p for p in urlparse(url).path.split("/") if p]
    if "guide" not in parts:
        return (parts[-1] if parts else ""), None
    i = parts.index("guide")
    platform = next((p for p in parts[i + 3 :] if not _VERSION_SEG_RE.fullmatch(p)), None)
    return parts[i + 1], platform


def _welcome_url(url: str, slug: str, platform: str | None) -> str:
    """The guide's welcome page for the seed's host, locale prefix, and release."""
    p = urlparse(url)
    prefix, _, tail = p.path.partition("/guide/")
    release = [s for s in tail.split("/") if s][2:] or ([platform] if platform else [])
    return "/".join([f"{p.scheme}://{p.netloc}{prefix}/guide/{slug}/welcome", *release])


def _topic_link_re(url: str, slug: str, platform: str) -> re.Pattern[str]:
    """Links to this guide's topics for the platform, in url's locale."""
    # A locale seed follows only its own locale's links; a US seed takes the bare form.
    locale = re.escape(urlparse(url).path.partition("/guide/")[0])
    return re.compile(
        rf"{locale}/guide/{re.escape(slug)}/[A-Za-z0-9_-]+(?:/[0-9.]+)?/{re.escape(platform)}"
        r"(?:/[0-9.]+)?(?![A-Za-z0-9_-])"
    )


def _crawl(
    start_url: str, slug: str, platform: str | None, outdir: Path
) -> tuple[int, bool, int, str]:
    """BFS every topic page under /guide/<slug>/ into outdir, harvesting paths from each page's TOC
    JSON; failures go to ``CRAWL_FAILURES``. Returns (saved, truncated, lost, platform)."""
    path_re = _topic_link_re(start_url, slug, platform) if platform else None

    def topic_key(u: str) -> str:
        return _topic_key(_page_id(u))

    seen_ids: set[str] = {"welcome", topic_key(start_url)}
    saved = 0
    failed: list[str] = []
    queue: deque[str] = deque([start_url])
    if _page_id(start_url) != "welcome":
        # The merge builds its outline and title from welcome's TOC; topics never link back.
        queue.appendleft(_welcome_url(start_url, slug, platform))
    watchdog = ProgressWatchdog(stall_after_s=cfg.CRAWL_STALL_AFTER_S, now=time.monotonic)
    cap = http.page_cap(_MAX_PAGES)
    progress = CrawlProgress("apple_help")
    while queue and saved < cap:
        progress.report(staged=saved, lost=len(failed))
        if watchdog.stalled():
            log.warning(
                "apple_help.stalled",
                saved=saved,
                idle_s=round(watchdog.idle_s()),
                queued=len(queue),
            )
            break
        url = queue.popleft()
        try:
            final_url, body = http.fetch_text(url)
        except Exception as exc:
            failed.append(url)
            log.warning("apple_help.fetch_error", url=url, error=str(exc))
            continue
        if path_re is None:
            landed = final_url if "/guide/" in urlparse(final_url).path else url
            platform = _parse_apple_url(landed)[1] or "mac"
            path_re = _topic_link_re(landed, slug, platform)
        # Mark the post-redirect identity seen too: a short-form URL lands on the
        # long form, and the long form is usually linked elsewhere as well.
        seen_ids.add(topic_key(final_url))
        name = f"{_page_id(final_url)}.html"
        if raw_io.find(outdir, name) is None:
            raw_io.write_page(outdir, name, body)
            saved += 1
            watchdog.progress()
        for rel in path_re.findall(body):
            nxt = urljoin(final_url, rel)
            tid = topic_key(nxt)
            if tid not in seen_ids:
                seen_ids.add(tid)
                queue.append(nxt)
        http.polite_sleep()
    if queue:
        log.warning("apple_help.capped", saved=saved, cap=cap, queued=len(queue))
    atomic_write_json(outdir / CRAWL_FAILURES, {"failed": failed})
    return saved, bool(queue), len(failed), platform or "mac"


def _page_id(url: str) -> str:
    """The URL's topic segment — the raw filename, which _apple_merge matches TOC
    anchors against, so it stays descriptive."""
    segs = [p for p in urlparse(url).path.split("/") if p]
    i = segs.index("guide") if "guide" in segs else -1
    return segs[i + 2] if i >= 0 and len(segs) > i + 2 else "welcome"


def _topic_key(segment: str) -> str:
    """A topic's identity under either link form: the opaque token when the segment
    carries one."""
    tail = segment.rsplit("-", 1)[-1]
    return tail if _TOPIC_TOKEN_RE.fullmatch(tail) else segment


def _recorded_failures(raw_dir: Path) -> set[str] | None:
    """Topic keys of the fetches the crawl recorded as failed; None when raw/ holds no
    readable record."""
    path = raw_dir / CRAWL_FAILURES
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        record = None
    urls = record.get("failed") if isinstance(record, dict) else None
    if not isinstance(urls, list) or not all(isinstance(u, str) for u in urls):
        log.warning("apple_help.failures_unreadable", path=str(path))
        return None
    return {_topic_key(_page_id(u)) for u in urls}


class AppleHelpPattern:
    name = "apple_help"
    single_fetch = False
    opt_in = False

    def match(self, url: str) -> bool:
        p = urlparse(url)
        host = p.netloc.lower()
        return (host == "support.apple.com" or host.endswith(".apple.com")) and "/guide/" in p.path

    def image_is_fixed(self, url: str) -> bool:
        """Whether the picture at ``url`` never changes, so one already held needs no re-check."""
        return _ID_IMAGE_RE.fullmatch(url) is not None

    def acquire(self, url: str, workdir: Path) -> AcquireResult:
        slug, platform = _parse_apple_url(url)
        raw_dir = workdir / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        pages, truncated, lost, platform = _crawl(url, slug, platform, raw_dir)
        log.info(
            "apple_help.acquire", slug=slug, platform=platform, pages=pages, truncated=truncated
        )
        return AcquireResult(
            raw_dir=raw_dir,
            kind="html",
            slug=slug,
            pages=pages,
            truncated=truncated,
            lost=lost,
        )

    def normalize(self, acq: AcquireResult, workdir: Path) -> Path:
        out_path = workdir / f"{acq.slug}.html"
        merged, dropped = build_merged_html(acq.raw_dir, acq.slug, title=acq.title)
        pages = raw_io.pages(acq.raw_dir, "*.html")
        topics = [p for p in pages if raw_io.logical_name(p) != "welcome.html"]
        if len(dropped) == len(topics):
            # The titled wrapper alone is non-empty, so staging would accept it and
            # clear the guide it replaces.
            raise InvalidInputError(
                f"{acq.slug}: the crawl captured no topic page — the guide's link shape "
                "changed, or every fetch failed. Nothing was staged."
            )
        saved = {_topic_key(raw_io.logical_stem(p)) for p in pages}
        unfetched = sorted(
            s
            for s in toc_topic_slugs(raw_io.find(acq.raw_dir, "welcome.html"), acq.slug)
            if _topic_key(s) not in saved
        )
        if unfetched:
            # The merge skips a TOC entry with no saved page, so a link shape the
            # crawl can't follow would otherwise shrink the guide silently.
            log.warning(
                "apple_help.toc_unfetched",
                slug=acq.slug,
                unfetched=len(unfetched),
                examples=unfetched[:5],
            )
        if dropped:
            # Counted by the crawl but absent from the merge, so `pages` alone
            # would describe topics the deliverable does not carry.
            log.warning(
                "apple_help.merge_dropped",
                slug=acq.slug,
                dropped=len(dropped),
                examples=dropped[:5],
            )
        lost = {_topic_key(s) for s in [*unfetched, *dropped]}
        failed = _recorded_failures(acq.raw_dir)
        if failed is None:
            # raw/ from before the crawl recorded its failures: the count handed in
            # is the only trace of them, so it can only be raised.
            acq.lost = max(acq.lost, len(lost))
        else:
            acq.lost = len(lost | (failed - saved))
        out_path.write_text(merged, encoding="utf-8")
        log.info("apple_help.normalize", slug=acq.slug, out=str(out_path), bytes=len(merged))
        return out_path
