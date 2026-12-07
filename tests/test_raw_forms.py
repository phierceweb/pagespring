"""A raw kept plain (by an earlier version) and the same raw gzipped by an independent tool normalize to
the same bytes, through every pattern that reads page text from raw/."""

import shutil
import subprocess
from pathlib import Path

import pytest

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.registry import pattern_by_name

FIXTURE = Path(__file__).parent / "fixtures" / "apple_help" / "numbers"


def _html_page(n: int) -> str:
    return (
        f"<!-- source: https://docs.example.com/p{n}/ -->\n<section>\n<h2>Page {n}</h2>\r\n"
        f'<p>Body {n} café — <a href="/p{n + 1}/">next</a></p>\n</section>\n'
    )


def _md_page(n: int) -> str:
    return (
        f"<!-- source: https://docs.example.com/p{n}.md -->\n\n# Page {n}\r\n\n"
        f"Body {n} café ![fig](img/f{n}.png)\n"
    )


def _gzip_all(raw: Path) -> None:
    for page in sorted(raw.iterdir()):
        if page.suffix in (".html", ".md", ".mdx"):
            subprocess.run(["gzip", "-n", str(page)], check=True)


def _normalize_both(tmp_path: Path, pattern: str, kind: str, pages: dict[str, str]) -> list[bytes]:
    out = []
    for form in ("plain", "gz"):
        raw = tmp_path / form / "raw"
        raw.mkdir(parents=True)
        for name, text in pages.items():
            (raw / name).write_bytes(text.encode("utf-8"))
        if form == "gz":
            _gzip_all(raw)
            assert not list(raw.glob("*.html")) and not list(raw.glob("*.md"))
        acq = AcquireResult(raw_dir=raw, kind=kind, slug="s", pages=len(pages), title="T")
        out.append(pattern_by_name(pattern).normalize(acq, tmp_path / form).read_bytes())
    return out


_HTML = {f"{n:04d}-p{n}.html": _html_page(n) for n in range(3)}
_MD = {f"{n:04d}-p{n}.md": _md_page(n) for n in range(3)}


@pytest.mark.parametrize(
    ("pattern", "kind", "pages"),
    [
        ("sitemap_crawl", "html", _HTML),
        ("docs_probe", "html", _HTML),
        ("docs_probe", "markdown", _MD),
        ("microsoft_support", "html", {f"{n:04d}.html": _html_page(n) for n in range(3)}),
        ("openstax", "html", {f"{n:04d}.html": _html_page(n) for n in range(3)}),
        ("zendesk_help", "html", {f"{n:04d}.html": _html_page(n) for n in range(3)}),
        ("salesforce_knowledge", "html", {f"{n:04d}.html": _html_page(n) for n in range(3)}),
        ("adobe_helpx", "html", _HTML),
        ("llms_txt", "markdown", _MD),
        ("gitbook", "markdown", _MD),
        ("github_markdown", "markdown", {**_MD, "0003-p3.mdx": "# MDX\n\n<Note>x</Note>\n"}),
    ],
)
def test_a_plain_and_a_gzipped_raw_normalize_alike(tmp_path, pattern, kind, pages):
    plain, gz = _normalize_both(tmp_path, pattern, kind, pages)

    assert plain == gz
    assert b"Page 2" in plain


def test_an_apple_guide_merges_alike_from_a_plain_and_a_gzipped_raw(tmp_path):
    pages = {p.name: p.read_text(encoding="utf-8") for p in FIXTURE.glob("*.html")}

    plain, gz = _normalize_both(tmp_path, "apple_help", "html", pages)

    assert plain == gz
    assert plain.count(b"<section") >= 2


def test_an_apple_topic_reached_twice_saves_one_file(tmp_path, monkeypatch):
    """Two links of different identity that land on one page store it once."""
    long = "https://support.apple.com/guide/numbers/intro-tables-num456/14.0/mac/14.0"
    old = "https://support.apple.com/guide/numbers/tables-numold/14.0/mac/14.0"
    welcome = f'<html><body><a href="{long}">a</a><a href="{old}">b</a></body></html>'
    fetched: list[str] = []

    def fetch(url, **kwargs):
        fetched.append(url)
        if "welcome" in url:
            return url, welcome
        return long, "<html><body>topic</body></html>"

    monkeypatch.setattr(http, "fetch_text", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    acq = pattern_by_name("apple_help").acquire(
        "https://support.apple.com/guide/numbers/welcome/mac", tmp_path
    )

    assert len([u for u in fetched if "welcome" not in u]) == 2
    assert acq.pages == 2
    names = sorted(p.name for p in acq.raw_dir.iterdir() if p.name.endswith(".gz"))
    assert names == ["intro-tables-num456.html.gz", "welcome.html.gz"]


def test_a_crawl_writes_only_gzipped_page_text(tmp_path, monkeypatch):
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    src = tmp_path / "fixture"
    shutil.copytree(FIXTURE, src)

    def fetch(url, **kwargs):
        name = "welcome.html" if "welcome" in url else url.rstrip("/").split("/")[-4] + ".html"
        page = src / name
        return url, page.read_text(encoding="utf-8") if page.exists() else "<html></html>"

    monkeypatch.setattr(http, "fetch_text", fetch)
    acq = pattern_by_name("apple_help").acquire(
        "https://support.apple.com/guide/numbers/welcome/mac", tmp_path / "work"
    )

    pages = [p for p in acq.raw_dir.iterdir() if ".html" in p.name]
    assert pages and all(p.name.endswith(".html.gz") for p in pages)
    assert raw_io.read_page(raw_io.find(acq.raw_dir, "welcome.html")).startswith("<")
