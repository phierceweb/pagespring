"""Sitemap reading, URL scope and the page fetch loop, shared by the sitemap-driven crawls and
``chapter_crawl``; an index is expanded into its children, and its page order is kept."""

from __future__ import annotations

import html
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse

from bs4.element import Tag
from pw_foundation.exceptions import InvalidInputError, PreconditionError
from pw_foundation.log import get_logger
from pw_foundation.utils.hashing import content_hash

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.config import cfg
from pagespring.liveness import CrawlProgress, ProgressWatchdog
from pagespring.patterns._raw_ledger import Fetched, Ledger, read_ledger, write_ledger
from pagespring.patterns._site import names_a_file, raw_stem, slug_from_host
from pagespring.patterns._soup import parse_html

log = get_logger(__name__)

_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
_ERROR_PAGES = {"404", "404.html"}


def read_locs(url: str) -> tuple[str, list[str], bool]:
    """(final URL, page URLs in order, whether a child sitemap was unreadable); an unreadable child
    loses its whole block, so the caller must report the crawl truncated.

    Raises:
        InvalidInputError: ``url`` does not serve a sitemap.
    """
    final, body = http.fetch_text(url)
    root = _parse(final, body)
    if root.tag != f"{_NS}sitemapindex":
        return final, _locs(root, "url"), False
    locs: list[str] = []
    failed = False
    for child_url in _locs(root, "sitemap"):
        http.polite_sleep()
        try:
            child_final, child = http.fetch_text(child_url)
            locs.extend(_locs(_parse(child_final, child), "url"))
        except Exception as exc:
            failed = True
            log.warning("sitemap.child_error", url=child_url, error=str(exc))
    return final, locs, failed


def _parse(url: str, body: str) -> ET.Element:
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise InvalidInputError(f"{url} is not a sitemap") from exc
    if root.tag not in (f"{_NS}urlset", f"{_NS}sitemapindex"):
        raise InvalidInputError(f"{url} is not a sitemap (root element {root.tag})")
    return root


def _locs(root: ET.Element, entry: str) -> list[str]:
    """The ``<loc>`` of each ``<url>``/``<sitemap>`` entry — never an alternate's href."""
    out: list[str] = []
    for el in root.iter(f"{_NS}{entry}"):
        loc = el.find(f"{_NS}loc")
        if loc is not None and loc.text and loc.text.strip():
            out.append(loc.text.strip())
    return out


def sitemap_link(page: str, page_url: str) -> str | None:
    """The sitemap a page declares with ``<link rel="sitemap">``, absolute, or None."""
    link = parse_html(page).find("link", rel="sitemap")
    href = link.get("href") if isinstance(link, Tag) else None
    return urljoin(page_url, href) if isinstance(href, str) and href.strip() else None


def under(url: str, base: str) -> bool:
    """``url`` is ``base`` or below it: a path-segment prefix on the same host."""
    u, b = urlparse(url), urlparse(base)
    if u.netloc.lower() != b.netloc.lower():
        return False
    path = u.path if u.path.endswith("/") else f"{u.path}/"
    prefix = b.path if b.path.endswith("/") else f"{b.path}/"
    return path.startswith(prefix)


def directory(url: str) -> str:
    """``url``'s directory, with a trailing slash; a trailing file name is dropped."""
    p = urlparse(url)
    segs = [s for s in p.path.split("/") if s]
    if segs and names_a_file(segs[-1]):
        segs.pop()
    return f"{p.scheme}://{p.netloc}/" + "".join(f"{s}/" for s in segs)


def slug_from_url(base: str) -> str:
    """A slug naming the host and each segment of ``base``'s path."""
    p = urlparse(base)
    return "-".join([slug_from_host(p.netloc), *(s for s in p.path.split("/") if s)])


def page_key(url: str) -> tuple[str, str]:
    """Identity of a page URL: a trailing slash, query or fragment names the same page."""
    p = urlparse(url)
    return p.netloc.lower(), p.path.rstrip("/")


def unique(urls: list[str]) -> list[str]:
    """``urls`` without repeats of the same page, first occurrence kept."""
    seen: set[tuple[str, str]] = set()
    out: list[str] = []
    for url in urls:
        key = page_key(url)
        if key not in seen:
            seen.add(key)
            out.append(url)
    return out


def is_error_page(url: str) -> bool:
    """A generator's not-found page, which some sitemaps list like any other."""
    return urlparse(url).path.rstrip("/").rsplit("/", 1)[-1].lower() in _ERROR_PAGES


@dataclass
class Crawl:
    """What ``crawl`` staged, lost, and whether it stopped for lack of progress."""

    saved: int = 0
    lost: int = 0
    stalled: bool = False
    first_page: str | None = None  # the first staged page's HTML, for site metadata


def crawl(
    urls: list[str],
    raw_dir: Path,
    *,
    extract: Callable[[str, str], str | None],
    in_scope: Callable[[str], bool],
    belongs: Callable[[str], bool] | None = None,
    event: str,
    held: Mapping[str, str] | None = None,
) -> Crawl:
    """Fetch ``urls`` in order (``held`` ones are in hand), keeping each in-scope page in ``raw/``
    under ``event``'s ledger; errors and empty pages are lost, redirects off scope are skipped."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    result = Crawl()
    ledger = Ledger(strategy=event)
    hashes: set[str] = set()
    watchdog = ProgressWatchdog(stall_after_s=cfg.CRAWL_STALL_AFTER_S, now=time.monotonic)
    progress = CrawlProgress(event)
    for i, url in enumerate(urls):
        progress.report(staged=result.saved, lost=result.lost)
        if watchdog.stalled():
            log.warning(
                f"{event}.stalled",
                saved=result.saved,
                idle_s=round(watchdog.idle_s()),
                queued=len(urls) - i,
            )
            result.stalled = True
            break
        try:
            if held is not None and url in held:
                final, body = url, held[url]
            else:
                http.polite_sleep()
                final, body = http.fetch_text(url)
        except Exception as exc:
            result.lost += 1
            ledger.fetch_lost += 1
            log.warning(f"{event}.fetch_error", url=url, error=str(exc))
            continue
        if not in_scope(final):
            log.info(f"{event}.left_scope", url=url, final=final)
            continue
        if belongs is not None and not belongs(body):
            log.info(f"{event}.foreign_page", url=final)
            continue
        name = f"{len(ledger.pages):04d}-{raw_stem(urlparse(final).path)}.html"
        raw_io.write_page(raw_dir, name, body)
        ledger.pages.append(Fetched(name, url, final))
        fragment = extract(body, final)
        if fragment is None:
            result.lost += 1
            log.warning(f"{event}.no_content", url=final)
            continue
        digest = content_hash(fragment)
        if digest in hashes:
            continue
        hashes.add(digest)
        if result.first_page is None:
            result.first_page = body
        result.saved += 1
        watchdog.progress()
    write_ledger(raw_dir, ledger)
    return result


@dataclass
class Assembled:
    fragments: list[str]
    lost: int


def assemble(
    raw_dir: Path, ledger: Ledger, *, extract: Callable[[str, str], str | None]
) -> Assembled:
    """The ledger's pages extracted in order and wrapped as ``crawl`` once staged them; an empty
    page counts as lost and a repeat is dropped."""
    fragments: list[str] = []
    lost = ledger.fetch_lost
    hashes: set[str] = set()
    for page in ledger.pages:
        path = raw_io.find(raw_dir, page.file)
        fragment = extract(raw_io.read_page(path), page.final) if path is not None else None
        if fragment is None:
            lost += 1
            continue
        digest = content_hash(fragment)
        if digest in hashes:
            continue
        hashes.add(digest)
        wrapped = f"<!-- source: {page.final} -->\n<section>\n{fragment}\n</section>\n"
        # As a fragment written to raw/ and read back with read_text came out.
        fragments.append(wrapped.replace("\r\n", "\n").replace("\r", "\n"))
    return Assembled(fragments, lost)


Extract = Callable[[str, str], str | None]


def staged_fragments(acq: AcquireResult, extractors: dict[str, Extract]) -> list[str]:
    """The fragments ``acq.raw_dir`` yields: a ledgered raw re-extracted by its strategy's entry in
    ``extractors``, setting ``acq.pages`` and ``acq.lost``; a raw without one, as kept.

    Raises:
        PreconditionError: the ledger names a strategy ``extractors`` lacks.
    """
    ledger = read_ledger(acq.raw_dir)
    if ledger is None:
        return [raw_io.read_page(f) for f in raw_io.pages(acq.raw_dir, "*.html")]
    if ledger.strategy not in extractors:
        raise PreconditionError(
            f"{acq.raw_dir} was crawled by {ledger.strategy!r}, which this pattern cannot replay"
        )
    assembled = assemble(acq.raw_dir, ledger, extract=extractors[ledger.strategy])
    acq.pages, acq.lost = len(assembled.fragments), assembled.lost
    return assembled.fragments


def write_document(workdir: Path, acq: AcquireResult, fragments: list[str]) -> Path:
    """``fragments`` as one HTML page under ``acq``'s title, at ``<slug>.html``."""
    out = workdir / f"{acq.slug}.html"
    if not fragments:
        # Zero bytes trips EmptyOutputError before staging clears a prior deliverable.
        out.write_text("", encoding="utf-8")
        return out
    title = html.escape(acq.title or acq.slug)
    out.write_text(
        "<!DOCTYPE html>\n"
        f'<html lang="en"><head><meta charset="utf-8"><title>{title}</title></head>\n'
        "<body>\n" + "\n".join(fragments) + "\n</body>\n</html>\n",
        encoding="utf-8",
    )
    return out
