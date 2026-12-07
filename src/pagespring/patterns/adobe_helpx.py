"""adobe_helpx: Adobe AEM guides (``helpx.adobe.com/<product>/``), whose ``user-guide.html`` lists
every topic as ``ul.tocList`` leaves. No generator meta, so it is claimed by host."""

from __future__ import annotations

import html as _html
from pathlib import Path
from urllib.parse import urljoin, urlparse

from bs4.element import Tag
from pw_foundation.exceptions import InvalidInputError
from pw_foundation.log import get_logger

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.liveness import CrawlProgress
from pagespring.patterns._site import absolutize_refs, flatten_responsive_images, strip_scripts
from pagespring.patterns._soup import parse_html

log = get_logger(__name__)

_HOST = "helpx.adobe.com"
_MAX_PAGES = 3000
_CONTENT_CSS = "main"
# The TOC sidebar and an AEM component suite live inside main on every topic; the CTA footer is a
# div.xf fragment the `footer` selector misses.
_CHROME_CSS = (
    "div.sideNavigation, div.tocContainer, ul.tocList, "
    "div.contentcard, div.feedbackV2, div.pagenavigationarrows, div.socialmediashare, "
    "div.xfreference, div[id*=xfreference], nav, header, footer"
)
# robots.txt disallows this sibling product area; never follow a link into it.
_ROBOTS_DENY = ("/photoshop-elements-editor/", "/premiere-elements-editor/")


class AdobeHelpxPattern:
    name = "adobe_helpx"
    single_fetch = False
    opt_in = False

    def match(self, url: str) -> bool:
        p = urlparse(url)
        if p.path.lower().endswith(".pdf"):
            return False  # helpx also serves PDFs; those belong to pdf_url
        segs = [s for s in p.path.split("/") if s]
        return p.netloc.lower() == _HOST and len(segs) >= 2

    def _product(self, url: str) -> str:
        segs = [s for s in urlparse(url).path.split("/") if s]
        return segs[0] if segs else "adobe"

    def _topic_urls(self, guide_html: str, guide_url: str, product: str) -> list[str]:
        """Every leaf topic in the guide's TOC, deduped, scoped to this product."""
        soup = parse_html(guide_html)
        seen: set[str] = set()
        out: list[str] = []
        for a in soup.select("ul.tocList a"):
            href = a.get("href")
            if not isinstance(href, str) or not href:
                continue
            full = urljoin(guide_url, href).split("#", 1)[0]
            path = urlparse(full).path
            if not path.endswith(".html") or not path.startswith(f"/{product}/"):
                continue  # a sibling product's guide is a different manual
            if any(deny in path for deny in _ROBOTS_DENY):
                continue
            if full not in seen:
                seen.add(full)
                out.append(full)
        return out

    def _extract(self, page_html: str, page_url: str) -> str | None:
        soup = parse_html(page_html)
        node = soup.select_one(_CONTENT_CSS)
        if not isinstance(node, Tag):
            return None
        for el in node.select(_CHROME_CSS):
            el.decompose()
        strip_scripts(node)
        flatten_responsive_images(node)
        absolutize_refs(node, page_url)
        return str(node)

    def acquire(self, url: str, workdir: Path) -> AcquireResult:
        product = self._product(url)
        guide_url = f"https://{_HOST}/{product}/user-guide.html"
        final_guide, guide_html = http.fetch_text(guide_url)
        topics = self._topic_urls(guide_html, final_guide, product)
        if not topics:
            raise InvalidInputError(
                f"{guide_url} lists no topics — helpx keeps the index in ul.tocList; "
                "the guide layout may have changed."
            )
        cap = http.page_cap(_MAX_PAGES)
        truncated = len(topics) > cap
        if truncated:
            log.warning("adobe_helpx.capped", found=len(topics), cap=cap)
            topics = topics[:cap]

        raw_dir = workdir / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        saved = 0
        lost = 0
        progress = CrawlProgress("adobe_helpx")
        for i, topic in enumerate(topics):
            progress.report(staged=saved, lost=lost)
            try:
                final, body = http.fetch_text(topic)
            except Exception as exc:
                lost += 1
                log.warning("adobe_helpx.fetch_error", url=topic, error=str(exc))
                http.polite_sleep()
                continue
            fragment = self._extract(body, final)
            if fragment is None:
                lost += 1
                log.warning("adobe_helpx.no_content", url=topic)
                http.polite_sleep()
                continue
            stem = urlparse(topic).path.strip("/").replace("/", "-").removesuffix(".html")
            raw_io.write_page(
                raw_dir,
                f"{i:04d}-{stem}.html",
                f"<!-- source: {topic} -->\n<section>\n{fragment}\n</section>\n",
            )
            saved += 1
            http.polite_sleep()

        log.info("adobe_helpx.acquire", product=product, found=len(topics), pages=saved)
        return AcquireResult(
            raw_dir=raw_dir,
            kind="html",
            slug=product,
            pages=saved,
            truncated=truncated,
            lost=lost,
        )

    def normalize(self, acq: AcquireResult, workdir: Path) -> Path:
        title = acq.title or f"{acq.slug.replace('-', ' ').title()} User Guide"
        parts = [raw_io.read_page(p) for p in raw_io.pages(acq.raw_dir, "*.html")]
        doc = (
            '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            f"<title>{_html.escape(title)}</title></head>\n<body>\n"
            f"<h1>{_html.escape(title)}</h1>\n" + "\n".join(parts) + "\n</body></html>\n"
        )
        out = workdir / f"{acq.slug}.html"
        out.write_text(doc, encoding="utf-8")
        log.info("adobe_helpx.normalize", slug=acq.slug, out=str(out), pages=len(parts))
        return out
