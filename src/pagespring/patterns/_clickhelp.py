"""ClickHelp for docs_probe: no generator meta, so it is told by its asset paths; the TOC and topic
URL template in ``_webHelpScripts/Master/toc_nav.js`` replace a crawl."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from bs4.element import Tag
from pw_foundation.exceptions import InvalidInputError
from pw_foundation.log import get_logger
from pw_foundation.utils.slugify import slugify

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.liveness import CrawlProgress
from pagespring.patterns._site import (
    absolutize_refs,
    flatten_responsive_images,
    names_a_file,
    strip_scripts,
)
from pagespring.patterns._soup import parse_html

log = get_logger(__name__)

_MAX_TOPICS = 5000
_TOC_PATH = "_webHelpScripts/Master/toc_nav.js"
_CONTENT_ID = "pnlTopicContentContainer"
# Chrome rendered inside the content container; the pager and mini-TOC match by prefix, since each
# page shows a different member of the family.
_INNER_CHROME_CSS = (
    "div.footer, div.CHBreadcrumbs, "
    "[class^=CHNavLink], [class*=' CHNavLink'], "
    "[class^=CHMiniToc], [class*=' CHMiniToc']"
)
_TELLS = ("CHWebHelp.css", "WebHelp_body", "_webHelpScripts/")
_EXTERNAL_ID_RE = re.compile(r'"e"\s*:\s*"([^"]+)"')


def is_clickhelp(html: str) -> bool:
    """True when the page carries ClickHelp's own asset/body tells."""
    return sum(tell in html for tell in _TELLS) >= 2


def manual_root(url: str) -> str:
    """The publication root (topics at ``<root>/HTML/<id>.html``) from the entry file or its bare
    directory: only a trailing segment naming a file is dropped."""
    p = urlparse(url)
    path = p.path.rstrip("/")
    head, _, last = path.rpartition("/")
    base = head if names_a_file(last) else path
    if base.endswith("/HTML"):
        base = base[: -len("/HTML")]
    return f"{p.scheme}://{p.netloc}{base}"


def slug_from_path(url: str) -> str:
    """Slug from the publication directory, never the host: one vendor host serves many manuals."""
    segs = [s for s in urlparse(manual_root(url)).path.split("/") if s]
    for seg in reversed(segs):
        if seg.lower() not in {"manual", "manuals", "html", "docs"}:
            return slugify(seg) or "manual"
    return "manual"


def _topic_ids(toc_js: str) -> list[str]:
    """Topic external-ids in TOC order, deduped."""
    seen: set[str] = set()
    out: list[str] = []
    for tid in _EXTERNAL_ID_RE.findall(toc_js):
        if tid not in seen:
            seen.add(tid)
            out.append(tid)
    return out


def _extract(page_html: str, page_url: str) -> str | None:
    soup = parse_html(page_html)
    node = soup.find(id=_CONTENT_ID)
    if not isinstance(node, Tag):
        return None
    for el in node.select(_INNER_CHROME_CSS):
        el.decompose()
    strip_scripts(node)
    flatten_responsive_images(node)
    absolutize_refs(node, page_url)
    return str(node)


def acquire(url: str, workdir: Path, *, slug: str, title: str | None) -> AcquireResult:
    root = manual_root(url)
    toc_url = f"{root}/{_TOC_PATH}"
    try:
        _f, toc_js = http.fetch_text(toc_url)
    except Exception as exc:
        raise InvalidInputError(
            f"{toc_url} is not fetchable — a ClickHelp export publishes its whole "
            "index in toc_nav.js; without it the topics cannot be enumerated."
        ) from exc

    ids = _topic_ids(toc_js)
    if not ids:
        raise InvalidInputError(f"{toc_url} lists no topics — not a ClickHelp TOC?")
    cap = http.page_cap(_MAX_TOPICS)
    truncated = len(ids) > cap
    if truncated:
        log.warning("clickhelp.capped", found=len(ids), cap=cap)
        ids = ids[:cap]

    raw_dir = workdir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    lost = 0
    progress = CrawlProgress("clickhelp")
    for i, tid in enumerate(ids):
        progress.report(staged=saved, lost=lost)
        page_url = f"{root}/HTML/{tid}.html"
        try:
            final, body = http.fetch_text(page_url)
        except Exception as exc:
            lost += 1
            log.warning("clickhelp.fetch_error", url=page_url, error=str(exc))
            http.polite_sleep()
            continue
        fragment = _extract(body, final)
        if fragment is None:
            lost += 1
            log.warning("clickhelp.no_container", url=page_url)
            http.polite_sleep()
            continue
        # tid is remote-controlled (toc_nav.js); flatten only here — the URL above
        # needs it verbatim.
        stem = tid.strip("/").replace("/", "-") or "topic"
        raw_io.write_page(
            raw_dir,
            f"{i:04d}-{stem}.html",
            f"<!-- source: {page_url} -->\n<section>\n{fragment}\n</section>\n",
        )
        saved += 1
        http.polite_sleep()

    log.info("clickhelp.acquire", root=root, topics=len(ids), pages=saved, slug=slug)
    return AcquireResult(
        raw_dir=raw_dir,
        kind="html",
        slug=slug,
        pages=saved,
        title=title,
        truncated=truncated,
        lost=lost,
    )
