"""freeze and unfreeze: the mark is written to the manifest, kept through every same-source write, and
makes refresh skip the manual without a request."""

import json
import re

import pytest
from pw_foundation.exceptions import InvalidInputError, PreconditionError
from typer.testing import CliRunner

from pagespring import freeze, http, manifest, orchestrate, refresh
from pagespring.base import AcquireResult
from pagespring.cli import app
from pagespring.config import cfg

runner = CliRunner()
_URL = "https://docs.example.com/app/"


class _Body:
    name = "fake"
    single_fetch = False
    opt_in = False

    def __init__(self):
        self.body, self.asked = "v1", 0

    def acquire(self, url, workdir):
        self.asked += 1
        raw = workdir / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        return AcquireResult(raw_dir=raw, kind="html", slug=slug, pages=1)

    def normalize(self, acq, workdir):
        clean = workdir / f"{acq.slug}.html"
        clean.write_text(self.body, encoding="utf-8")
        return clean


@pytest.fixture
def source(tmp_path, monkeypatch):
    """Two manuals, ``app`` and ``other``, staged from one fake pattern."""
    monkeypatch.setattr(cfg, "INCOMING_DIR", str(tmp_path / "incoming"))
    monkeypatch.setattr(freeze, "now_iso", lambda: "2026-12-27T18:02:11Z")
    p = _Body()
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    monkeypatch.setattr(refresh, "pattern_by_name", lambda name: p)
    orchestrate.run_ingest(_URL)
    p.body = "other"
    orchestrate.run_ingest("https://docs.example.com/other/")
    p.body, p.asked = "v1", 0
    return p


def _path(slug="app"):
    return orchestrate.Path(cfg.INCOMING_DIR) / slug / manifest.MANIFEST_NAME


def _record(slug="app"):
    return json.loads(_path(slug).read_text(encoding="utf-8"))


_MARK = {"since": "2026-12-27", "reason": "404 since 2026-12-01"}


def test_freeze_adds_only_the_mark_and_unfreeze_takes_it_away(source):
    before = _record()

    assert freeze.freeze_slugs(["App", "app"], reason=" 404 since\n2026-12-01 ") == ["app"]
    assert _record() == before | {"frozen": _MARK}

    assert freeze.unfreeze_slugs(["app", "other"]) == [("app", True), ("other", False)]
    assert _record() == before


def test_a_record_of_an_older_schema_keeps_its_number(source):
    _path().write_text(json.dumps(_record() | {"schema_version": 7}), encoding="utf-8")

    freeze.freeze_slugs(["app"], reason="gone")

    assert _record()["schema_version"] == 7


def test_freezing_again_replaces_the_mark(source):
    freeze.freeze_slugs(["app"], reason="404")
    freeze.freeze_slugs(["app"], reason="kept as it is")

    assert _record()["frozen"]["reason"] == "kept as it is"


@pytest.mark.parametrize(
    "slugs, reason, error",
    [
        (["app", "nosuch"], "gone", PreconditionError),
        (["app", ".."], "gone", InvalidInputError),
        (["app"], " \n", InvalidInputError),
        (["app"], "caf\udce9", InvalidInputError),
    ],
)
def test_nothing_is_written_when_any_name_or_the_reason_is_refused(source, slugs, reason, error):
    before = _path().read_bytes()

    with pytest.raises(error):
        freeze.freeze_slugs(slugs, reason=reason)

    assert _path().read_bytes() == before


def test_unfreeze_writes_nothing_when_a_name_is_refused(source):
    freeze.freeze_slugs(["app"], reason="gone")

    with pytest.raises(PreconditionError):
        freeze.unfreeze_slugs(["app", "nosuch"])

    assert "frozen" in _record()


def test_a_sweep_skips_a_frozen_manual_without_asking_its_source(source):
    freeze.freeze_slugs(["app"], reason="404 since 2026-12-01")

    app_line, other = refresh.refresh_all()

    assert app_line == {
        "slug": "app",
        "status": "skipped",
        "detail": "frozen 2026-12-27: 404 since 2026-12-01",
    }
    assert other["slug"] == "other"
    assert source.asked == 1


def test_a_frozen_single_fetch_manual_is_not_probed(source, monkeypatch):
    source.single_fetch = True
    _path().write_text(json.dumps(_record() | {"etag": '"e"'}), encoding="utf-8")
    freeze.freeze_slugs(["app"], reason="gone")

    def probed(*args, **kwargs):
        raise AssertionError("probed a frozen manual")

    monkeypatch.setattr(http, "not_modified", probed)

    assert refresh.refresh_slug("app")["status"] == "skipped"


def test_a_named_frozen_manual_exits_2_and_says_how_to_unfreeze_it(source):
    freeze.freeze_slugs(["app"], reason="gone")

    r = runner.invoke(app, ["refresh", "App"])

    assert r.exit_code == 2
    line = "app: skipped — frozen 2026-12-27: gone — run `unfreeze app` to refresh it"
    assert line in r.output.splitlines()


def test_a_sweep_of_frozen_manuals_exits_0(source):
    freeze.freeze_slugs(["app", "other"], reason="gone")

    r = runner.invoke(app, ["refresh", "--all"])

    assert r.exit_code == 0
    assert r.output.splitlines()[-1] == "2 skipped"
    assert "unfreeze" not in r.output
    assert source.asked == 0


@pytest.mark.parametrize("options", [{}, {"if_changed": True}, {"replace": True}])
@pytest.mark.parametrize("body", ["v1", "v2"])
def test_a_same_source_ingest_keeps_the_mark(source, options, body):
    freeze.freeze_slugs(["app"], reason="404 since 2026-12-01")
    source.body = body

    orchestrate.run_ingest(_URL, **options)

    assert _record()["frozen"] == _MARK


def test_a_take_over_by_another_source_drops_the_mark(source):
    freeze.freeze_slugs(["app"], reason="gone")

    orchestrate.run_ingest("https://new.example.com/app/", replace=True)

    assert "frozen" not in _record()


def test_the_commands_print_one_line_a_manual(source):
    r = runner.invoke(app, ["freeze", "app", "other", "--reason", "gone"])
    assert (r.exit_code, r.stdout) == (0, "app: frozen\nother: frozen\n")

    runner.invoke(app, ["unfreeze", "other"])
    r = runner.invoke(app, ["unfreeze", "app", "other"])
    assert (r.exit_code, r.stdout) == (0, "app: no longer frozen\nother: not frozen\n")


@pytest.mark.parametrize(
    "args, said",
    [
        (["freeze", "nosuch", "--reason", "gone"], "no manifest for"),
        (["freeze", "..", "--reason", "gone"], "empty slug"),
        (["freeze", "app", "--reason", " "], "--reason is blank"),
        (["freeze", "app"], "--reason"),
        (["freeze", "--reason", "gone"], "slugs"),
        (["unfreeze", "nosuch"], "no manifest for"),
        (["unfreeze"], "slugs"),
    ],
)
def test_what_cannot_be_done_exits_2_and_says_why(source, args, said):
    r = runner.invoke(app, args)

    assert r.exit_code == 2
    # Typer colours its errors on GitHub, which splits an option's name.
    assert said in re.sub(r"\x1b\[[0-9;]*m", "", r.stderr)
    assert "frozen" not in _record()


def test_status_shows_the_mark_beside_raw(source):
    freeze.freeze_slugs(["app", "other"], reason="gone")
    _path("other").write_text(json.dumps(_record("other") | {"kept_raw": True}), encoding="utf-8")

    first, second = runner.invoke(app, ["status"]).output.splitlines()

    assert "  frozen  " in first and "raw" not in first
    assert "  raw frozen  " in second
