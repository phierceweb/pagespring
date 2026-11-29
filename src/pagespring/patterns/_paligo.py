"""Paligo for docs_probe: the reader lands on a portal shell with no generator meta or content, so
tells identify it; the anchor-level search corpus ``js/fuzzydata.js`` dedupes to the page set."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from bs4.element import Tag
from pw_foundation.exceptions import InvalidInputError
from pw_foundation.log import get_logger

from pagespring import http
from pagespring.base import AcquireResult
from pagespring.patterns._site import (
    absolutize_refs,
    flatten_responsive_images,
    names_a_file,
    strip_scripts,
)
from pagespring.patterns._soup import parse_html

log = get_logger(__name__)

_MAX_PAGES = 5000
# An empty search shell sits beside the content article under the same tag;
# picking the wrong one yields a silently empty corpus.
_CONTENT_CSS = "article.topic.content-container"
_PORTAL_TELLS = ("portal-single-publication", "html5.fuse.search.js", "fuzzydata")
_LOCALE_LINK_RE = re.compile(r'href="([a-z]{2}(?:-[A-Za-z]{2})?)/[^"/]+\.html"')
_URL_RE = re.compile(r'"url"\s*:\s*"([^"]+)"')
_ADMONITION_CSS = "div.note, div.tip, div.caution, div.warning, div.important"
_HEADING_RE = re.compile(r"^h[1-6]$")
_TABLE_PARTS = frozenset(
    {"caption", "colgroup", "col", "thead", "tbody", "tfoot", "tr", "td", "th"}
)


def is_paligo(html: str) -> bool:
    """True for a Paligo topic (generator meta) or its portal shell (tells)."""
    if re.search(r'name="generator"\s+content="paligo"', html, re.I):
        return True
    return sum(tell in html for tell in _PORTAL_TELLS) >= 2


def publication_base(url: str, html: str) -> str:
    """The directory holding the topics and ``js/fuzzydata.js``: a topic URL sits in it; a portal's
    is whatever locale dir it links into, not always ``en``."""
    p = urlparse(url.split("?", 1)[0].split("#", 1)[0])
    path = p.path.rstrip("/")
    # A portal URL's last segment is a real directory, so only a filename is dropped.
    if names_a_file(path.rsplit("/", 1)[-1]):
        path = path.rsplit("/", 1)[0]
    here = f"{p.scheme}://{p.netloc}{path}"
    if re.search(r'name="generator"\s+content="paligo"', html, re.I):
        return here
    locale = _LOCALE_LINK_RE.search(html)
    return f"{here}/{locale.group(1)}" if locale else here


def _pages(fuzzy_js: str) -> list[str]:
    """Page filenames in first-seen order; anchors collapse onto their page."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in _URL_RE.findall(fuzzy_js):
        page = raw.split("#", 1)[0]
        if page and page not in seen:
            seen.add(page)
            out.append(page)
    return out


def _label_admonitions(soup: BeautifulSoup, node: Tag) -> None:
    """A note, tip, caution, warning or important box titles itself with a ``class="title"``
    heading that outranks its section's subheadings; it becomes a bold text label, ids kept."""
    for box in node.select(_ADMONITION_CSS):
        title = box.find(_HEADING_RE, class_="title", recursive=False)
        if not isinstance(title, Tag):
            continue
        text = " ".join(title.get_text().split())
        para = soup.new_tag("p")
        if title.get("id"):
            para["id"] = title["id"]
        for target in title.find_all(id=True):
            para.append(soup.new_tag("a", attrs={"id": str(target["id"])}))
        strong = soup.new_tag("strong")
        strong.string = text if text.endswith(":") else f"{text}:"
        para.append(strong)
        title.replace_with(para)


def _unwrap_picture_tables(node: Tag) -> None:
    """A lone picture sits in a ``table.image-viewport`` for sizing; as a table it reads as tabular
    data, so the table gives way to its content. One holding more pictures or any text stays."""
    for table in node.select("table.image-viewport"):
        imgs = table.find_all("img")
        if len(imgs) == 1 and not table.get_text(strip=True):
            parts = [p for p in table.find_all(_TABLE_PARTS) if p.find_parent("table") is table]
            for part in [table, *parts]:
                if part.name not in ("td", "th", "caption"):
                    for blank in part.find_all(string=True, recursive=False):
                        if not blank.strip():
                            blank.extract()
            for part in parts:
                part.unwrap()
            table.unwrap()


def tidy_markup(soup: BeautifulSoup, node: Tag) -> None:
    """Paligo's box titles and picture viewports, in a topic or in a page Paligo published into."""
    _label_admonitions(soup, node)
    _unwrap_picture_tables(node)


def _extract(page_html: str, page_url: str) -> str | None:
    soup = parse_html(page_html)
    node = soup.select_one(_CONTENT_CSS)
    if not isinstance(node, Tag):
        return None
    for crumb in node.select("div.breadcrumb-container"):
        crumb.decompose()
    tidy_markup(soup, node)
    strip_scripts(node)
    flatten_responsive_images(node)
    absolutize_refs(node, page_url)
    return str(node)


def acquire(url: str, workdir: Path, *, slug: str, title: str | None) -> AcquireResult:
    _f, entry_html = http.fetch_text(url)
    base = publication_base(url, entry_html)
    index_url = f"{base}/js/fuzzydata.js"
    try:
        _f2, fuzzy = http.fetch_text(index_url)
    except Exception as exc:
        raise InvalidInputError(
            f"{index_url} is not fetchable — a Paligo publication keeps its whole "
            "page list in fuzzydata.js; without it the topics cannot be enumerated."
        ) from exc

    pages = _pages(fuzzy)
    if not pages:
        raise InvalidInputError(f"{index_url} lists no pages — not a Paligo search index?")
    truncated = len(pages) > _MAX_PAGES
    if truncated:
        log.warning("paligo.capped", found=len(pages), cap=_MAX_PAGES)
        pages = pages[:_MAX_PAGES]

    raw_dir = workdir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    lost = 0
    for i, name in enumerate(pages):
        page_url = f"{base}/{name}"
        try:
            final, body = http.fetch_text(page_url)
        except Exception as exc:
            lost += 1
            log.warning("paligo.fetch_error", url=page_url, error=str(exc))
            http.polite_sleep()
            continue
        fragment = _extract(body, final)
        if fragment is None:
            lost += 1
            log.warning("paligo.no_content", url=page_url)
            http.polite_sleep()
            continue
        stem = urlparse(page_url).path.rsplit("/", 1)[-1].removesuffix(".html")
        (raw_dir / f"{i:04d}-{stem}.html").write_text(
            f"<!-- source: {page_url} -->\n<section>\n{fragment}\n</section>\n", encoding="utf-8"
        )
        saved += 1
        http.polite_sleep()

    log.info("paligo.acquire", base=base, found=len(pages), pages=saved, slug=slug)
    return AcquireResult(
        raw_dir=raw_dir,
        kind="html",
        slug=slug,
        pages=saved,
        title=title,
        truncated=truncated,
        lost=lost,
    )
