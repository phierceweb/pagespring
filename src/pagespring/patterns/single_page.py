"""single_page: an opt-in read of one web page as a whole manual. No URL matches it;
``ingest --page`` asks for it by name."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

from pw_foundation.exceptions import InvalidInputError
from pw_foundation.log import get_logger

from pagespring import http
from pagespring.base import AcquireResult
from pagespring.patterns import _readable, _sitemap
from pagespring.patterns._site import page_title

log = get_logger(__name__)


def _extract(html: str, page_url: str) -> str | None:
    return _readable.extract_main(html, page_url, whole=True)


_EXTRACTORS: dict[str, _sitemap.Extract] = {"single_page": _extract}


class SinglePagePattern:
    name = "single_page"
    single_fetch = True
    opt_in = True

    def match(self, url: str) -> bool:
        return False

    def acquire(self, url: str, workdir: Path) -> AcquireResult:
        if urlparse(url).scheme not in ("http", "https"):
            raise InvalidInputError(f"--page reads an http(s) page, not {url!r}")
        body = http.fetch_body(url)
        final, page = body.final_url, body.text()
        raw = workdir / "raw"
        crawl = _sitemap.crawl(
            [final],
            raw,
            extract=_extract,
            in_scope=lambda _url: True,
            event="single_page",
            held={final: page},
        )
        if not crawl.saved:
            raise InvalidInputError(
                f"{final} has no readable content — --page reads one page that holds the whole "
                "manual as served, not one a script fills in"
            )
        slug = _sitemap.slug_from_url(_sitemap.directory(final))
        log.info("single_page.acquire", url=final, slug=slug)
        return AcquireResult(
            raw_dir=raw,
            kind="html",
            slug=slug,
            title=" ".join((page_title(page) or "").split()) or None,
            single_document=True,
            etag=body.validators["etag"],
            last_modified=body.validators["last_modified"],
        )

    def normalize(self, acq: AcquireResult, workdir: Path) -> Path:
        fragments = _sitemap.staged_fragments(acq, _EXTRACTORS)
        out = _sitemap.write_document(workdir, acq, fragments)
        log.info("single_page.normalize", slug=acq.slug, out=str(out))
        return out
