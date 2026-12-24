"""Hugo for docs_probe: the site-root sitemap's pages (found by walking up) under the seed's
directory, in theme-sidebar order, capped after ordering; print and covered list pages dropped."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

from pw_foundation.exceptions import ClientError, InvalidInputError
from pw_foundation.log import get_logger
from pw_foundation.utils.hashing import content_hash

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.liveness import CrawlProgress
from pagespring.patterns._hugo_page import (
    extract,
    is_empty,
    is_search_page,
    is_whole_section_view,
    listed_pages,
    sidebar,
)
from pagespring.patterns._nav_order import page_key, reading_order
from pagespring.patterns._site import names_a_file, raw_stem
from pagespring.patterns._soup import parse_html

log = get_logger(__name__)

_MAX_PAGES = 6000
_SIDEBAR_PROBES = 5
_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
_LOC = f"{_NS}loc"
_SITEMAP_EL = f"{_NS}sitemap"
# Docsy writes the page kind on <body> as td-<kind>.
_DOCSY_KINDS = frozenset({"td-home", "td-section", "td-page", "td-taxonomy", "td-term"})
# The print view, and the taxonomy list pages Hugo auto-generates: those index the
# manual rather than belonging to it, and their shell duplicates the home page.
_GENERATED_SEGS = ("print", "categories", "tags")


def is_docsy(html: str) -> bool:
    """Docsy's page shell: a ``td-<kind>`` body class around its ``td-main`` layout.

    A Docsy page may carry no generator tag; this tell routes it here all the same."""
    soup = parse_html(html)
    body = soup.body
    if body is None or not _DOCSY_KINDS.intersection(body.get_attribute_list("class")):
        return False
    return soup.select_one(".td-main") is not None


def _is_content_page(url: str, base: str, roots: set[str]) -> bool:
    """True when ``url`` is a real topic under ``base`` — not a print or taxonomy
    page directly under one of the site ``roots``."""
    if url != base and not url.startswith(base + "/"):
        return False
    generated = [f"{root}/{seg}" for root in roots for seg in _GENERATED_SEGS]
    return not any(url == g or url.startswith(g + "/") for g in generated)


def _base_dir(url: str) -> str:
    """``url`` with any trailing file component dropped, no trailing slash."""
    p = urlparse(url)
    segs = [s for s in p.path.split("/") if s]
    if segs and names_a_file(segs[-1]):
        segs.pop()
    return f"{p.scheme}://{p.netloc}" + ("/" + "/".join(segs) if segs else "")


def _find_sitemap(base_dir: str) -> tuple[str, str]:
    """Walk up from ``base_dir`` to the first path serving a sitemap."""
    p = urlparse(base_dir)
    origin = f"{p.scheme}://{p.netloc}"
    segs = [s for s in p.path.split("/") if s]
    while True:
        url = "/".join([origin, *segs, "sitemap.xml"])
        try:
            _final, body = http.fetch_text(url)
        except Exception:
            body = None
        if body is not None and ("<urlset" in body or "<sitemapindex" in body):
            return url, body
        if not segs:
            raise InvalidInputError(
                f"no sitemap.xml found at or above {base_dir} — Hugo publishes one at its "
                "site root; the source may not be Hugo-built."
            )
        segs.pop()


def _page_locs(sitemap_url: str, sitemap: str) -> tuple[list[str], set[str], bool]:
    """Page URLs, site roots and whether a child sitemap was unreadable: an index's children are
    per-language sitemaps, and a lost one can only show as ``truncated``."""
    try:
        root = ET.fromstring(sitemap)
    except ET.ParseError as exc:
        raise InvalidInputError(f"{sitemap_url} is not a valid sitemap") from exc
    roots = {sitemap_url.rsplit("/", 1)[0]}
    if root.find(_SITEMAP_EL) is None:
        return [el.text.strip() for el in root.iter(_LOC) if el.text], roots, False

    locs: list[str] = []
    child_failed = False
    for child in root.iter(_SITEMAP_EL):
        el = child.find(_LOC)
        if el is None or not el.text:
            continue
        child_url = el.text.strip()
        try:
            _f, body = http.fetch_text(child_url)
            locs.extend(x.text.strip() for x in ET.fromstring(body).iter(_LOC) if x.text)
            roots.add(child_url.rsplit("/", 1)[0])
        except (OSError, ET.ParseError, ClientError) as exc:
            child_failed = True
            log.warning("hugo.child_sitemap_error", url=child_url, error=str(exc))
        http.polite_sleep()
    return locs, roots, child_failed


def _fullest_sidebar(
    urls: list[str], keys: set[str], fetched: dict[str, tuple[str, str]]
) -> list[str]:
    """The sidebar on ``urls`` that lists the most of ``keys``; each page fetched is
    kept in ``fetched`` for the crawl."""
    best: list[str] = []
    for url in urls:
        if page_key(url) in fetched:
            continue
        try:
            final, body = http.fetch_text(url)
        except Exception as exc:
            log.warning("hugo.sidebar_probe_error", url=url, error=str(exc))
            continue
        finally:
            http.polite_sleep()
        fetched[page_key(url)] = (final, body)
        nav = sidebar(parse_html(body), final)
        if len(keys.intersection(nav)) > len(keys.intersection(best)):
            best = nav
    return best


def acquire(base_url: str, workdir: Path, *, slug: str, title: str | None) -> AcquireResult:
    base = _base_dir(base_url)
    sitemap_url, sitemap = _find_sitemap(base)
    locs, roots, child_failed = _page_locs(sitemap_url, sitemap)

    unique: dict[str, str] = {}
    for url in locs:
        if _is_content_page(url, base, roots | {base}):
            unique.setdefault(page_key(url), url)
    pages = list(unique.values())
    cap = http.page_cap(_MAX_PAGES)
    truncated = child_failed or len(pages) > cap
    fetched: dict[str, tuple[str, str]] = {}
    if len(pages) > cap:
        log.warning("hugo.capped", found=len(pages), cap=cap)
        probes = [base_url, *pages[:_SIDEBAR_PROBES]]
        pages = reading_order(pages, _fullest_sidebar(probes, set(unique), fetched))[:cap]
    keys = {page_key(u) for u in pages}

    raw_dir = workdir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    staged: dict[str, Path] = {}
    digests: set[str] = set()
    have: set[str] = set()
    listings: dict[str, set[str]] = {}
    order: list[str] = []
    listed = 0
    lost = 0
    progress = CrawlProgress("hugo")
    for i, page in enumerate(pages):
        progress.report(staged=len(digests), lost=lost)
        prefetched = fetched.pop(page_key(page), None)
        try:
            final, body = prefetched or http.fetch_text(page)
        except Exception as exc:
            lost += 1
            log.warning("hugo.fetch_error", url=page, error=str(exc))
            continue
        finally:
            http.polite_sleep()
        soup = parse_html(body)
        if is_whole_section_view(soup):
            log.info("hugo.whole_section_view", url=page)
            continue
        # Read before extract, which strips a sidebar nested in the container.
        nav = sidebar(soup, final)
        if (hits := len(keys.intersection(nav))) > listed:
            order, listed = nav, hits
        fragment = extract(soup, final)
        if fragment is None:
            lost += 1
            log.warning("hugo.no_main", url=page)
            continue
        if is_empty(fragment):
            log.info("hugo.empty_page", url=page)
            continue
        if is_search_page(fragment):
            log.info("hugo.search_page", url=page)
            continue
        # A sitemap entry that redirects to another page is that page again.
        digest = content_hash(fragment)
        have.update((page_key(page), page_key(final)))
        if digest in digests:
            log.info("hugo.duplicate_page", url=page)
            continue
        digests.add(digest)
        staged[page] = raw_io.write_page(
            raw_dir,
            f"crawl-{i:04d}.html",
            f"<!-- source: {page} -->\n<section>\n{fragment}\n</section>\n",
        )
        if entries := listed_pages(fragment, final):
            listings[page] = entries

    for page, entries in listings.items():
        if entries <= have:
            log.info("hugo.list_page", url=page, entries=len(entries))
            staged.pop(page).unlink()

    for n, page in enumerate(reading_order(list(staged), order)):
        stem = raw_stem(urlparse(page).path.removesuffix(".html"))
        crawled = staged[page]
        compressed = crawled.name.removeprefix(raw_io.logical_name(crawled))
        crawled.rename(raw_dir / f"{n:04d}-{stem}.html{compressed}")

    log.info(
        "hugo.acquire",
        base=base,
        sitemap=sitemap_url,
        pages=len(staged),
        sidebar_pages=listed,
        slug=slug,
        truncated=truncated,
    )
    return AcquireResult(
        raw_dir=raw_dir,
        kind="html",
        slug=slug,
        pages=len(staged),
        title=title,
        truncated=truncated,
        lost=lost,
    )
