"""Schema v10: a title the operator gave with ``ingest --title``, and what keeps it."""

import itertools
import random
from collections import Counter

import pytest
from pw_foundation.exceptions import InvalidInputError
from typer.testing import CliRunner

from pagespring import _cli_ingest, manifest, orchestrate, raw_io, refresh, renormalize
from pagespring.base import AcquireResult
from pagespring.cli import app
from pagespring.registry import pattern_by_name


@pytest.fixture(autouse=True)
def _incoming_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrate.cfg, "INCOMING_DIR", str(tmp_path / "incoming"))


class _Titled:
    """Acquires a page titled ``Introduction``; ``embeds`` puts the title in the file."""

    name = "fake"
    single_fetch = False
    opt_in = False

    def __init__(self, *, embeds: bool = True, body: str = "text"):
        self.embeds, self.body = embeds, body

    def match(self, url):
        return True

    def acquire(self, url, workdir):
        raw = workdir / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        (raw / "welcome.html").write_text("<p>page</p>", encoding="utf-8")
        return AcquireResult(raw_dir=raw, kind="html", slug="app", pages=1, title="Introduction")

    def normalize(self, acq, workdir):
        clean = workdir / f"{acq.slug}.html"
        head = f"<title>{acq.title}</title>" if self.embeds else ""
        clean.write_text(f"{head}<p>{self.body}</p>", encoding="utf-8")
        return clean


class _Renamed(_Titled):
    """A source whose own title is ``named``, or which has none; its file is headed as a page is."""

    named: str | None = "Introduction"

    def acquire(self, url, workdir):
        acq = super().acquire(url, workdir)
        acq.title = self.named
        return acq

    def normalize(self, acq, workdir):
        clean = workdir / f"{acq.slug}.html"
        head = f"<title>{acq.title or acq.slug}</title>" if self.embeds else ""
        clean.write_text(f"{head}<p>{self.body}</p>", encoding="utf-8")
        return clean


def _use(monkeypatch, p):
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    monkeypatch.setattr(renormalize, "pattern_by_name", lambda name: p)
    monkeypatch.setattr(refresh, "pattern_by_name", lambda name: p)


def _record(tmp_path):
    return manifest.read_manifest(tmp_path / "incoming" / "app")


def _file(tmp_path):
    return (tmp_path / "incoming" / "app" / "app.html").read_text(encoding="utf-8")


def test_the_schema_is_eleven():
    assert manifest.SCHEMA_VERSION == 11


def test_a_given_title_names_the_manifest_and_the_deliverable(tmp_path, monkeypatch):
    _use(monkeypatch, _Titled())

    orchestrate.run_ingest("https://docs.example.com/", title="Synth 4 Help")

    m = _record(tmp_path)
    assert (m["title"], m["title_given"]) == ("Synth 4 Help", True)
    assert _file(tmp_path) == "<title>Synth 4 Help</title><p>text</p>"


def test_without_one_the_source_title_stands_and_is_not_marked_given(tmp_path, monkeypatch):
    _use(monkeypatch, _Titled())

    orchestrate.run_ingest("https://docs.example.com/")

    m = _record(tmp_path)
    assert (m["title"], m["title_given"]) == ("Introduction", False)


def test_a_given_title_has_its_whitespace_collapsed(tmp_path, monkeypatch):
    _use(monkeypatch, _Titled())

    orchestrate.run_ingest("https://docs.example.com/", title="  Synth 4\n\tHelp ")

    assert _record(tmp_path)["title"] == "Synth 4 Help"


@pytest.mark.parametrize("blank", ["", "  ", "\n\t"])
def test_a_blank_title_is_refused_before_anything_is_fetched(tmp_path, monkeypatch, blank):
    p = _Titled()
    monkeypatch.setattr(p, "acquire", lambda url, workdir: pytest.fail("acquired"))
    _use(monkeypatch, p)

    with pytest.raises(InvalidInputError, match="--title"):
        orchestrate.run_ingest("https://docs.example.com/", title=blank)

    assert not (tmp_path / "incoming" / "app").exists()


def test_a_plain_ingest_over_a_given_title_goes_back_to_the_source_title(tmp_path, monkeypatch):
    _use(monkeypatch, _Titled())
    orchestrate.run_ingest("https://docs.example.com/", title="Synth 4 Help")

    orchestrate.run_ingest("https://docs.example.com/")

    m = _record(tmp_path)
    assert (m["title"], m["title_given"]) == ("Introduction", False)
    assert _file(tmp_path) == "<title>Introduction</title><p>text</p>"


def test_refresh_keeps_a_given_title(tmp_path, monkeypatch):
    p = _Titled()
    _use(monkeypatch, p)
    orchestrate.run_ingest("https://docs.example.com/", title="Synth 4 Help")
    p.body = "new text"

    assert refresh.refresh_slug("app")["status"] == "changed"

    m = _record(tmp_path)
    assert (m["title"], m["title_given"]) == ("Synth 4 Help", True)
    assert _file(tmp_path) == "<title>Synth 4 Help</title><p>new text</p>"


def test_refresh_of_an_unchanged_source_with_a_given_title_reports_unchanged(tmp_path, monkeypatch):
    _use(monkeypatch, _Titled())
    orchestrate.run_ingest("https://docs.example.com/", title="Synth 4 Help")

    assert refresh.refresh_slug("app")["status"] == "unchanged"
    assert _record(tmp_path)["title"] == "Synth 4 Help"


def test_refresh_follows_the_source_title_when_none_was_given(tmp_path, monkeypatch):
    _use(monkeypatch, _Titled())
    orchestrate.run_ingest("https://docs.example.com/")
    asked = {}

    def run(url, **kwargs):
        asked.update(kwargs)
        return {"changed": True, "changes": None}

    monkeypatch.setattr(refresh, "run_ingest", run)
    refresh.refresh_slug("app")

    assert asked["title"] is None


@pytest.mark.parametrize("held", [None, 7, "", "  "], ids=["null", "number", "empty", "blank"])
def test_refresh_reads_a_given_title_that_is_no_text_as_none(tmp_path, monkeypatch, held):
    _use(monkeypatch, _Titled())
    orchestrate.run_ingest("https://docs.example.com/", title="Synth 4 Help")
    m = _record(tmp_path)
    m["title"] = held
    manifest.write_manifest(tmp_path / "incoming" / "app", m)

    assert refresh.refresh_slug("app")["status"] == "changed"

    assert _record(tmp_path)["title"] == "Introduction"


def test_renormalize_keeps_a_given_title(tmp_path, monkeypatch):
    p = _Titled()
    _use(monkeypatch, p)
    orchestrate.run_ingest("https://docs.example.com/", title="Synth 4 Help", keep_raw=True)
    p.body = "new text"

    assert renormalize.run_renormalize("app")["changed"] is True

    m = _record(tmp_path)
    assert (m["title"], m["title_given"]) == ("Synth 4 Help", True)
    assert _file(tmp_path) == "<title>Synth 4 Help</title><p>new text</p>"


def test_an_unchanged_refetch_records_a_title_the_file_does_not_hold(tmp_path, monkeypatch):
    _use(monkeypatch, _Titled(embeds=False))
    orchestrate.run_ingest("https://docs.example.com/")

    res = orchestrate.run_ingest(
        "https://docs.example.com/", if_changed=True, title="Owner's Manual"
    )

    assert res["changed"] is False
    m = _record(tmp_path)
    assert (m["title"], m["title_given"]) == ("Owner's Manual", True)


def test_an_unchanged_refetch_without_one_drops_a_title_given_before(tmp_path, monkeypatch):
    _use(monkeypatch, _Titled(embeds=False))
    orchestrate.run_ingest("https://docs.example.com/", title="Owner's Manual")

    res = orchestrate.run_ingest("https://docs.example.com/", if_changed=True)

    assert res["changed"] is False
    m = _record(tmp_path)
    assert (m["title"], m["title_given"]) == ("Introduction", False)


def test_an_unchanged_refetch_leaves_a_record_older_than_the_field_alone(tmp_path, monkeypatch):
    _use(monkeypatch, _Titled(embeds=False))
    orchestrate.run_ingest("https://docs.example.com/")
    m = _record(tmp_path)
    del m["title_given"]
    m["title"], m["schema_version"] = "Hand Edited", 9
    manifest.write_manifest(tmp_path / "incoming" / "app", m)

    orchestrate.run_ingest("https://docs.example.com/", if_changed=True)

    after = _record(tmp_path)
    assert after["title"] == "Hand Edited" and "title_given" not in after


def test_the_cli_passes_the_title_on(monkeypatch):
    seen = {}

    def run(url, **kwargs):
        seen.update(kwargs)
        return {"pattern": "fake", "slug": "app", "clean": "x", "changed": False, "changes": None}

    monkeypatch.setattr(_cli_ingest, "run_ingest", run)

    r = CliRunner().invoke(app, ["ingest", "--title", "Synth 4 Help", "https://a.example/"])

    assert r.exit_code == 0, r.output
    assert seen["title"] == "Synth 4 Help"


def test_the_cli_passes_no_title_by_default(monkeypatch):
    seen = {}

    def run(url, **kwargs):
        seen.update(kwargs)
        return {"pattern": "fake", "slug": "app", "clean": "x", "changed": False, "changes": None}

    monkeypatch.setattr(_cli_ingest, "run_ingest", run)

    CliRunner().invoke(app, ["ingest", "https://a.example/"])

    assert seen["title"] is None


def test_a_blank_title_exits_2(monkeypatch):
    _use(monkeypatch, _Titled())

    r = CliRunner().invoke(app, ["ingest", "--title", " ", "https://a.example/"])

    assert r.exit_code == 2
    assert "--title" in r.output


def test_a_title_beside_a_batch_file_exits_2(tmp_path):
    urls = tmp_path / "urls.txt"
    urls.write_text("https://a.example/docs\n", encoding="utf-8")

    r = CliRunner().invoke(app, ["ingest", "--batch", str(urls), "--title", "One Name"])

    assert r.exit_code == 2
    assert "--title" in r.output


@pytest.mark.parametrize(
    ("pattern", "own"),
    [
        ("apple_help", "Numbers User Guide"),
        ("microsoft_support", "Numbers Help"),
        ("zendesk_help", "Numbers Help"),
        ("adobe_helpx", "Numbers User Guide"),
        ("salesforce_knowledge", "Numbers Help"),
    ],
)
@pytest.mark.parametrize("given", [None, "Tables & Charts"])
def test_a_pattern_that_words_its_own_heading_uses_a_given_title(tmp_path, pattern, own, given):
    raw = tmp_path / "raw"
    welcome = "<h1>Numbers User Guide</h1><ul class='toc'><li><a href='tan1/'>A</a></li></ul>"
    raw_io.write_page(raw, "tan1.html", "<article><h1>Add a table</h1><p>Press it.</p></article>")
    if pattern == "apple_help":
        raw_io.write_page(raw, "welcome.html", welcome)
        raw_io.write_page(
            raw, "tan1.html", "<div id='article-section'><h1>Add</h1><p>Press it.</p></div>"
        )
    acq = AcquireResult(raw_dir=raw, kind="html", slug="numbers", pages=1, title=given)

    page = pattern_by_name(pattern).normalize(acq, tmp_path).read_text(encoding="utf-8")

    heading = "Tables &amp; Charts" if given else own
    assert f"<title>{heading}</title>" in page and f"<h1>{heading}</h1>" in page
    assert "Press it." in page


def test_retitle_says_whether_it_changed_the_record():
    absent = object()
    for title, flag, given, acquired in itertools.product(
        (absent, None, "Old", "Mine"), (absent, False, True), (None, "Mine"), (None, "Old", "New")
    ):
        record = {k: v for k, v in (("title", title), ("title_given", flag)) if v is not absent}
        before = dict(record)

        changed = manifest.retitle(record, given, acquired)

        case = (before, given, acquired)
        if given is None and flag is not True:
            assert (record, changed) == (before, False), case
        else:
            held = {"title": given or acquired, "title_given": given is not None}
            same = all(before.get(k) == v for k, v in held.items())
            assert (record, changed) == (held, not same), case


def test_generated_commands_keep_the_title_the_last_ingest_gave(tmp_path, monkeypatch):
    """The record holds the given title, else the source's own, and a file that shows one agrees."""
    seen: Counter[str] = Counter()
    url = "https://docs.example.com/"
    for n in range(150):
        r = random.Random(n)
        p = _Renamed(embeds=r.random() < 0.7)
        _use(monkeypatch, p)
        orchestrate.run_ingest(url, keep_raw=True)
        title, given, staged = p.named, False, p.body
        for _ in range(8):
            p.named = r.choice([p.named, p.named, "Welcome!", None])
            p.body = r.choice([p.body, p.body, "text", "more text"])
            command = r.choice(["ingest", "if changed", "refresh", "renormalize"])
            asked = r.choice([None, "Synth 4", " Owner\u2019s\n manual "])
            if command == "renormalize":
                renormalize.run_renormalize("app")
            else:
                if command == "refresh":
                    refresh.refresh_slug("app")
                    asked = title if given else None
                else:
                    again = command == "if changed"
                    orchestrate.run_ingest(url, keep_raw=True, title=asked, if_changed=again)
                # The same bytes again say nothing of a source title the file does not show.
                same = command != "ingest" and p.body == staged and not p.embeds
                if given or asked or not same:
                    title = " ".join(asked.split()) if asked else p.named
                given = bool(asked)
            staged = p.body

            m = _record(tmp_path)
            assert (m["title"], m["title_given"]) == (title, given), (n, command)
            if p.embeds:
                assert _file(tmp_path).startswith(f"<title>{title or 'app'}</title>"), (n, command)
            seen[f"{command}, {'given' if given else 'none'}"] += 1
    assert min(seen.values()) > 40 and len(seen) == 8, seen
