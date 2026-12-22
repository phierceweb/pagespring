"""salesforce_knowledge: Knowledge articles on a Salesforce Experience Cloud help site, through the
guest Aura API its pages load them with — a topic's articles in title order, or one article."""

from __future__ import annotations

import html as _html
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from pw_core.utils.url_parse import domain_of
from pw_foundation.log import get_logger
from pw_foundation.utils.slugify import slugify

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.liveness import CrawlProgress
from pagespring.patterns import _aura
from pagespring.patterns._file_url import owned_by_file_pattern
from pagespring.patterns._site import (
    absolutize_refs,
    flatten_responsive_images,
    seat_headings,
    strip_scripts,
)
from pagespring.patterns._soup import parse_html

log = get_logger(__name__)

_PAGE_SIZE = 100  # the most one topic listing call returns
_MAX_ARTICLES = 2000  # safety cap

_ARTICLE_RE = re.compile(r"/s/article/([^/?#]+)")
_TOPIC_RE = re.compile(r"/s/topic/(0TO[A-Za-z0-9]{12,15})(?:/([^/?#]+))?")
_VENDOR_PREFIXES = ("www.", "community.", "support.", "help.")

_LIST = (
    "serviceComponent://ui.self.service.components.controller."
    "TopicArticleListDataProviderController/ACTION$loadMoreArticles"
)
_VERSION_ID = (
    "serviceComponent://ui.comm.runtime.components.aura.components.siteforce."
    "recordservicecomponent.RecordServiceComponentController/ACTION$getArticleVersionId"
)
_RECORD = (
    "serviceComponent://ui.force.components.controllers.recordGlobalValueProvider."
    "RecordGvpController/ACTION$getRecord"
)
_TOPIC_NAME_FIELDS = ".undefined.null.null.null.Name.VIEW.false.null.null.null"
_ARTICLE_FIELDS = ".undefined.FULL.null.null.Summary.VIEW.true.null.null.null"
# The record JSON lists fields alphabetically, which puts an answer before its question.
_FRAMING_RE = re.compile(r"question|issue|problem|symptom", re.IGNORECASE)


def _vendor(url: str) -> str:
    host = domain_of(url)
    for prefix in _VENDOR_PREFIXES:
        host = host.removeprefix(prefix)
    return slugify(host.split(".")[0]) or "help"


def _shared_prefix(names: list[str]) -> str:
    """The names' common leading characters up to their last underscore ("" for a lone name)."""
    if len(names) < 2:
        return ""
    shared = 0
    for chars in zip(*names, strict=False):
        if len(set(chars)) > 1:
            break
        shared += 1
    return names[0][: names[0].rfind("_", 0, shared) + 1]


def _body_html(fields: dict[str, Any]) -> str:
    """The article's custom rich-text fields, a question or issue ahead of its answer."""
    custom = sorted(name for name in fields if name.endswith("__c"))
    # Fields carry their record type as a prefix (question_answer_Answer__c), so match past it.
    shared = _shared_prefix(custom)
    body = [n for n in custom if isinstance(fields[n], str) and fields[n].strip()]
    body.sort(key=lambda name: (not _FRAMING_RE.search(name[len(shared) :]), name))
    return "\n".join(fields[name] for name in body)


def _clean(body: str, page_url: str) -> str:
    soup = parse_html(body)
    strip_scripts(soup)
    seat_headings(soup, depth=2, name="")
    flatten_responsive_images(soup)
    absolutize_refs(soup, page_url)
    return str(soup)


class SalesforceKnowledgePattern:
    name = "salesforce_knowledge"
    single_fetch = False
    opt_in = False

    def match(self, url: str) -> bool:
        path = urlparse(url).path
        if owned_by_file_pattern(url):
            return False
        return bool(_ARTICLE_RE.search(path) or _TOPIC_RE.search(path))

    def _topic_articles(
        self, site: _aura.AuraSite, topic_id: str, page_uri: str
    ) -> tuple[list[dict[str, Any]], bool]:
        rows: list[dict[str, Any]] = []
        cap = http.page_cap(_MAX_ARTICLES)
        while len(rows) < cap:
            params = {"limit": _PAGE_SIZE, "offset": len(rows), "topicIds": topic_id}
            page = _aura.return_value(_aura.call(site, _LIST, params, page_uri=page_uri)) or []
            rows.extend(row["article"] for row in page)
            http.polite_sleep()
            if len(page) < _PAGE_SIZE and len(rows) <= cap:
                return rows, False
        log.warning("salesforce_knowledge.capped", topic=topic_id, cap=cap)
        return rows[:cap], True

    def acquire(self, url: str, workdir: Path) -> AcquireResult:
        final, shell = http.fetch_text(url)
        site = _aura.site_from_shell(final, shell)
        p = urlparse(final)
        page_uri = p.path + (f"?{p.query}" if p.query else "")
        language = parse_qs(p.query).get("language", ["en_US"])[0]
        origin = f"{p.scheme}://{p.netloc}{p.path.split('/s/', 1)[0]}"
        vendor = _vendor(final)

        topic = _TOPIC_RE.search(p.path)
        truncated = False
        if topic:
            articles, truncated = self._topic_articles(site, topic.group(1), page_uri)
            name_resp = _aura.call(
                site,
                _RECORD,
                {"recordDescriptor": f"{topic.group(1)}{_TOPIC_NAME_FIELDS}"},
                page_uri=page_uri,
            )
            topic_name = _aura.record_fields(name_resp, topic.group(1)).get("Name") or ""
            title: str | None = f"{topic_name} Help" if topic_name else None
            segment = slugify(topic.group(2) or topic_name) or topic.group(1).lower()
            slug = segment if segment.startswith(f"{vendor}-") else f"{vendor}-{segment}"
        else:
            url_name = _ARTICLE_RE.search(p.path).group(1)  # type: ignore[union-attr]
            params = {"urlName": url_name, "language": language}
            article_id = _aura.return_value(
                _aura.call(site, _VERSION_ID, params, page_uri=page_uri)
            )
            articles = [{"id": article_id, "urlName": url_name, "title": ""}]
            title = None
            slug = slugify(f"{vendor}-{url_name}")
        articles.sort(key=lambda a: (str(a.get("title", "")).casefold(), a.get("urlName", "")))

        raw_dir = workdir / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        saved = lost = 0
        progress = CrawlProgress("salesforce_knowledge")
        for art in articles:
            progress.report(staged=saved, lost=lost)
            article_id, url_name = art["id"], art["urlName"]
            src = f"{origin}/s/article/{url_name}?language={language}"
            descriptor = f"{article_id}{_ARTICLE_FIELDS}"
            try:
                resp = _aura.call(
                    site, _RECORD, {"recordDescriptor": descriptor}, page_uri=page_uri
                )
            except Exception as exc:
                lost += 1
                log.warning("salesforce_knowledge.fetch_error", article=url_name, error=str(exc))
                continue
            finally:
                http.polite_sleep()
            fields = _aura.record_fields(resp, article_id)
            body = _body_html(fields)
            if not body:
                lost += 1
                log.warning("salesforce_knowledge.empty_article", article=url_name)
                continue
            heading = str(fields.get("Title") or art.get("title") or url_name)
            if not topic:
                title = heading
            raw_io.write_page(
                raw_dir,
                f"{saved:04d}.html",
                f"<!-- source: {src} -->\n<section>\n<h2>{_html.escape(heading)}</h2>\n"
                f"{_clean(body, src)}\n</section>\n",
            )
            saved += 1

        log.info(
            "salesforce_knowledge.acquire",
            endpoint=site.endpoint,
            articles=saved,
            lost=lost,
            slug=slug,
            truncated=truncated,
        )
        return AcquireResult(
            raw_dir=raw_dir,
            kind="html",
            slug=slug,
            pages=saved,
            title=title,
            truncated=truncated,
            single_document=not topic,
            lost=lost,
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
        log.info("salesforce_knowledge.normalize", slug=acq.slug, out=str(out), articles=len(parts))
        return out
