"""single_page: one web page read as a whole manual, only when asked for by name (mocked fetch)."""

from __future__ import annotations

import pytest
from pw_core.fetch import Body
from pw_foundation.exceptions import InvalidInputError
from typer.testing import CliRunner

from pagespring import _cli_ingest, audit, http, manifest, orchestrate, raw_io, refresh, renormalize
from pagespring.base import Pattern
from pagespring.cli import app
from pagespring.orchestrate import NoPatternError
from pagespring.patterns.single_page import SinglePagePattern
from pagespring.registry import PATTERNS, classify, pattern_by_name

_URL = "https://vendor.example/manuals/synth/"
_PAGE = (
    "<html><head><title>Synth  Manual\n| Vendor</title></head><body><nav>Global nav</nav>"
    "<main><h1>Synth Manual</h1><h2>Oscillators</h2><p>"
    + "Two oscillators feed the mixer. " * 20
    + '</p><img src="img/osc.png"><h2>Filter</h2><p>'
    + "The filter has four modes. " * 20
    + '</p><a href="filters/">More on filters</a></main><footer>Site footer</footer></body></html>'
)
runner = CliRunner()


@pytest.fixture(autouse=True)
def _incoming_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrate.cfg, "INCOMING_DIR", str(tmp_path / "incoming"))


def _serve(monkeypatch, pages, *, redirects=None):
    asked = []

    def fetch(url, **kwargs):
        asked.append(url)
        url = (redirects or {}).get(url, url)
        if url not in pages:
            raise OSError(f"404 {url}")
        return url, pages[url]

    monkeypatch.setattr(http, "fetch_text", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    return asked


def _ingest(**kwargs):
    return orchestrate.run_ingest(_URL, pattern_name="single_page", **kwargs)


def _slug_dir(tmp_path):
    return tmp_path / "incoming" / "vendor-manuals-synth"


def test_it_is_opt_in_one_fetch_and_matches_nothing():
    pattern = SinglePagePattern()

    assert isinstance(pattern, Pattern)
    assert (pattern.name, pattern.opt_in, pattern.single_fetch) == ("single_page", True, True)
    assert pattern.match(_URL) is False
    assert classify(_URL) is None or classify(_URL).name != "single_page"
    assert isinstance(pattern_by_name("single_page"), SinglePagePattern)


def test_the_page_is_staged_whole_under_its_title(tmp_path, monkeypatch):
    _serve(monkeypatch, {_URL: _PAGE})

    res = _ingest()

    assert (res["pattern"], res["slug"], res["pages"]) == ("single_page", "vendor-manuals-synth", 1)
    text = (_slug_dir(tmp_path) / "vendor-manuals-synth.html").read_text(encoding="utf-8")
    assert "<title>Synth Manual | Vendor</title>" in text
    assert f"<!-- source: {_URL} -->" in text
    assert "Two oscillators feed the mixer." in text and "The filter has four modes." in text
    assert "Global nav" not in text and "Site footer" not in text
    assert f'src="{_URL}img/osc.png"' in text
    m = manifest.read_manifest(_slug_dir(tmp_path))
    assert (m["pages"], m["lost"], m["single_document"], m["truncated"]) == (1, 0, True, False)
    assert m["title"] == "Synth Manual | Vendor"


def test_a_page_laid_out_in_several_blocks_is_staged_to_its_shortest_section(tmp_path, monkeypatch):
    sections = {
        "Synopsis": "synth [option]",
        "Usage": "Turn the knob. " * 90,
        "Files": "synth.conf",
    }
    blocks = "".join(f"<div><h2>{h}</h2><p>{said}</p></div>" for h, said in sections.items())
    _serve(monkeypatch, {_URL: f"<html><body><div id='doc'>{blocks}</div></body></html>"})

    _ingest(keep_raw=True)

    staged = _slug_dir(tmp_path) / "vendor-manuals-synth.html"
    assert all(f"<h2>{h}</h2><p>{s}</p>" in staged.read_text("utf-8") for h, s in sections.items())
    assert renormalize.run_renormalize("vendor-manuals-synth")["changed"] is False


def test_only_the_page_is_fetched_though_it_links_others(monkeypatch):
    asked = _serve(monkeypatch, {_URL: _PAGE, f"{_URL}filters/": _PAGE})

    _ingest()

    assert asked == [_URL]


def test_a_redirect_names_the_page_it_lands_on(tmp_path, monkeypatch):
    landed = "https://vendor.example/docs/synth-2/"
    _serve(monkeypatch, {landed: _PAGE}, redirects={_URL: landed})

    res = _ingest()

    assert res["slug"] == "vendor-docs-synth-2"
    staged = tmp_path / "incoming" / res["slug"] / f"{res['slug']}.html"
    assert f"<!-- source: {landed} -->" in staged.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "page",
    ["<html><body></body></html>", "<html><body><script>render()</script></body></html>", ""],
    ids=["empty", "script-shell", "no-bytes"],
)
def test_a_page_with_nothing_to_read_is_refused(tmp_path, monkeypatch, page):
    _serve(monkeypatch, {_URL: page})

    with pytest.raises(InvalidInputError, match="--page"):
        _ingest()

    assert not (tmp_path / "incoming").exists() or not any((tmp_path / "incoming").iterdir())


@pytest.mark.parametrize(
    "url", ["manual.html", "file:///tmp/manual.html", "ftp://vendor.example/m"]
)
def test_only_an_http_page_is_read(monkeypatch, url):
    monkeypatch.setattr(http, "fetch_text", lambda *a, **k: pytest.fail("fetched"))

    with pytest.raises(InvalidInputError, match="http"):
        orchestrate.run_ingest(url, pattern_name="single_page")


def test_the_page_is_kept_as_fetched_so_renormalize_reads_it_again(tmp_path, monkeypatch):
    _serve(monkeypatch, {_URL: _PAGE})
    _ingest(keep_raw=True)
    raw = _slug_dir(tmp_path) / "raw"
    kept = [raw_io.read_page(f) for f in raw_io.pages(raw, "*.html")]
    assert kept == [_PAGE]
    monkeypatch.setattr(http, "fetch_text", lambda *a, **k: pytest.fail("fetched"))

    res = renormalize.run_renormalize("vendor-manuals-synth")

    assert (res["changed"], res["pages"]) == (False, 1)


@pytest.mark.real_fetch_body
def test_the_validators_served_are_recorded_and_refresh_probes_them(tmp_path, monkeypatch):
    served = {"etag": '"v1"', "last_modified": "Tue, 01 Dec 2026 10:00:00 GMT"}
    monkeypatch.setattr(
        http, "fetch_body", lambda url, **k: Body(url, _PAGE.encode(), "utf-8", served)
    )
    _ingest()
    m = manifest.read_manifest(_slug_dir(tmp_path))
    assert (m["etag"], m["last_modified"]) == (served["etag"], served["last_modified"])
    probed = []

    def not_modified(url, **validators):
        probed.append((url, validators))
        return True

    monkeypatch.setattr(http, "not_modified", not_modified)
    monkeypatch.setattr(http, "fetch_body", lambda *a, **k: pytest.fail("fetched"))

    assert refresh.refresh_slug("vendor-manuals-synth")["status"] == "unchanged"
    assert probed == [(_URL, served)]


def test_refresh_reads_the_page_the_same_way(tmp_path, monkeypatch):
    pages = {_URL: _PAGE}
    asked = _serve(monkeypatch, pages)
    _ingest()
    pages[_URL] = _PAGE.replace("four modes", "five modes")
    del asked[:]

    assert refresh.refresh_slug("vendor-manuals-synth")["status"] == "changed"

    assert asked == [_URL]
    m = manifest.read_manifest(_slug_dir(tmp_path))
    assert (m["pattern"], m["pages"]) == ("single_page", 1)
    assert "five modes" in (_slug_dir(tmp_path) / "vendor-manuals-synth.html").read_text()


def test_audit_reads_one_page_as_the_whole_manual(tmp_path, monkeypatch):
    _serve(monkeypatch, {_URL: _PAGE})
    _ingest()

    codes = {f["check"] for f in audit.audit_slug("vendor-manuals-synth")}

    assert not codes & {"single_page_crawl", "pages_lost", "crawl_truncated"}


@pytest.mark.parametrize(
    ("extra", "named"), [(["--page"], "single_page"), (["--chapters"], "chapter_crawl"), ([], None)]
)
def test_the_cli_names_the_pattern_an_option_asks_for(monkeypatch, extra, named):
    asked = {}

    def run(url, **kwargs):
        asked.update(kwargs)
        raise NoPatternError(url)

    monkeypatch.setattr(_cli_ingest, "run_ingest", run)
    runner.invoke(app, ["ingest", _URL, *extra])

    assert asked["pattern_name"] == named


def test_page_and_chapters_together_exit_2(monkeypatch):
    monkeypatch.setattr(_cli_ingest, "run_ingest", lambda *a, **k: pytest.fail("ran"))

    r = runner.invoke(app, ["ingest", "--page", "--chapters", _URL])

    assert r.exit_code == 2
    assert "--page" in r.output and "--chapters" in r.output


def test_page_beside_a_batch_file_exits_2(tmp_path, monkeypatch):
    monkeypatch.setattr(_cli_ingest, "run_ingest", lambda *a, **k: pytest.fail("ran"))
    urls = tmp_path / "urls.txt"
    urls.write_text(f"{_URL}\n", encoding="utf-8")

    r = runner.invoke(app, ["ingest", "--batch", str(urls), "--page"])

    assert r.exit_code == 2
    assert "--page" in r.output


def test_the_cli_reports_a_page_with_nothing_to_read_and_exits_2(tmp_path, monkeypatch):
    monkeypatch.setenv("INCOMING_DIR", str(tmp_path))
    _serve(monkeypatch, {_URL: "<html><body></body></html>"})

    r = runner.invoke(app, ["ingest", "--page", _URL])

    assert r.exit_code == 2
    assert _URL in r.output and "--page" in r.output


def test_patterns_names_the_option_that_asks_for_each_opt_in_pattern():
    lines = runner.invoke(app, ["patterns"]).output.splitlines()

    assert "chapter_crawl  (opt-in: ingest --chapters)" in lines
    assert "single_page  (opt-in: ingest --page)" in lines
    assert "docs_probe" in lines
    marked = {line.split()[0] for line in lines if "opt-in" in line}
    assert marked == {p.name for p in PATTERNS if p.opt_in}
