"""refresh: each slug re-ingested from its manifest with --if-changed semantics, single-fetch
sources first probed with their validators (mocked patterns)."""

import json

import pytest
from pw_foundation.exceptions import InvalidInputError

from pagespring import manifest, orchestrate, refresh
from pagespring.base import AcquireResult


@pytest.fixture(autouse=True)
def _incoming_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrate.cfg, "INCOMING_DIR", str(tmp_path / "incoming"))


class _BodyPattern:
    """Fake whose normalized content varies with ``body`` between ingests."""

    name = "fake"
    single_fetch = False
    opt_in = False

    def __init__(self, body: str = "v1"):
        self.body = body

    def match(self, url):
        return True

    def acquire(self, url, workdir):
        raw = workdir / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        (raw / "welcome.html").write_text("<html></html>", encoding="utf-8")
        return AcquireResult(raw_dir=raw, kind="html", slug="fakeapp", pages=1)

    def normalize(self, acq, workdir):
        clean = workdir / f"{acq.slug}.html"
        clean.write_text(self.body, encoding="utf-8")
        return clean


def test_refresh_slug_reingests_from_manifest_source_url(tmp_path, monkeypatch):
    """refresh re-crawls the slug's recorded source_url; changed content is
    re-staged and reported as changed."""
    p = _BodyPattern("v1")
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    orchestrate.run_ingest("https://docs.example.com/foo")
    slug_dir = tmp_path / "incoming" / "fakeapp"

    p.body = "v2"  # the source changed since the ingest
    seen: list[str] = []
    real_classify = lambda url: (seen.append(url), p)[1]  # noqa: E731
    monkeypatch.setattr(orchestrate, "classify", real_classify)

    out = refresh.refresh_slug("fakeapp")

    assert out["status"] == "changed"
    assert out["slug"] == "fakeapp"
    assert seen == ["https://docs.example.com/foo"]  # crawled the RECORDED url
    assert (slug_dir / "fakeapp.html").read_text(encoding="utf-8") == "v2"


def test_refresh_preserves_kept_raw_property(tmp_path, monkeypatch):
    """A slug ingested with --keep-raw keeps that property across a changed
    refresh: the NEW crawl's raw/ is kept (renormalize stays possible)."""
    p = _BodyPattern("v1")
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    orchestrate.run_ingest("https://x", keep_raw=True)
    slug_dir = tmp_path / "incoming" / "fakeapp"
    assert (slug_dir / "raw").is_dir()

    p.body = "v2"
    out = refresh.refresh_slug("fakeapp")

    assert out["status"] == "changed"
    assert (slug_dir / "raw" / "welcome.html").exists()  # new crawl's raw kept


def test_refresh_slug_without_manifest_is_skipped(tmp_path):
    """A dir with no manifest can't be refreshed — skipped, not fatal."""
    (tmp_path / "incoming" / "legacy").mkdir(parents=True)
    out = refresh.refresh_slug("legacy")
    assert out["status"] == "skipped"
    assert "manifest" in out["detail"]


class _DeadSourcePattern(_BodyPattern):
    def acquire(self, url, workdir):
        import urllib.error

        raise urllib.error.URLError("connection refused")


def test_refresh_dead_source_fails_softly_and_preserves_deliverable(tmp_path, monkeypatch):
    """A source that no longer answers is a failed outcome, not an exception —
    and the staged deliverable survives untouched."""
    p = _BodyPattern("v1")
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    orchestrate.run_ingest("https://x")
    slug_dir = tmp_path / "incoming" / "fakeapp"

    monkeypatch.setattr(orchestrate, "classify", lambda url: _DeadSourcePattern())
    out = refresh.refresh_slug("fakeapp")

    assert out["status"] == "failed"
    assert "connection refused" in out["detail"]
    assert (slug_dir / "fakeapp.html").read_text(encoding="utf-8") == "v1"


class _RenamedSlugPattern(_BodyPattern):
    def acquire(self, url, workdir):
        raw = workdir / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        (raw / "welcome.html").write_text("<html></html>", encoding="utf-8")
        return AcquireResult(raw_dir=raw, kind="html", slug="fakeapp-v2", pages=1)

    def normalize(self, acq, workdir):
        clean = workdir / f"{acq.slug}.html"
        clean.write_text("retitled body", encoding="utf-8")
        return clean


def test_refresh_pins_the_recorded_slug(tmp_path, monkeypatch):
    """A retitled source or ``--slug`` override must not mint a duplicate dir."""
    p = _BodyPattern("v1")
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    orchestrate.run_ingest("https://x")

    monkeypatch.setattr(orchestrate, "classify", lambda url: _RenamedSlugPattern())
    out = refresh.refresh_slug("fakeapp")

    assert out["status"] == "changed"
    assert (tmp_path / "incoming" / "fakeapp" / "fakeapp.html").read_text(
        encoding="utf-8"
    ) == "retitled body"
    assert not (tmp_path / "incoming" / "fakeapp-v2").exists()


class _SingleFetchPattern(_BodyPattern):
    single_fetch = True


def _seed_validator_manifest(tmp_path, slug="fakeapp", kind="pdf"):
    d = tmp_path / "incoming" / slug
    d.mkdir(parents=True)
    ext = "pdf" if kind == "pdf" else "html"
    (d / f"{slug}.{ext}").write_bytes(b"%PDF" if kind == "pdf" else b"<h1>x</h1>")
    manifest.write_manifest(
        d,
        manifest.build_manifest(
            source_url="https://x/manual.pdf",
            pattern="fake",
            slug=slug,
            kind=kind,
            deliverable=f"{slug}.{ext}",
            pages=None,
            size_bytes=4,
            sha256=manifest.sha256_file(d / f"{slug}.{ext}"),
            images=0,
            ingested_at="2026-07-01T00:00:00Z",
            etag='"abc123"',
            last_modified="Sat, 18 Jul 2026 10:00:00 GMT",
        ),
    )
    return d


def test_refresh_fast_path_probes_validators_instead_of_recrawling(tmp_path, monkeypatch):
    """A single-fetch pattern with stored validators probes with one
    conditional GET; a 304 means unchanged with NO re-download at all."""
    _seed_validator_manifest(tmp_path)
    probed: list = []
    monkeypatch.setattr(refresh, "pattern_by_name", lambda name: _SingleFetchPattern())
    monkeypatch.setattr(
        refresh.http,
        "not_modified",
        lambda url, *, etag, last_modified: (probed.append((url, etag, last_modified)), True)[1],
    )
    monkeypatch.setattr(
        refresh, "run_ingest", lambda *a, **k: pytest.fail("fast path must not re-ingest")
    )

    out = refresh.refresh_slug("fakeapp")

    assert out["status"] == "unchanged"
    assert "not modified" in out["detail"]
    assert probed == [("https://x/manual.pdf", '"abc123"', "Sat, 18 Jul 2026 10:00:00 GMT")]


@pytest.mark.parametrize("damage", ["deleted", "truncated"])
def test_refresh_fast_path_never_calls_a_damaged_deliverable_unchanged(
    tmp_path, monkeypatch, damage
):
    """A 304 proves the source is unchanged, not that the staged copy still is."""
    d = _seed_validator_manifest(tmp_path)
    if damage == "deleted":
        (d / "fakeapp.pdf").unlink()
    else:
        (d / "fakeapp.pdf").write_bytes(b"%P")
    monkeypatch.setattr(refresh, "pattern_by_name", lambda name: _SingleFetchPattern())
    monkeypatch.setattr(refresh.http, "not_modified", lambda url, **k: True)
    reingested: list = []
    monkeypatch.setattr(
        refresh,
        "run_ingest",
        lambda url, **k: (
            reingested.append(url),
            {"changed": True, "changes": None, "duplicate_of": None},
        )[1],
    )

    out = refresh.refresh_slug("fakeapp")

    assert reingested == ["https://x/manual.pdf"]
    assert out["status"] == "changed"


def test_refresh_fast_path_miss_falls_through_to_full_reingest(tmp_path, monkeypatch):
    """A failed probe (changed content, error, whatever) falls through to the
    normal re-ingest path — the probe is an optimization, never a gate."""
    _seed_validator_manifest(tmp_path)
    monkeypatch.setattr(refresh, "pattern_by_name", lambda name: _SingleFetchPattern())
    monkeypatch.setattr(refresh.http, "not_modified", lambda url, **k: False)
    monkeypatch.setattr(
        refresh,
        "run_ingest",
        lambda url, **k: {
            "pattern": "fake",
            "slug": "fakeapp",
            "kind": "pdf",
            "clean": "x",
            "pages": None,
            "bytes": 4,
            "images": 0,
            "changed": True,
            "changes": None,
        },
    )

    out = refresh.refresh_slug("fakeapp")
    assert out["status"] == "changed"


def test_refresh_crawl_pattern_never_probes_validators(tmp_path, monkeypatch):
    """A crawl-shaped pattern (no single_fetch) ignores stored validators —
    an entry page's 304 proves nothing about the rest of the site."""
    _seed_validator_manifest(tmp_path, kind="html")
    monkeypatch.setattr(refresh, "pattern_by_name", lambda name: _BodyPattern())  # no single_fetch
    monkeypatch.setattr(
        refresh.http,
        "not_modified",
        lambda url, **k: pytest.fail("crawl patterns must not probe"),
    )
    monkeypatch.setattr(
        refresh,
        "run_ingest",
        lambda url, **k: {
            "pattern": "fake",
            "slug": "fakeapp",
            "kind": "pdf",
            "clean": "x",
            "pages": None,
            "bytes": 4,
            "images": 0,
            "changed": False,
            "changes": None,
        },
    )

    out = refresh.refresh_slug("fakeapp")
    assert out["status"] == "unchanged"


def test_refresh_probes_a_pdf_a_crawl_pattern_routed(tmp_path, monkeypatch):
    """docs_probe hands a PDF served from an extensionless path to pdf_url: the
    deliverable is still one response of source_url, so its validators hold."""
    _seed_validator_manifest(tmp_path)
    monkeypatch.setattr(refresh, "pattern_by_name", lambda name: _BodyPattern())  # no single_fetch
    monkeypatch.setattr(refresh.http, "not_modified", lambda url, **k: True)
    monkeypatch.setattr(
        refresh, "run_ingest", lambda *a, **k: pytest.fail("a 304 must not re-ingest")
    )

    out = refresh.refresh_slug("fakeapp")

    assert out == {
        "slug": "fakeapp",
        "status": "unchanged",
        "detail": "not modified (validator probe)",
    }


def test_refresh_all_sweeps_every_slug_and_isolates_failures(tmp_path, monkeypatch):
    """refresh_all covers every incoming/<slug>/ in sorted order; one dead
    source doesn't stop the sweep (the healthy slug after it still refreshes)."""

    def _seed(slug, url, body):
        d = tmp_path / "incoming" / slug
        d.mkdir(parents=True)
        (d / f"{slug}.html").write_text(body, encoding="utf-8")
        manifest.write_manifest(
            d,
            manifest.build_manifest(
                source_url=url,
                pattern="fake",
                slug=slug,
                kind="html",
                deliverable=f"{slug}.html",
                pages=1,
                size_bytes=len(body),
                sha256=manifest.sha256_file(d / f"{slug}.html"),
                images=0,
                ingested_at="2026-07-01T00:00:00Z",
            ),
        )

    _seed("aaa-dead", "https://dead.example.com", "old")
    _seed("bbb-alive", "https://alive.example.com", "old")

    class _PerUrlPattern(_BodyPattern):
        def acquire(self, url, workdir):
            if "dead" in url:
                import urllib.error

                raise urllib.error.URLError("gone")
            raw = workdir / "raw"
            raw.mkdir(parents=True, exist_ok=True)
            return AcquireResult(raw_dir=raw, kind="html", slug="bbb-alive", pages=1)

        def normalize(self, acq, workdir):
            clean = workdir / f"{acq.slug}.html"
            clean.write_text("new", encoding="utf-8")
            return clean

    monkeypatch.setattr(orchestrate, "classify", lambda url: _PerUrlPattern())
    outcomes = refresh.refresh_all()

    assert [o["slug"] for o in outcomes] == ["aaa-dead", "bbb-alive"]
    assert outcomes[0]["status"] == "failed"
    assert outcomes[1]["status"] == "changed"
    assert (tmp_path / "incoming" / "bbb-alive" / "bbb-alive.html").read_text(
        encoding="utf-8"
    ) == "new"


def test_refresh_single_fetch_without_validators_skips_the_probe(tmp_path, monkeypatch):
    """api_spec is single_fetch but records no validators, so no probe is sent; the real pattern,
    since a fake could declare validators it never records."""
    spec = tmp_path / "openapi.json"
    spec.write_text(
        json.dumps(
            {
                "openapi": "3.0.0",
                "info": {"title": "Vendor API", "version": "1"},
                "paths": {"/ping": {"get": {"summary": "ping"}}},
            }
        ),
        encoding="utf-8",
    )
    slug = orchestrate.run_ingest(str(spec))["slug"]
    m = manifest.read_manifest(tmp_path / "incoming" / slug)

    assert m["pattern"] == "api_spec"
    assert refresh.pattern_by_name("api_spec").single_fetch is True
    assert (m["etag"], m["last_modified"]) == (None, None)  # nothing to probe with

    monkeypatch.setattr(
        refresh.http,
        "not_modified",
        lambda url, **k: pytest.fail("probed with no validators to send"),
    )
    reingested: list = []
    monkeypatch.setattr(
        refresh,
        "run_ingest",
        lambda url, **k: (
            reingested.append(url),
            {"changed": True, "changes": None, "duplicate_of": None},
        )[1],
    )

    out = refresh.refresh_slug(slug)

    assert reingested == [str(spec)]
    assert out["status"] == "changed"


class _SizedBodyPattern(_BodyPattern):
    def __init__(self, body, pages):
        super().__init__(body)
        self.pages = pages

    def acquire(self, url, workdir):
        acq = super().acquire(url, workdir)
        acq.pages = self.pages
        return acq


def test_refresh_keeps_a_manual_whose_recrawl_collapsed(tmp_path, monkeypatch):
    p = _SizedBodyPattern("full guide", pages=1971)
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    orchestrate.run_ingest("https://support.example.com/guide/")
    p.body, p.pages = "welcome only", 1

    out = refresh.refresh_slug("fakeapp")

    assert out["status"] == "failed"
    assert "found 1 of the 1971 pages" in out["detail"]
    assert "--keep-raw" not in out["detail"]
    staged = tmp_path / "incoming" / "fakeapp" / "fakeapp.html"
    assert staged.read_text(encoding="utf-8") == "full guide"


class _SlugPattern(_BodyPattern):
    """Fake with its own slug, raising ``error`` from acquire when set."""

    def __init__(self, slug):
        super().__init__("v1")
        self.slug = slug
        self.error = None

    def acquire(self, url, workdir):
        if self.error is not None:
            raise self.error
        raw = workdir / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        return AcquireResult(raw_dir=raw, kind="html", slug=self.slug, pages=1)


def test_refresh_all_reports_a_slug_that_raises_and_sweeps_on(tmp_path, monkeypatch):
    """An exception no handler names must not end the sweep and discard every
    outcome already collected."""
    first, second = _SlugPattern("aaa"), _SlugPattern("bbb")
    monkeypatch.setattr(orchestrate, "classify", lambda url: first if "aaa" in url else second)
    orchestrate.run_ingest("https://aaa.example.com/")
    orchestrate.run_ingest("https://bbb.example.com/")
    first.error = KeyError("renderer bug")

    outcomes = refresh.refresh_all()

    assert [(o["slug"], o["status"]) for o in outcomes] == [
        ("aaa", "failed"),
        ("bbb", "unchanged"),
    ]
    assert "KeyError" in outcomes[0]["detail"]


def _seed_pattern(tmp_path, slug, pattern):
    d = tmp_path / "incoming" / slug
    d.mkdir(parents=True)
    manifest.write_manifest(
        d,
        manifest.build_manifest(
            source_url=f"https://x/{slug}",
            pattern=pattern,
            slug=slug,
            kind="pdf",
            deliverable=f"{slug}.pdf",
            pages=1,
            size_bytes=1,
            sha256="0" * 64,
            images=0,
            ingested_at="2026-07-01T00:00:00Z",
        ),
    )


def _record_refreshes(monkeypatch):
    seen: list[str] = []

    def fake(slug):
        seen.append(slug)
        return {"slug": slug, "status": "unchanged", "detail": ""}

    monkeypatch.setattr(refresh, "refresh_slug", fake)
    return seen


def test_refresh_all_with_patterns_sweeps_only_their_slugs(tmp_path, monkeypatch):
    _seed_pattern(tmp_path, "aaa-guide", "apple_help")
    _seed_pattern(tmp_path, "bbb-pdf", "pdf_url")
    _seed_pattern(tmp_path, "ccc-pdf", "pdf_url")
    (tmp_path / "incoming" / "ddd-no-manifest").mkdir()
    seen = _record_refreshes(monkeypatch)

    outcomes = refresh.refresh_all(patterns={"pdf_url"})

    assert seen == ["bbb-pdf", "ccc-pdf"]
    assert [o["slug"] for o in outcomes] == seen


def test_refresh_all_refuses_a_pattern_name_nothing_registers(monkeypatch):
    seen = _record_refreshes(monkeypatch)
    with pytest.raises(InvalidInputError, match="pdf-url"):
        refresh.refresh_all(patterns={"pdf_url", "pdf-url"})
    assert seen == []


def test_refresh_slugs_folds_every_name_before_the_first_refresh(monkeypatch):
    seen = _record_refreshes(monkeypatch)
    with pytest.raises(InvalidInputError):
        refresh.refresh_slugs(["aaa", ".."])
    assert seen == []


def test_refresh_slugs_isolates_each_and_skips_repeats(tmp_path, monkeypatch):
    for slug in ("aaa", "bbb", "ccc"):
        _seed_pattern(tmp_path, slug, "pdf_url")

    def flaky(slug):
        if slug == "bbb":
            raise RuntimeError("boom")
        return {"slug": slug, "status": "changed", "detail": ""}

    monkeypatch.setattr(refresh, "refresh_slug", flaky)

    outcomes = refresh.refresh_slugs(["aaa", "bbb", "aaa", "ccc"])

    assert [(o["slug"], o["status"]) for o in outcomes] == [
        ("aaa", "changed"),
        ("bbb", "failed"),
        ("ccc", "changed"),
    ]


def test_refresh_slugs_folds_names_before_skipping_repeats(tmp_path, monkeypatch):
    _seed_pattern(tmp_path, "my-manual", "pdf_url")
    seen = _record_refreshes(monkeypatch)

    outcomes = refresh.refresh_slugs(["my-manual", "My Manual", "MY-MANUAL/"])

    assert seen == ["my-manual"]
    assert [o["slug"] for o in outcomes] == ["my-manual"]


def test_refresh_slugs_refuses_a_name_without_a_manifest_before_any_fetch(tmp_path, monkeypatch):
    _seed_pattern(tmp_path, "aaa", "pdf_url")
    seen = _record_refreshes(monkeypatch)
    with pytest.raises(InvalidInputError, match="ghost"):
        refresh.refresh_slugs(["aaa", "ghost"])
    assert seen == []


def test_refresh_all_with_patterns_survives_a_hand_edited_pattern(tmp_path, monkeypatch):
    _seed_pattern(tmp_path, "aaa-pdf", "pdf_url")
    _seed_pattern(tmp_path, "bbb-edited", "pdf_url")
    d = tmp_path / "incoming" / "bbb-edited"
    m = json.loads((d / "manifest.json").read_text())
    m["pattern"] = ["pdf_url"]
    (d / "manifest.json").write_text(json.dumps(m))
    seen = _record_refreshes(monkeypatch)

    refresh.refresh_all(patterns={"pdf_url"})

    assert seen == ["aaa-pdf"]


def test_refresh_all_with_patterns_reads_the_directory_it_refreshes(tmp_path, monkeypatch):
    """A directory whose name folds elsewhere refreshes the folded directory, so the
    filter must read that one's manifest too."""
    _seed_pattern(tmp_path, "Legacy_Name", "pdf_url")
    seen = _record_refreshes(monkeypatch)

    refresh.refresh_all(patterns={"pdf_url"})

    assert seen == []


@pytest.mark.parametrize("name", ["chapter_crawl", "single_page", "docs_probe", "gone"])
def test_refresh_names_the_recorded_pattern_only_when_it_is_opt_in(tmp_path, monkeypatch, name):
    """No URL classifies to an opt-in pattern, so a refresh that re-classified would switch it."""
    p = _BodyPattern()
    p.name = name
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    orchestrate.run_ingest("https://docs.example.com/foo")
    asked = {}

    def run(url, **kwargs):
        asked.update(kwargs)
        return {"changed": True, "changes": None}

    monkeypatch.setattr(refresh, "run_ingest", run)

    assert refresh.refresh_slug("fakeapp")["status"] == "changed"
    assert asked["pattern_name"] == (name if name in ("chapter_crawl", "single_page") else None)
