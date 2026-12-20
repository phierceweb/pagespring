"""chapter_crawl: an opt-in crawl of a hand-built manual, the seed page and the pages it links
under its own folder, one hop. No URL matches it; ``ingest --chapters`` asks for it by name."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path
from urllib.parse import urljoin, urlparse

from bs4.element import Tag
from pw_foundation.exceptions import InvalidInputError
from pw_foundation.log import get_logger

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.patterns import _readable, _sitemap
from pagespring.patterns._raw_ledger import read_ledger
from pagespring.patterns._site import page_title
from pagespring.patterns._soup import parse_html

log = get_logger(__name__)

_MAX_PAGES = 2000
# Not every dotted name: a page can be called "Vue.js" or "v2.1".
_FILE_RE = re.compile(
    r"\.(?:pdf|epub|zip|gz|tgz|bz2|xz|7z|rar|dmg|pkg|exe|msi|deb|rpm|iso|docx?|xlsx?|pptx?|csv"
    r"|json|xml|ya?ml|txt|md|css|png|jpe?g|gif|svg|webp|ico|bmp|tiff?|mp3|wav|aiff?|flac|ogg|m4a"
    r"|mid|mp4|m4v|mov|webm|avi)$",
    re.I,
)
_CONTENTS_LINK_PCT = 90


def _scope(final: str) -> str:
    """The folder the seed sits in: its children when its path ends in ``/``, else its siblings."""
    p = urlparse(final)
    return f"{p.scheme}://{p.netloc}{p.path.rpartition('/')[0]}/"


def _chapters(html: str, final: str) -> list[str]:
    """The pages under the seed's scope that the seed links, in document order."""
    base = _scope(final)
    found: list[str] = []
    for a in parse_html(html).find_all("a", href=True):
        try:
            link = urlparse(urljoin(final, str(a["href"]).strip()))
        except ValueError:  # a malformed host
            continue
        url = link._replace(query="", fragment="").geturl()
        if (
            link.scheme in ("http", "https")
            and _sitemap.under(url, base)
            and _sitemap.page_key(url) != _sitemap.page_key(final)
            and not _sitemap.is_error_page(url)
            and not _FILE_RE.search(link.path)
        ):
            found.append(url)
    return _sitemap.unique(found)


def _target(a: Tag, page_url: str) -> str:
    href = str(a["href"]).strip()
    try:
        return urljoin(page_url, href)
    except ValueError:  # a malformed host
        return href


def _ink(text: str) -> int:
    return len("".join(text.split()))


def _texts(node: Tag) -> tuple[str, ...]:
    return tuple(" ".join(s.split()) for s in node.strings if s.strip())


def _lists(
    node: Tag, page_url: str, listed: set[str], said: set[str]
) -> Iterator[tuple[Tag, tuple[tuple[str, ...], tuple[str, ...]]]]:
    """Each block of two or more links, nearly all its text theirs, whose links are all ``listed``
    and texts all ``said``, with both; a block inside one just removed is passed over."""
    anchors = node.select("a[href]")
    target = {id(a): _target(a, page_url) for a in anchors}
    # Once for the page: unclosed items nest, so a link is in as many blocks as there are items.
    ink = {id(a): _ink(a.get_text()) for a in anchors if a.find_parent("a") is None}
    for el in node.find_all(True):
        if el.decomposed:
            continue
        links = el.select("a[href]")
        if len(links) < 2:
            continue
        linked = sum(ink.get(id(a), 0) for a in links)
        if not linked or 100 * linked < _CONTENTS_LINK_PCT * _ink(el.get_text()):
            continue
        targets, texts = tuple(target[id(a)] for a in links), _texts(el)
        if listed.issuperset(targets) and said.issuperset(texts):
            yield el, (targets, texts)


def _extractor(pages: Sequence[tuple[str, str]]) -> _sitemap.Extract:
    """Main-content extraction for a manual's ``(url, html)`` pages, the seed first: a list that the
    staged seed and two chapters or more have is left to the seed."""
    (seed_url, seed_html), *chapters = pages
    opening = _readable.without_chrome(seed_html)
    links, texts = {_target(a, seed_url) for a in opening.select("a[href]")}, set(_texts(opening))
    seed = _readable.extract_node(opening, seed_url)
    listed = {_target(a, seed_url) for a in seed.select("a[href]")} if seed else set()
    said = set(_texts(seed)) if seed else set()

    def main(html: str, page_url: str) -> Tag | None:
        page = _readable.without_chrome(html)
        # The section numbers of a long contents list can outweigh the chapter beside it. Searched
        # for only if ``main_content`` reads it: the search is slow on a page of unclosed items.
        aside = (el for el, _ in _lists(page, page_url, links, texts))
        return _readable.extract_node(page, page_url, aside)

    carried: Counter[tuple[tuple[str, ...], tuple[str, ...]]] = Counter()
    for url, html in chapters:
        if chapter := main(html, url):
            carried.update({found for _, found in _lists(chapter, url, listed, said)})

    def extract(html: str, page_url: str) -> str | None:
        if html == seed_html:  # by content, for a seed that has two addresses
            return _readable.extract_main(html, page_url)
        node = main(html, page_url)
        if node is None:
            return None
        for el, found in _lists(node, page_url, listed, said):
            if carried[found] > 1:
                el.decompose()
        return str(node) if node.get_text(strip=True) else None

    return extract


def _fragments(acq: AcquireResult) -> list[str]:
    """``acq``'s pages extracted against each other; the crawl keeps the seed first."""
    extract: _sitemap.Extract = _readable.extract_main
    ledger = read_ledger(acq.raw_dir)
    if ledger is not None:
        kept = [(page.final, raw_io.find(acq.raw_dir, page.file)) for page in ledger.pages]
        if kept and kept[0][1] is not None:
            extract = _extractor([(url, raw_io.read_page(f)) for url, f in kept if f is not None])
    return _sitemap.staged_fragments(acq, {"chapter_crawl": extract})


class ChapterCrawlPattern:
    name = "chapter_crawl"
    single_fetch = False
    opt_in = True

    def match(self, url: str) -> bool:
        return False

    def acquire(self, url: str, workdir: Path) -> AcquireResult:
        if urlparse(url).scheme not in ("http", "https"):
            raise InvalidInputError(f"--chapters reads an http(s) page, not {url!r}")
        final, home = http.fetch_text(url)
        base = _scope(final)
        chapters = _chapters(home, final)
        if not chapters:
            raise InvalidInputError(
                f"{final} links no page under {base} — --chapters reads a manual whose opening "
                "page links its chapters there"
            )
        pages = [final, *chapters]
        cap = http.page_cap(_MAX_PAGES)
        truncated = len(pages) > cap
        if truncated:
            log.warning("chapter_crawl.capped", found=len(pages), cap=cap)
            pages = pages[:cap]

        raw = workdir / "raw"
        crawl = _sitemap.crawl(
            pages,
            raw,
            extract=_readable.extract_main,
            in_scope=lambda u: _sitemap.under(u, base),
            event="chapter_crawl",
            held={final: home},
        )
        staged = AcquireResult(raw_dir=raw, kind="html", slug="")
        if not _fragments(staged):
            raise InvalidInputError(
                f"none of the {len(pages)} pages read from {final} has readable content"
            )
        slug = _sitemap.slug_from_url(_sitemap.directory(final))
        log.info(
            "chapter_crawl.acquire",
            seed=final,
            base=base,
            pages=staged.pages,
            lost=staged.lost,
            slug=slug,
            truncated=truncated or crawl.stalled,
        )
        return AcquireResult(
            raw_dir=raw,
            kind="html",
            slug=slug,
            pages=staged.pages,
            title=" ".join((page_title(home) or "").split()) or None,
            truncated=truncated or crawl.stalled,
            lost=staged.lost,
        )

    def normalize(self, acq: AcquireResult, workdir: Path) -> Path:
        fragments = _fragments(acq)
        out = _sitemap.write_document(workdir, acq, fragments)
        log.info("chapter_crawl.normalize", slug=acq.slug, out=str(out), pages=len(fragments))
        return out
