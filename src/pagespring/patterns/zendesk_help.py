"""zendesk_help: Zendesk Help Centers through the paginated REST API, the whole center or the
section, category or article the URL names (one center often covers several products)."""

from __future__ import annotations

import html as _html
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pw_core.utils.url_parse import domain_of
from pw_foundation.exceptions import InvalidInputError
from pw_foundation.log import get_logger
from pw_foundation.utils.slugify import slugify

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.liveness import CrawlProgress
from pagespring.patterns import _paligo
from pagespring.patterns._site import (
    absolutize_refs,
    flatten_responsive_images,
    strip_scripts,
)
from pagespring.patterns._soup import parse_html

log = get_logger(__name__)

_MAX_API_CALLS = 100  # API pages fetched, a loop guard
_MAX_ARTICLES = 10_000  # page cap: 100 API pages of 100


_SCOPE_RE = re.compile(r"/(sections|categories)/(\d+)")
_ARTICLE_RE = re.compile(r"/articles/(\d+)(?:-([^/?#]+))?")
# Binary uploads served from the same /hc/ path space — a file, not an article.
_ATTACHMENT_SEG = "/article_attachments/"


def _api_base_and_locale(url: str) -> tuple[str, str]:
    p = urlparse(url)
    origin = f"{p.scheme}://{p.netloc}"
    # Zendesk publishes bare two-letter locales (/hc/de) as well as xx-xx, and
    # numeric regional ones (es-419); missing one silently serves en-us instead.
    m = re.search(r"/hc/([a-z]{2}(?:-[a-z0-9]{2,4})?)(?:/|$)", p.path)
    return origin, (m.group(1) if m else "en-us")


def _articles_endpoint(url: str) -> str:
    """Articles endpoint for the URL, narrowed to an article, section or category when it names one;
    a bare ``/hc/<locale>`` pulls the whole center."""
    origin, locale = _api_base_and_locale(url)
    base = f"{origin}/api/v2/help_center/{locale}"
    path = urlparse(url).path
    article = _ARTICLE_RE.search(path)
    if article:
        return f"{base}/articles/{article.group(1)}.json"
    scope = _SCOPE_RE.search(path)
    if scope:
        return f"{base}/{scope.group(1)}/{scope.group(2)}/articles.json?per_page=100"
    return f"{base}/articles.json?per_page=100"


def _slug(url: str, host_slug: str | None = None) -> str:
    """Host id, plus the article's name when the URL names one: host alone collides across articles,
    article alone across vendors."""
    article = _ARTICLE_RE.search(urlparse(url).path)
    if host_slug is None:
        host = domain_of(url).removeprefix("support.")
        host_slug = slugify(host.split(".")[0]) or "help"
    if article:
        return slugify(f"{host_slug}-{article.group(2) or article.group(1)}")
    return host_slug


def _api_page(api_url: str, body: str, url: str) -> dict[str, Any]:
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise InvalidInputError(
            f"{api_url} did not answer with Help Center API JSON (starts {body[:40]!r}) — "
            f"{url} is not a Zendesk help center, or its API refused the request."
        )
    return data


class ZendeskHelpPattern:
    name = "zendesk_help"
    single_fetch = False
    opt_in = False

    def match(self, url: str) -> bool:
        p = urlparse(url)
        if _ATTACHMENT_SEG in p.path:
            return False  # a file — docs_probe sniffs it and routes by content
        return p.netloc.lower().endswith(".zendesk.com") or p.path.startswith("/hc/")

    def _clean_body(self, body: str, page_url: str) -> str:
        """Article bodies are author-supplied HTML — embeds, trackers and all, and Paligo's markup
        when a vendor publishes its guide from Paligo."""
        soup = parse_html(body)
        _paligo.tidy_markup(soup, soup)
        strip_scripts(soup)
        flatten_responsive_images(soup)
        if page_url:
            absolutize_refs(soup, page_url)
        return str(soup)

    def acquire(self, url: str, workdir: Path, *, host_slug: str | None = None) -> AcquireResult:
        """``host_slug`` names the source in place of the center's host, for a vendor's redirect."""
        origin, locale = _api_base_and_locale(url)
        page_url: str | None = _articles_endpoint(url)

        articles: list[dict[str, Any]] = []
        calls = 0
        cap = http.page_cap(_MAX_ARTICLES)
        progress = CrawlProgress("zendesk_help")
        while page_url and calls < _MAX_API_CALLS and len(articles) < cap:
            progress.report(staged=len(articles), lost=0)
            _f, body = http.fetch_text(page_url)
            data = _api_page(page_url, body, url)
            # The single-article endpoint returns one "article"; the list ones "articles".
            single = data.get("article")
            articles.extend(data.get("articles") or ([single] if single else []))
            page_url = data.get("next_page")
            calls += 1
            http.polite_sleep()
        truncated = bool(page_url) or len(articles) > cap
        if truncated:
            log.warning("zendesk_help.capped", articles=len(articles), calls=calls, cap=cap)
            articles = articles[:cap]

        raw_dir = workdir / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        for i, art in enumerate(articles):
            title = _html.escape(art.get("title", ""))
            src = art.get("html_url", "")
            body = self._clean_body(art.get("body", "") or "", src)
            raw_io.write_page(
                raw_dir,
                f"{i:04d}.html",
                f"<!-- source: {src} -->\n<section>\n<h2>{title}</h2>\n{body}\n</section>\n",
            )

        slug = _slug(url, host_slug)
        # One article IS the deliverable, so pages=1 is correct here — not the
        # collapsed crawl audit's single_page_crawl check exists to catch.
        is_article = bool(_ARTICLE_RE.search(urlparse(url).path))
        log.info(
            "zendesk_help.acquire", origin=origin, locale=locale, articles=len(articles), slug=slug
        )
        return AcquireResult(
            raw_dir=raw_dir,
            kind="html",
            slug=slug,
            pages=len(articles),
            truncated=truncated,
            single_document=is_article,
        )

    def normalize(self, acq: AcquireResult, workdir: Path) -> Path:
        title = acq.title or f"{acq.slug.replace('-', ' ').title()} Help"
        parts = [raw_io.read_page(p) for p in raw_io.pages(acq.raw_dir, "*.html")]
        doc = (
            '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            f"<title>{_html.escape(title)}</title></head>\n<body>\n"
            f"<h1>{_html.escape(title)}</h1>\n" + "\n".join(parts) + "\n</body></html>\n"
        )
        out = workdir / f"{acq.slug}.html"
        out.write_text(doc, encoding="utf-8")
        log.info("zendesk_help.normalize", slug=acq.slug, out=str(out), articles=len(parts))
        return out
