"""openstax: OpenStax books walked Prev to the first page, then Next to the end: each page's
``<main class="page-content">`` minus chrome, and an ``<h1>`` per chapter from the book tree."""

from __future__ import annotations

import html as _html
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag
from pw_foundation.exceptions import PreconditionError
from pw_foundation.log import get_logger
from pw_foundation.utils.io import atomic_write_json

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.liveness import CrawlProgress
from pagespring.patterns._openstax_toc import TREE_NAME, book_tree, raw_headings
from pagespring.patterns._raw_ledger import Fetched, Ledger, read_ledger, write_ledger
from pagespring.patterns._site import flatten_responsive_images
from pagespring.patterns._soup import parse_html

log = get_logger(__name__)

_MAX = 1500  # page cap — the largest OpenStax books run a few hundred pages
_WALK_GUARD = 1500  # Prev links followed back to the first page
_TITLE_SUFFIX = " | OpenStax"
# The id is the SHA-1 of the original picture's bytes; the release number before it is not part of it.
_IMAGE_RE = re.compile(r"https://openstax\.org/(?:[^?#]*/)?resources/([0-9A-Fa-f]{40})")


def _slug(url: str) -> str:
    """Book slug from ``…/books/<slug>[/pages/<page>]`` — the output dir name."""
    parts = [p for p in urlparse(url).path.split("/") if p]
    if "books" in parts:
        i = parts.index("books")
        if i + 1 < len(parts):
            return parts[i + 1]
    return parts[-1] if parts else "openstax"


def _seed(url: str, origin: str) -> str:
    """Where to start the Prev-walk: the URL itself if it names a page, else the
    book's conventional first page (``preface``)."""
    if "/pages/" in urlparse(url).path:
        return url
    return f"{origin}/books/{_slug(url)}/pages/preface"


def _nav_href(soup: BeautifulSoup, label: str) -> str | None:
    """The href of the Prev/Next anchor identified by its stable ``aria-label``."""
    a = soup.find("a", attrs={"aria-label": label})
    if not isinstance(a, Tag):
        return None
    href = a.get("href")
    return href if isinstance(href, str) and href else None


def _book_title(soup: BeautifulSoup) -> str | None:
    """Title from the page ``<title>`` ("<page> - <book> | OpenStax"), since a slug can drop words."""
    t = soup.find("title")
    if not isinstance(t, Tag):
        return None
    text = t.get_text(strip=True)
    if text.endswith(_TITLE_SUFFIX):
        text = text[: -len(_TITLE_SUFFIX)].strip()
    if " - " in text:
        text = text.rsplit(" - ", 1)[-1].strip()
    return text or None


def _extract(soup: BeautifulSoup, page_url: str) -> str | None:
    """One page's book content as a clean HTML fragment (absolute asset URLs),
    or None when the content container is absent (a non-content shell)."""
    main = soup.find("main", class_="page-content")
    if not isinstance(main, Tag):
        return None
    node = main.find(None, attrs={"data-type": "page"}) or main.find(id="main-content")
    if not isinstance(node, Tag):
        node = main
    for junk in node.find_all(["script", "style"]):
        junk.decompose()
    for frame in node.find_all("iframe"):
        frame.clear()
    flatten_responsive_images(node)
    for img in node.find_all("img"):
        src = img.get("src")
        if isinstance(src, str) and src:
            img["src"] = urljoin(page_url, src)
    for a in node.find_all("a"):
        href = a.get("href")
        if isinstance(href, str) and href:
            a["href"] = urljoin(page_url, href)
    inner = node.decode_contents().strip()
    return inner or None


def _staged(source: str, content: str) -> str:
    return f"<!-- source: {source} -->\n<section>\n{content}\n</section>\n"


def _replay(acq: AcquireResult, ledger: Ledger) -> list[str]:
    """The ledger's pages extracted in chain order, setting ``acq.pages`` and ``acq.lost``.

    Raises:
        PreconditionError: the ledger was written by another crawler.
    """
    if ledger.strategy != OpenStaxPattern.name:
        raise PreconditionError(f"{acq.raw_dir} was crawled by {ledger.strategy!r}, not openstax")
    parts: list[str] = []
    lost = ledger.fetch_lost
    for page in ledger.pages:
        path = raw_io.find(acq.raw_dir, page.file)
        content = _extract(parse_html(raw_io.read_page(path)), page.url) if path else None
        if content is None:
            lost += 1
            continue
        # As a fragment written to raw/ and read back came out.
        parts.append(_staged(page.url, content).replace("\r\n", "\n").replace("\r", "\n"))
    acq.pages, acq.lost = len(parts), lost
    return parts


def _walk_to_first(seed: str) -> tuple[str, str, str]:
    """Follow Prev links from ``seed`` to the book's first page and return its ``(url, final,
    html)``, bounded by ``_WALK_GUARD`` and cycle-guarded."""
    url = seed
    seen: set[str] = set()
    final, html = http.fetch_text(url)
    for _ in range(_WALK_GUARD):
        seen.add(url)
        prev = _nav_href(parse_html(html), "Previous Page")
        if not prev:
            break
        nxt = urljoin(url, prev)
        if nxt in seen:
            break
        url = nxt
        http.polite_sleep()
        final, html = http.fetch_text(url)
    return url, final, html


class OpenStaxPattern:
    name = "openstax"
    single_fetch = False
    opt_in = False

    def match(self, url: str) -> bool:
        p = urlparse(url)
        return p.netloc.lower() == "openstax.org" and p.path.startswith("/books/")

    def image_id(self, url: str) -> str | None:
        """The id naming the picture at ``url`` across OpenStax releases, as its held file is named."""
        named = _IMAGE_RE.fullmatch(url)
        return named[1].lower() if named else None

    def acquire(self, url: str, workdir: Path) -> AcquireResult:
        p = urlparse(url)
        origin = f"{p.scheme}://{p.netloc}"
        slug = _slug(url)

        first_url, final, html = _walk_to_first(_seed(url, origin))

        raw_dir = workdir / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)

        cur: str | None = first_url
        visited: set[str] = set()
        saved = 0
        lost = 0
        i = 0
        truncated = False
        cap = http.page_cap(_MAX)
        progress = CrawlProgress("openstax")
        book_title: str | None = None
        tree: dict[str, object] | None = None
        ledger = Ledger(strategy=self.name)
        while cur is not None:
            progress.report(staged=saved, lost=lost)
            if cur in visited:
                break  # cycle guard
            if i >= cap:
                truncated = True
                break
            visited.add(cur)
            if i > 0:  # the first page's html is already in hand from the Prev-walk
                try:
                    final, html = http.fetch_text(cur)
                except Exception as exc:
                    # The chain is the only way forward, so a dead link strands
                    # every page after it — partial, not merely one page lost.
                    truncated = True
                    log.warning("openstax.fetch_error", url=cur, error=str(exc))
                    break
            soup = parse_html(html)
            if i == 0:
                book_title = _book_title(soup)
            if tree is None:
                tree = book_tree(html)
            name = f"{i:04d}.html"
            raw_io.write_page(raw_dir, name, html)
            ledger.pages.append(Fetched(name, cur, final))
            if _extract(soup, cur):
                saved += 1
            else:
                lost += 1
                log.warning("openstax.no_content", url=cur)
            i += 1
            nxt = _nav_href(soup, "Next Page")
            if nxt is None:
                break
            cur = urljoin(cur, nxt)
            http.polite_sleep()

        write_ledger(raw_dir, ledger)
        if truncated:
            log.warning("openstax.capped", saved=saved, cap=cap)
        if tree is None:
            log.warning("openstax.book_tree_missing", url=url)
        else:
            atomic_write_json(raw_dir / TREE_NAME, tree)
        log.info(
            "openstax.acquire",
            url=url,
            slug=slug,
            pages=saved,
            title=book_title,
            truncated=truncated,
            lost=lost,
        )
        return AcquireResult(
            raw_dir=raw_dir,
            kind="html",
            slug=slug,
            pages=saved,
            title=book_title,
            truncated=truncated,
            lost=lost,
        )

    def normalize(self, acq: AcquireResult, workdir: Path) -> Path:
        title = acq.title or acq.slug.replace("-", " ").title()
        ledger = read_ledger(acq.raw_dir)
        if ledger is None:
            parts = [raw_io.read_page(p) for p in raw_io.pages(acq.raw_dir, "*.html")]
        else:
            parts = _replay(acq, ledger)
        headings = raw_headings(acq.raw_dir, parts)
        body = list(parts)
        for index, heading in reversed(headings):
            body.insert(index, f"<h1>{_html.escape(heading)}</h1>")
        doc = (
            '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            f"<title>{_html.escape(title)}</title></head>\n<body>\n"
            f"<h1>{_html.escape(title)}</h1>\n" + "\n".join(body) + "\n</body></html>\n"
        )
        out = workdir / f"{acq.slug}.html"
        out.write_text(doc, encoding="utf-8")
        log.info(
            "openstax.normalize",
            slug=acq.slug,
            out=str(out),
            pages=len(parts),
            headings=len(headings),
        )
        return out
