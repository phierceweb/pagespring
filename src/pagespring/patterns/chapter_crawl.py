"""chapter_crawl: an opt-in crawl of a hand-built manual, the seed page and the pages it links
under its own folder, one hop. No URL matches it; ``ingest --chapters`` asks for it by name."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path
from urllib.parse import ParseResult, parse_qsl, urljoin, urlparse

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
_PRINTABLE_RE = re.compile(r"[\x21-\x7e]*")


def _scope(final: str) -> str:
    """The folder the seed sits in: its children when its path ends in ``/``, else its siblings."""
    p = urlparse(final)
    return f"{p.scheme}://{p.netloc}{p.path.rpartition('/')[0]}/"


def _plain(href: str) -> bool:
    """Whether ``href`` is one address however its page is decoded and its ends are trimmed."""
    return href.isascii() and _PRINTABLE_RE.fullmatch(href.strip()) is not None


def _chapters(html: str, final: str) -> list[str]:
    """The pages under the seed's scope that the seed links, in document order, without queries; where
    it links no page but itself, those it names as ``?page=``."""
    base = _scope(final)
    links: list[ParseResult] = []
    unread: str | None = None
    for a in parse_html(html).find_all("a", href=True):
        href = str(a["href"])
        try:
            link = urlparse(urljoin(final, href.strip()))._replace(fragment="")
        except ValueError:  # a malformed host
            continue
        url = link.geturl()
        if (
            link.scheme in ("http", "https")
            and _sitemap.under(url, base)
            and not _sitemap.is_error_page(url)
            and not _FILE_RE.search(link.path)
        ):
            links.append(link)
            if unread is None and "?" in href.partition("#")[0] and not _plain(href):
                unread = href
    pages = _sitemap.unique([final, *(link._replace(query="").geturl() for link in links)])
    # Not both: beside other pages, ``page`` can be a list's page number.
    if pages[1:]:
        return pages[1:]
    if unread is not None and any(_page_name(link.query) is not None for link in links):
        raise InvalidInputError(
            f"{final} links {unread!a}, which holds a space, a control character or a character "
            "outside ASCII — --chapters reads ?page= chapters only from links written without them"
        )
    return _named_by_query(links, urlparse(final))


def _page_name(query: str) -> str | None:
    """What a query that gives ``page`` once and nothing else calls the page."""
    # By default every byte that is not UTF-8 is read as one character, and two names as one.
    pairs = parse_qsl(query, keep_blank_values=True, errors="surrogateescape")
    return pairs[0][1] if [key for key, _ in pairs] == ["page"] else None


def _named_by_query(links: Sequence[ParseResult], seed: ParseResult) -> list[str]:
    """The pages that ``links`` to the seed's address name as ``?page=<name>`` alone, where they and
    the seed give two names. Any other parameter can be a view: a wiki's ``do``, a ``lang``."""
    own, *names = [_page_name(link.query) for link in [seed, *links]]
    if len({own, *names} - {None}) < 2:
        return []
    seen = {own}
    found: list[str] = []
    for link, name in zip(links, names, strict=True):
        if name not in seen:
            seen.add(name)
            found.append((link if name is not None else link._replace(query="")).geturl())
    return found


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


def _body(page: Tag) -> str:
    """What a page serves apart from its ``<head>``, which can name the address it was read at."""
    return str(page.find("body") or page)


def _extractor(pages: Sequence[tuple[str, str]]) -> _sitemap.Extract:
    """Main-content extraction for a manual's ``(url, html)`` pages, the seed first: a list that the
    staged seed and two chapters or more have is left to the seed."""
    (seed_url, seed_html), *chapters = pages
    opening = _readable.without_chrome(seed_html)
    links, texts = {_target(a, seed_url) for a in opening.select("a[href]")}, set(_texts(opening))
    opening_body = _body(opening)
    seed = _readable.extract_node(opening, seed_url)
    seed_fragment = str(seed) if seed is not None else None
    listed = {_target(a, seed_url) for a in seed.select("a[href]")} if seed else set()
    said = set(_texts(seed)) if seed else set()

    def main(page: Tag, page_url: str) -> Tag | None:
        # The section numbers of a long contents list can outweigh the chapter beside it. Searched
        # for only if ``main_content`` reads it: the search is slow on a page of unclosed items.
        aside = (el for el, _ in _lists(page, page_url, links, texts))
        return _readable.extract_node(page, page_url, aside)

    carried: Counter[tuple[tuple[str, ...], tuple[str, ...]]] = Counter()
    for url, html in chapters:
        if chapter := main(_readable.without_chrome(html), url):
            carried.update({found for _, found in _lists(chapter, url, listed, said)})

    def extract(html: str, page_url: str) -> str | None:
        page = _readable.without_chrome(html)
        if _body(page) == opening_body:  # by content, for a seed that has two addresses
            return seed_fragment
        node = main(page, page_url)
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
        body = http.fetch_body(url)
        final, home = body.final_url, body.text()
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
