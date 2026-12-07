"""Schema v9: the docs_probe route a slug took, and the version whose normalize last ran over it."""

import json

import pytest
from typer.testing import CliRunner

from pagespring import __version__, audit, manifest, orchestrate, refresh, renormalize
from pagespring.base import AcquireResult
from pagespring.cli import app
from pagespring.patterns import docs_probe
from pagespring.patterns._detect import Detection


@pytest.fixture(autouse=True)
def _incoming_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrate.cfg, "INCOMING_DIR", str(tmp_path / "incoming"))


class _Routed:
    name = "fake"
    single_fetch = False
    opt_in = False

    def __init__(self, route: str | None = "hugo", body: str = "v1"):
        self.route, self.body = route, body

    def match(self, url):
        return True

    def acquire(self, url, workdir):
        raw = workdir / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        (raw / "welcome.html").write_text("<p>page</p>", encoding="utf-8")
        return AcquireResult(raw_dir=raw, kind="html", slug="app", pages=1, route=self.route)

    def normalize(self, acq, workdir):
        clean = workdir / f"{acq.slug}.html"
        clean.write_text(self.body, encoding="utf-8")
        return clean


def _ingest(monkeypatch, p, **kw):
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    monkeypatch.setattr(renormalize, "pattern_by_name", lambda name: p)
    orchestrate.run_ingest("https://docs.example.com/", **kw)


def _record(tmp_path):
    return manifest.read_manifest(tmp_path / "incoming" / "app")


def _age(tmp_path, *, drop=("route", "normalized_by")):
    """Rewrite the slug's manifest as an older pagespring left it."""
    m = _record(tmp_path)
    for key in drop:
        m.pop(key, None)
    m["schema_version"], m["pagespring_version"] = 8, "0.24.0"
    manifest.write_manifest(tmp_path / "incoming" / "app", m)


def test_the_schema_is_nine():
    assert manifest.SCHEMA_VERSION == 9


@pytest.mark.parametrize(
    ("before", "route", "after", "changed"),
    [
        ({"normalized_by": __version__, "route": "mkdocs"}, "mkdocs", {"route": "mkdocs"}, False),
        ({"normalized_by": __version__, "route": "mkdocs"}, None, {}, True),
        ({"normalized_by": __version__}, "mkdocs", {"route": "mkdocs"}, True),
        ({"normalized_by": __version__, "route": "sphinx"}, "mkdocs", {"route": "mkdocs"}, True),
        ({"normalized_by": __version__}, None, {}, False),
        ({"normalized_by": "0.1.0", "route": "mkdocs"}, "mkdocs", {"route": "mkdocs"}, True),
        ({}, None, {}, True),
    ],
)
def test_stamp_normalized_sets_the_version_and_route_and_says_what_changed(
    before, route, after, changed
):
    record = {"slug": "s", **before}

    assert manifest.stamp_normalized(record, route) is changed
    assert record == {"slug": "s", "normalized_by": __version__, **after}


def test_an_ingest_records_the_route_and_the_normalizing_version(tmp_path, monkeypatch):
    _ingest(monkeypatch, _Routed("hugo"))

    m = _record(tmp_path)
    assert (m["route"], m["normalized_by"]) == ("hugo", __version__)


def test_an_ingest_with_no_route_writes_no_route_key(tmp_path, monkeypatch):
    _ingest(monkeypatch, _Routed(None))

    m = _record(tmp_path)
    assert "route" not in m
    assert m["normalized_by"] == __version__


@pytest.mark.parametrize("body", ["v1", "v2"], ids=["unchanged", "changed"])
def test_renormalize_keeps_the_route_and_sets_normalized_by(tmp_path, monkeypatch, body):
    p = _Routed("starlight")
    _ingest(monkeypatch, p, keep_raw=True)
    _age(tmp_path, drop=("normalized_by",))
    p.body = body

    renormalize.run_renormalize("app")

    m = _record(tmp_path)
    assert (m["route"], m["normalized_by"]) == ("starlight", __version__)
    assert m["pagespring_version"] == "0.24.0"


@pytest.mark.parametrize("body", ["v1", "v2"], ids=["unchanged", "changed"])
def test_a_refresh_records_the_route_and_normalizing_version(tmp_path, monkeypatch, body):
    p = _Routed("mkdocs")
    _ingest(monkeypatch, p)
    _age(tmp_path)
    p.body = body

    assert refresh.refresh_slug("app")["status"] == ("unchanged" if body == "v1" else "changed")
    m = _record(tmp_path)
    assert (m["route"], m["normalized_by"]) == ("mkdocs", __version__)


def test_a_v8_manifest_reads_audits_and_renormalizes(tmp_path, monkeypatch):
    _ingest(monkeypatch, _Routed("hugo"), keep_raw=True)
    _age(tmp_path)

    assert manifest.read_manifest(tmp_path / "incoming" / "app")["schema_version"] == 8
    assert [f["check"] for f in audit.audit_slug("app")] == []
    assert renormalize.run_renormalize("app")["changed"] is False
    assert "route" not in _record(tmp_path)


def test_status_shows_the_route_beside_the_pattern(tmp_path, monkeypatch):
    _ingest(monkeypatch, _Routed("hugo"))

    out = CliRunner().invoke(app, ["status"]).output
    assert "fake/hugo" in out


def test_status_shows_a_bare_pattern_without_a_route(tmp_path, monkeypatch):
    _ingest(monkeypatch, _Routed(None))

    out = CliRunner().invoke(app, ["status"]).output
    assert "fake/" not in out
    assert " fake " in out


def test_docs_probe_reports_the_route_it_handed_off_to(tmp_path, monkeypatch):
    found = Detection(route="hugo", via="meta", base="https://docs.example.com/")
    monkeypatch.setattr(docs_probe, "detect", lambda url: found)
    monkeypatch.setattr(docs_probe.http, "polite_sleep", lambda *a: None)

    def strategy(base, workdir, /, *, slug, title):
        return AcquireResult(raw_dir=workdir, kind="html", slug=slug)

    monkeypatch.setattr(docs_probe._STRATEGIES["hugo"], "acquire", strategy)

    acq = docs_probe.DocsProbePattern().acquire("https://docs.example.com/", tmp_path)
    assert acq.route == "hugo"


def test_the_manifest_on_disk_carries_route_after_ingest(tmp_path, monkeypatch):
    _ingest(monkeypatch, _Routed("vitepress"))

    raw = json.loads((tmp_path / "incoming" / "app" / "manifest.json").read_text())
    assert raw["route"] == "vitepress"
