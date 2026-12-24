"""What a message tells a user to ingest a manual again with is what ``refresh`` would pass."""

import json
import shlex

import pytest
from pw_foundation.exceptions import PreconditionError
from typer.testing import CliRunner

from pagespring import _cli_ingest, manifest, orchestrate, refresh, renormalize
from pagespring.base import AcquireResult
from pagespring.cli import app
from pagespring.patterns._raw_ledger import read_ledger
from pagespring.registry import OPT_IN_OPTIONS

_URL = "https://vendor.test/m/"
_KINDS = {"plain": None, "chapters": "chapter_crawl", "page": "single_page"}
_TITLES = [
    None,
    "Synth",
    'Owner\'s "$HOME" \\ Manual',
    '-v $HOME `id` "x"',
    "Überblick; あ to accept it",
]


class _Source:
    """A manual of ``pages`` pages from the pattern named ``name``."""

    single_fetch = truncated = False

    def __init__(self, name, *, pages=40, body="<p>text</p>"):
        self.name, self.opt_in = name or "docs_probe", name is not None
        self.pages, self.body = pages, body

    def acquire(self, url, workdir):
        raw = workdir / "raw"
        raw.mkdir(parents=True)
        (raw / "a.html").write_text(self.body, encoding="utf-8")
        return AcquireResult(
            raw_dir=raw,
            kind="html",
            slug="app",
            pages=self.pages,
            truncated=self.truncated,
            title="Introduction",
        )

    def normalize(self, acq, workdir):
        read_ledger(acq.raw_dir)
        clean = workdir / "app.html"
        clean.write_text(self.body, encoding="utf-8")
        return clean


@pytest.fixture
def stage(tmp_path, monkeypatch):
    """Ingests a manual of a kind and title, and gives its source and its folder."""
    monkeypatch.setattr(orchestrate.cfg, "INCOMING_DIR", str(tmp_path / "incoming"))

    def _stage(kind, title, **held):
        source = _Source(_KINDS[kind])
        monkeypatch.setattr(orchestrate, "classify", lambda url: source)
        for module in (orchestrate, refresh, renormalize):
            monkeypatch.setattr(module, "pattern_by_name", lambda name: source)
        given = [OPT_IN_OPTIONS[_KINDS[kind]]] if _KINDS[kind] else []
        given += ["--title", title] if title else []
        result = CliRunner().invoke(app, ["ingest", _URL, "--keep-raw", *given])
        assert result.exit_code == 0, result.output
        folder = tmp_path / "incoming" / "app"
        _edit(folder, **held)
        return source, folder

    return _stage


def _edit(folder, *, drop=(), **changed):
    record = json.loads((folder / "manifest.json").read_text(encoding="utf-8")) | changed
    record = {k: v for k, v in record.items() if k not in drop}
    (folder / "manifest.json").write_text(json.dumps(record), encoding="utf-8")


def _named(output):
    """The options a message prints after ``re-ingest``, as a shell reads them."""
    said = output.rsplit("re-ingest", 1)[1].removeprefix(" app")
    if not said.startswith(" with "):
        return []
    lexer = shlex.shlex(said.removeprefix(" with "), posix=True, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    options: list[str] = []
    for token in lexer:
        if not token.startswith("--") and (not options or options[-1] not in ("--title", "--slug")):
            break
        options.append(token)
    return options


def _asked(monkeypatch, run):
    """What ``run`` asks ``run_ingest`` for: the pattern, the title and the rest."""
    calls = []

    def _capture(url, **options):
        calls.append(options)
        raise orchestrate.AcquireError(url, "not fetched")

    with monkeypatch.context() as m:
        m.setattr(_cli_ingest, "run_ingest", _capture)
        m.setattr(refresh, "run_ingest", _capture)
        run()
    return calls[0]


def _lose_deliverable(folder):
    (folder / "app.html").unlink()


def _empty_deliverable(folder):
    (folder / "app.html").write_text("", encoding="utf-8")


def _damage(folder):
    (folder / "app.html").write_text("<p>other</p>", encoding="utf-8")


def _unverify(folder):
    _damage(folder)
    _edit(folder, images=1)


def _lose_pages(folder):
    _edit(folder, lost=3)


def _lose_image(folder):
    (folder / "app.html").write_text('<img src="images/a.png">', encoding="utf-8")
    _edit(folder, sha256=manifest.sha256_file(folder / "app.html"))


def _lose_field(folder):
    _edit(folder, drop=["kind"])


def _lose_slug(folder):
    _edit(folder, drop=["slug"])


def _lose_url(folder):
    _edit(folder, source_url="")


def _lose_raw(folder):
    (folder / "raw" / "a.html").unlink()
    (folder / "raw").rmdir()


def _spoil_ledger(folder):
    (folder / "raw" / "fetched.json").write_text("[]", encoding="utf-8")


def _age_ledger(folder):
    text = '{"format": 2, "strategy": "t", "fetch_lost": 0, "pages": []}'
    (folder / "raw" / "fetched.json").write_text(text, encoding="utf-8")


_MESSAGES = {
    "audit, no file": (_lose_deliverable, ["audit", "app"], []),
    "audit, empty file": (_empty_deliverable, ["audit", "app"], []),
    "audit, unverifiable": (_unverify, ["audit", "app"], ["--download-images"]),
    "audit, lost pages": (_lose_pages, ["audit", "app"], []),
    "audit, lost image": (_lose_image, ["audit", "app"], []),
    "audit, no field": (_lose_field, ["audit", "app"], []),
    "renormalize, no field": (_lose_field, ["renormalize", "app"], []),
    "renormalize, no raw": (_lose_raw, ["renormalize", "app"], ["--keep-raw"]),
    "renormalize, spoilt raw": (_spoil_ledger, ["renormalize", "app"], ["--keep-raw"]),
    "renormalize, newer raw": (_age_ledger, ["renormalize", "app"], ["--keep-raw"]),
    "localize, damaged": (_damage, ["localize", "app"], []),
    "refresh, no slug": (_lose_slug, ["refresh", "--all"], []),
}


@pytest.mark.parametrize("title", _TITLES)
@pytest.mark.parametrize("kind", _KINDS)
@pytest.mark.parametrize("message", _MESSAGES)
def test_a_message_names_the_options_the_manual_was_made_with(
    stage, monkeypatch, message, kind, title
):
    spoil, command, own = _MESSAGES[message]
    _, folder = stage(kind, title)
    recorded = _asked(monkeypatch, lambda: CliRunner().invoke(app, ["refresh", "app"]))
    spoil(folder)

    options = _named(CliRunner().invoke(app, command).output)

    assert options[len(options) - len(own) :] == own
    asked = _asked(monkeypatch, lambda: CliRunner().invoke(app, ["ingest", _URL, *options]))
    assert (asked["pattern_name"], asked["title"]) == (recorded["pattern_name"], recorded["title"])
    assert (recorded["pattern_name"], recorded["title"]) == (_KINDS[kind], title)


@pytest.mark.parametrize("title", _TITLES)
@pytest.mark.parametrize("kind", _KINDS)
@pytest.mark.parametrize("spoil", [_lose_slug, _lose_url])
def test_refresh_names_the_same_options_for_a_slug_as_for_every_slug(stage, spoil, kind, title):
    _, folder = stage(kind, title)
    spoil(folder)

    named = CliRunner().invoke(app, ["refresh", "ghost", "app"]).output

    assert named.startswith("no readable manifest for ghost, app — ingest it first")
    assert named.endswith("; nothing was refreshed\n")
    own = named.partition("ingest it first (app")[2]
    assert _named(f"re-ingest{own}") == _named(CliRunner().invoke(app, ["refresh", "--all"]).output)
    assert bool(own) == (kind != "plain" or title is not None)


_COLLAPSES = {
    "fewer pages": ({"pages": 2}, "the re-crawl found 2 of the 40"),
    "stopped short": ({"pages": 39, "truncated": True}, "stopped short with 39"),
    "a stub": ({"pages": 2, "single_fetch": True}, "the re-fetched document counts 2"),
}


def _staged_as(folder):
    record = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return record["pattern"], record["title"], record["title_given"], record["sha256"]


@pytest.mark.parametrize("title", _TITLES)
@pytest.mark.parametrize("kind", _KINDS)
@pytest.mark.parametrize("collapse", _COLLAPSES)
@pytest.mark.parametrize("command", ["refresh", "same", "no title", "another title", "no option"])
def test_the_command_that_accepts_a_refused_recrawl_stages_what_it_would_have(
    stage, command, collapse, kind, title
):
    source, folder = stage(kind, title)
    found, says = _COLLAPSES[collapse]
    vars(source).update(found, body="<p>less</p>")
    opt = [OPT_IN_OPTIONS[_KINDS[kind]]] if _KINDS[kind] else []
    same = [*opt, *(["--title", title] if title else [])]
    given = {"no title": opt, "another title": [*opt, "--title", "Synth 9"], "no option": []}
    run = given.get(command, same)
    source.opt_in = bool(opt) and command != "no option"

    refused = ["refresh", "app"] if command == "refresh" else ["ingest", _URL, *run]
    output = CliRunner().invoke(app, refused).output

    assert says in output
    options = _named(output)
    assert options == [*run, "--slug", "app", "--replace", "--keep-raw"]
    assert CliRunner().invoke(app, ["ingest", _URL, *options]).exit_code == 0
    accepted = _staged_as(folder)
    assert CliRunner().invoke(app, ["ingest", _URL, *run, "--replace"]).exit_code == 0
    assert accepted == _staged_as(folder)


@pytest.mark.parametrize("held", _KINDS)
def test_a_refused_recrawl_keeps_the_options_it_was_run_with(stage, held):
    """Accepting a crawl of another kind takes that kind's option, not the staged manual's."""
    source, _ = stage(held, "Synth")
    source.name, source.opt_in, source.pages, source.body = "single_page", True, 1, "<p>less</p>"

    output = CliRunner().invoke(app, ["ingest", _URL, "--page", "--title", "Synth 4"]).output

    accept = ["--page", "--title", "Synth 4", "--slug", "app", "--replace", "--keep-raw"]
    assert _named(output) == accept


@pytest.mark.parametrize("title", [None, 7, "", "  ", ["x"]])
@pytest.mark.parametrize("pattern", [None, 7, ["x"], "gone", "docs_probe"])
def test_a_record_that_names_no_option_leaves_the_message_as_it_was(stage, pattern, title):
    _, folder = stage("chapters", "Synth")
    _edit(folder, pattern=pattern, title=title)
    _lose_deliverable(folder)

    output = CliRunner().invoke(app, ["audit", "app"]).output

    assert "deliverable_missing (error) — app.html is gone — re-ingest\n" in output


def test_a_recorded_title_is_named_on_one_line_as_refresh_gives_it(stage, monkeypatch):
    _, folder = stage("plain", "Synth")
    _edit(folder, title=" Synth\n  4\t")
    asked = _asked(monkeypatch, lambda: CliRunner().invoke(app, ["refresh", "app"]))
    _lose_deliverable(folder)

    output = CliRunner().invoke(app, ["audit", "app"]).output

    assert "app.html is gone — re-ingest with --title 'Synth 4'\n" in output
    assert " ".join(asked["title"].split()) == "Synth 4"


@pytest.mark.parametrize("given", [1, "yes", ["x"], None, False])
def test_a_title_is_the_operators_only_where_the_record_says_true(stage, monkeypatch, given):
    _, folder = stage("plain", "Synth")
    _edit(folder, title_given=given)
    asked = _asked(monkeypatch, lambda: CliRunner().invoke(app, ["refresh", "app"]))
    _lose_deliverable(folder)

    output = CliRunner().invoke(app, ["audit", "app"]).output

    assert asked["title"] is None
    assert "app.html is gone — re-ingest\n" in output


def test_only_an_unreadable_ledger_tells_a_renormalize_to_re_ingest(stage, monkeypatch):
    source, _ = stage("chapters", "Synth")

    def _refuse(acq, workdir):
        raise PreconditionError("the pages are not what was kept")

    monkeypatch.setattr(source, "normalize", _refuse)

    result = CliRunner().invoke(app, ["renormalize", "app"])

    assert result.exit_code != 0
    assert "the pages are not what was kept\n" in result.output
    assert "re-ingest" not in result.output


def test_an_unreadable_ledger_says_why(stage):
    _, folder = stage("chapters", None)
    (folder / "raw" / "fetched.json").write_text("{", encoding="utf-8")

    output = CliRunner().invoke(app, ["renormalize", "app"]).output

    assert "fetched.json is unreadable (Expecting property name" in output


@pytest.mark.parametrize("title", ["Caf\udce9", " \udce9 ", "\udcff\udcfe Synth"])
def test_a_title_with_a_byte_that_is_not_utf_8_is_refused_before_a_fetch(stage, tmp_path, title):
    source, folder = stage("chapters", "Synth")
    before = {f: f.read_bytes() for f in folder.rglob("*") if f.is_file()}
    source.acquire = lambda url, workdir: pytest.fail("fetched")

    result = CliRunner().invoke(app, ["ingest", _URL, "--chapters", "--title", title])

    assert (result.exit_code, result.output) == (
        2,
        f"--title is not UTF-8: {ascii(' '.join(title.split()))}\n",
    )
    assert {f: f.read_bytes() for f in folder.rglob("*") if f.is_file()} == before


def test_a_title_in_any_letters_is_taken(stage):
    _, folder = stage("plain", "Überblick あ 🎛")

    assert _staged_as(folder)[1:3] == ("Überblick あ 🎛", True)
