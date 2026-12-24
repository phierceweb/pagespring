"""raw/fetched.json — the crawl ledger and its replay through ``staged_fragments``."""

import json

import pytest
from pw_foundation.exceptions import PreconditionError

from pagespring import http, raw_io
from pagespring.base import AcquireResult
from pagespring.patterns import _raw_ledger, _readable, _sitemap


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)


def _page(text: str) -> str:
    return f"<html><body><main><h1>{text}</h1><p>{text} body</p></main></body></html>"


_THIN = "<html><body><div><h1>Thin</h1><p>Thin body</p></div></body></html>"


def _strict(html, url):
    return _readable.extract_main(html, url) if "<main>" in html else None


def _crawl(tmp_path, monkeypatch, pages, *, extract=_strict):
    def fetch(url, **kwargs):
        if url not in pages:
            raise OSError(f"404 {url}")
        body = pages[url]
        return body if isinstance(body, tuple) else (url, body)

    monkeypatch.setattr(http, "fetch_text", fetch)
    raw = tmp_path / "raw"
    result = _sitemap.crawl(
        ["https://d.test/gone/", *pages], raw, extract=extract, in_scope=lambda u: True, event="t"
    )
    return raw, result


def _acq(raw):
    return AcquireResult(raw_dir=raw, kind="html", slug="s")


def test_a_ledger_reads_back_as_written(tmp_path):
    ledger = _raw_ledger.Ledger(
        "t", 3, [_raw_ledger.Fetched("0000-a.html", "https://d.test/a", "https://d.test/a/")]
    )
    _raw_ledger.write_ledger(tmp_path, ledger)

    assert _raw_ledger.read_ledger(tmp_path) == ledger
    assert json.loads((tmp_path / "fetched.json").read_text())["format"] == 1


def test_a_raw_without_a_ledger_reads_none(tmp_path):
    assert _raw_ledger.read_ledger(tmp_path) is None


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        '{"format": 2, "strategy": "t", "fetch_lost": 0, "pages": []}',
        '{"format": 1, "fetch_lost": 0, "pages": []}',
        '{"format": 1, "strategy": "t", "fetch_lost": 0, "pages": [{"file": "a.html"}]}',
        '{"format": 1, "strategy": "t", "fetch_lost": "many", "pages": []}',
        "[]",
    ],
)
def test_an_unreadable_ledger_raises(tmp_path, text):
    (tmp_path / "fetched.json").write_text(text)

    with pytest.raises(_raw_ledger.UnreadableLedgerError, match="unreadable|ledger format"):
        _raw_ledger.read_ledger(tmp_path)


def test_a_raw_without_a_ledger_yields_its_pages_as_kept(tmp_path):
    raw = tmp_path / "raw"
    raw_io.write_page(raw, "0001-b.html", "B fragment")
    (raw / "0000-a.html").write_text("A fragment")
    acq = _acq(raw)
    acq.pages, acq.lost = 7, 1

    assert _sitemap.staged_fragments(acq, {"t": _readable.extract_main}) == [
        "A fragment",
        "B fragment",
    ]
    assert (acq.pages, acq.lost) == (7, 1)


def test_a_replay_counts_pages_and_losses_as_the_crawl_did(tmp_path, monkeypatch):
    raw, result = _crawl(
        tmp_path,
        monkeypatch,
        {"https://d.test/a/": _page("A"), "https://d.test/thin/": _THIN},
    )
    acq = _acq(raw)

    fragments = _sitemap.staged_fragments(acq, {"t": _strict})

    assert (len(fragments), acq.pages, acq.lost) == (result.saved, result.saved, result.lost)
    assert (acq.pages, acq.lost) == (1, 2)


def test_an_extractor_that_reads_an_empty_page_brings_it_back(tmp_path, monkeypatch):
    raw, _ = _crawl(
        tmp_path,
        monkeypatch,
        {"https://d.test/a/": _page("A"), "https://d.test/thin/": _THIN},
    )
    acq = _acq(raw)

    fragments = _sitemap.staged_fragments(acq, {"t": _readable.extract_main})

    assert fragments[1].startswith("<!-- source: https://d.test/thin/ -->\n<section>\n")
    assert "Thin body" in fragments[1]
    assert (acq.pages, acq.lost) == (2, 1)


def test_a_replayed_page_is_sourced_to_where_it_landed(tmp_path, monkeypatch):
    raw, _ = _crawl(
        tmp_path, monkeypatch, {"https://d.test/old/": ("https://d.test/new/", _page("A"))}
    )

    (fragment,) = _sitemap.staged_fragments(_acq(raw), {"t": _strict})

    assert fragment.startswith("<!-- source: https://d.test/new/ -->")


def test_a_ledger_page_missing_from_raw_counts_as_lost(tmp_path, monkeypatch):
    raw, _ = _crawl(
        tmp_path, monkeypatch, {"https://d.test/a/": _page("A"), "https://d.test/b/": _page("B")}
    )
    raw_io.find(raw, "0000-a.html").unlink()
    acq = _acq(raw)

    fragments = _sitemap.staged_fragments(acq, {"t": _readable.extract_main})

    assert [f.splitlines()[0] for f in fragments] == ["<!-- source: https://d.test/b/ -->"]
    assert (acq.pages, acq.lost) == (1, 2)


def test_a_ledger_naming_a_strategy_the_pattern_lacks_raises(tmp_path, monkeypatch):
    raw, _ = _crawl(tmp_path, monkeypatch, {"https://d.test/a/": _page("A")})

    with pytest.raises(PreconditionError, match="crawled by 't'"):
        _sitemap.staged_fragments(_acq(raw), {"starlight": _readable.extract_main})


def test_a_replayed_fragment_has_its_line_endings_translated(tmp_path, monkeypatch):
    body = "<html><body><main><h1>A</h1><pre>one&#13;\ntwo&#13;three</pre></main></body></html>"
    raw, _ = _crawl(tmp_path, monkeypatch, {"https://d.test/a/": body})

    (fragment,) = _sitemap.staged_fragments(_acq(raw), {"t": _strict})

    assert "\r" not in fragment
    assert "one\ntwo\nthree" in fragment
