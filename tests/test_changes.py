"""changes.json: written when an ingest or a refresh replaces a manual's content, kept until the next
change, and printed by ``changes``."""

import json

import pytest
from typer.testing import CliRunner

from pagespring import (
    _integrity,
    changes,
    freeze,
    localize,
    manifest,
    orchestrate,
    refresh,
    renormalize,
)
from pagespring.base import AcquireResult
from pagespring.changes import CHANGES_NAME, counts
from pagespring.cli import app
from pagespring.config import cfg

runner = CliRunner()
_URL = "https://docs.example.com/app/"


def _doc(*pages, lead="<h1>App</h1>"):
    parts = [f"<!-- source: https://docs.example.com/{key} -->\n{body}" for key, body in pages]
    return "\n".join([lead, *parts]) + "\n"


_V1 = _doc(
    ("a", "<h2>Alpha</h2><p>one two</p>"),
    ("b", "<h2>Beta</h2><p>text</p>"),
    ("c", "<h2>Gamma</h2><p>gone soon</p>"),
)
_V2 = _doc(
    ("a", "<h2>Alpha</h2><p>one three four</p>"),
    ("b", "<h2>Beta</h2><p>text</p>"),
    ("d", "<h2>Delta</h2><p>new here</p>"),
)


class _Served:
    """Fake source whose content and acquire facts a test sets between ingests."""

    name = "fake"
    single_fetch = False
    opt_in = False

    def __init__(self):
        self.body: str | bytes = _V1
        self.kind, self.facts = "html", {"pages": 3}

    def acquire(self, url, workdir):
        raw = workdir / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        (raw / "page.html").write_text("x", encoding="utf-8")
        return AcquireResult(raw_dir=raw, kind=self.kind, slug="app", **self.facts)

    def normalize(self, acq, workdir):
        clean = (
            workdir / f"{acq.slug}.{ {'html': 'html', 'markdown': 'md', 'pdf': 'pdf'}[self.kind] }"
        )
        data = self.body if isinstance(self.body, bytes) else self.body.encode()
        clean.write_bytes(data)
        return clean


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(cfg, "INCOMING_DIR", str(tmp_path / "incoming"))
    p = _Served()
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    for module in (refresh, renormalize, localize):
        monkeypatch.setattr(module, "pattern_by_name", lambda name: p)
    orchestrate.run_ingest(_URL)
    return p


@pytest.fixture
def held(source, tmp_path):
    return tmp_path / "incoming" / "app"


def _record(held):
    return json.loads((held / CHANGES_NAME).read_text(encoding="utf-8"))


def _edit_manifest(held, **facts):
    path = held / manifest.MANIFEST_NAME
    path.write_text(json.dumps(json.loads(path.read_text()) | facts), encoding="utf-8")


def test_a_first_ingest_has_nothing_to_compare(held):
    assert not (held / CHANGES_NAME).exists()


def test_a_refresh_counts_the_pages_and_records_them(source, held):
    old_sha = manifest.read_manifest(held)["sha256"]
    source.body = _V2

    out = refresh.refresh_slug("app")

    assert out == {"slug": "app", "status": "changed", "detail": "1 new, 1 gone, 1 edited, 1 same"}
    record = _record(held)
    now = manifest.read_manifest(held)
    assert record["schema_version"] == 1
    assert record["pages_by"] == "source"
    assert (record["was"]["sha256"], record["now"]["sha256"]) == (old_sha, now["sha256"])
    assert record["now"]["ingested_at"] == now["ingested_at"]
    assert record["new"] == [{"page": "https://docs.example.com/d", "title": "Delta"}]
    assert record["gone"] == [{"page": "https://docs.example.com/c", "title": "Gamma"}]
    [edit] = record["edited"]
    assert (edit["title"], edit["added"], edit["removed"]) == ("Alpha", 2, 1)
    assert (edit["was"], edit["now"]) == ("two", "three four")
    assert (record["same"], record["moved"], record["notes"]) == (1, 0, [])


def test_an_ingest_records_the_change_and_prints_nothing_new(source, held):
    source.body = _V2

    r = runner.invoke(app, ["ingest", _URL])

    assert r.exit_code == 0
    assert len(_record(held)["new"]) == 1
    assert "1 new" not in r.stdout


@pytest.mark.parametrize(
    "again",
    [
        lambda: orchestrate.run_ingest(_URL),
        lambda: orchestrate.run_ingest(_URL, if_changed=True),
        lambda: refresh.refresh_slug("app"),
        lambda: localize.localize_images("app"),
    ],
    ids=["ingest", "if-changed", "refresh", "localize"],
)
def test_the_record_stays_while_the_content_does(source, held, again):
    source.body = _V2
    refresh.refresh_slug("app")
    before = (held / CHANGES_NAME).read_bytes()

    again()

    assert (held / CHANGES_NAME).read_bytes() == before


def test_renormalize_leaves_the_record_alone(source, held):
    source.body = _V2
    orchestrate.run_ingest(_URL, keep_raw=True)
    before = (held / CHANGES_NAME).read_bytes()
    source.body = _V1  # what this version's cleaning now makes of the kept raw

    assert renormalize.run_renormalize("app")["changed"]

    assert (held / CHANGES_NAME).read_bytes() == before


def test_content_staged_again_over_a_damaged_copy_says_nothing_on_the_refresh_line(source, held):
    (held / "app.html").write_text("cut", encoding="utf-8")

    out = refresh.refresh_slug("app")

    assert (out["status"], out["detail"]) == ("changed", "")
    assert not (held / CHANGES_NAME).exists()


def test_the_next_change_replaces_the_record(source, held):
    source.body = _V2
    refresh.refresh_slug("app")
    source.body = _V1

    refresh.refresh_slug("app")

    assert _record(held)["new"][0]["title"] == "Gamma"


def test_a_take_over_by_another_source_clears_the_record(source, held):
    source.body = _V2
    refresh.refresh_slug("app")

    res = orchestrate.run_ingest("https://other.example.com/app/", replace=True)

    assert res["changes"] is None
    assert not (held / CHANGES_NAME).exists()


def test_a_manual_whose_kind_changed_is_not_compared(source, held):
    source.kind, source.body = "markdown", "# App\n"
    source.facts = {"pages": 3}

    out = refresh.refresh_slug("app")

    assert out["detail"] == "not compared: the old copy is html and the new one markdown"
    assert _record(held)["compared"] is False
    assert (held / "app.md").exists() and not (held / "app.html").exists()


@pytest.mark.parametrize(
    "body, reason",
    [
        ("<h1>App</h1><p>one page now</p>", "by their source lines, the new one's not at all"),
        (_doc(("a", "<p>1</p>"), ("a", "<p>2</p>")), "two pages of the new copy"),
        (
            '<section data-slug="a-1">\n</section>\n<section data-slug="b-2">\n</section>\n',
            "the new one's by Apple's page ids",
        ),
    ],
)
def test_copies_whose_pages_cannot_be_matched_are_not_compared(source, held, body, reason):
    source.body = body

    out = refresh.refresh_slug("app")

    assert out["status"] == "changed"
    assert out["detail"].startswith("not compared: ")
    assert reason in _record(held)["reason"]
    assert (held / "app.html").read_text(encoding="utf-8") == body


def test_an_old_copy_with_two_pages_at_one_address_is_not_compared(source, held):
    source.body = _doc(("a", "<p>1</p>"), ("a", "<p>2</p>"))
    refresh.refresh_slug("app")
    source.body = _V2

    assert "two pages of the old copy" in refresh.refresh_slug("app")["detail"]


def test_an_old_file_that_is_missing_is_not_compared(source, held):
    (held / "app.html").unlink()
    source.body = _V2

    assert "app.html, is missing" in refresh.refresh_slug("app")["detail"]


def test_an_old_manifest_missing_fields_is_not_compared(source, held):
    m = json.loads((held / manifest.MANIFEST_NAME).read_text())
    del m["images"]
    (held / manifest.MANIFEST_NAME).write_text(json.dumps(m), encoding="utf-8")
    source.body = _V2

    assert "manifest is missing required fields" in refresh.refresh_slug("app")["detail"]


def test_an_error_while_comparing_never_stops_the_ingest(source, held, monkeypatch):
    def broken(*args):
        raise ZeroDivisionError("odd page")

    monkeypatch.setattr(changes, "diff_copies", broken)
    source.body = _V2

    out = refresh.refresh_slug("app")

    assert out == {
        "slug": "app",
        "status": "changed",
        "detail": "not compared: ZeroDivisionError: odd page",
    }
    assert (held / "app.html").read_text(encoding="utf-8") == _V2


def test_a_pdf_that_cannot_be_opened_is_not_compared(source, held):
    source.kind, source.body = "pdf", b"%PDF-1.4 torn"
    orchestrate.run_ingest(_URL, replace=True)
    source.body = b"%PDF-1.4 torn again"

    assert "PdfiumError" in refresh.refresh_slug("app")["detail"]


def _staged_pdf(source, *texts, build):
    source.kind, source.body, source.facts = "pdf", build(*texts), {"pages": len(texts)}
    orchestrate.run_ingest(_URL)


def test_a_pdf_is_compared_page_by_page(source, held, text_pdf):
    _staged_pdf(source, "one", "", "three", build=text_pdf)
    _edit_manifest(held, normalized_by="0.9.0")
    source.body = text_pdf("one", "", "three more")

    assert refresh.refresh_slug("app")["detail"] == "0 new, 0 gone, 1 edited, 2 same"

    record = _record(held)
    [edit] = record["edited"]
    assert (edit["title"], edit["added"], edit["now"]) == ("p. 3", 1, "more")
    assert record["notes"] == ["1 page with no text: a change there is not seen."]


def test_a_pdf_whose_spreads_were_cut_was_cleaned_by_a_version(source, held, text_pdf):
    _staged_pdf(source, "one", "two", build=text_pdf)
    _edit_manifest(held, normalized_by="0.9.0", spreads_split=1)
    source.body = text_pdf("one", "2")

    assert "cleaned by pagespring 0.9.0" in _notes(source, held)


def test_a_pdf_whose_words_are_the_same_says_what_else_may_differ(source, held, text_pdf):
    _staged_pdf(source, "one", "two", build=text_pdf)
    source.body = text_pdf("one", "two") + b"% another file\n"

    assert _notes(source, held) == "No page's words changed, so only pictures or layout did."


def test_an_ingest_that_dies_before_the_new_file_lands_leaves_the_folder_as_it_was(
    source, held, monkeypatch
):
    source.body = _V2
    refresh.refresh_slug("app")
    freeze.freeze_slugs(["app"], reason="keep")
    before = {p.name: p.read_bytes() for p in held.iterdir()}
    source.body = _V1

    def die(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(orchestrate, "_stage_file", die)
    with pytest.raises(KeyboardInterrupt):
        orchestrate.run_ingest(_URL)

    assert {p.name: p.read_bytes() for p in held.iterdir()} == before


def test_a_record_that_cannot_be_written_never_stops_the_ingest(source, held, monkeypatch):
    def full(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(changes, "atomic_write_text", full)
    source.body = _V2

    assert refresh.refresh_slug("app")["detail"] == "1 new, 1 gone, 1 edited, 1 same"
    assert (held / "app.html").read_text(encoding="utf-8") == _V2
    assert manifest.read_manifest(held)["kept_raw"] is False


def _notes(source, held):
    refresh.refresh_slug("app")
    return " ".join(_record(held)["notes"])


def test_notes_say_the_old_copy_was_cleaned_by_another_version(source, held):
    _edit_manifest(held, normalized_by="0.9.0")
    source.body = _V2

    assert "cleaned by pagespring 0.9.0" in _notes(source, held)


def test_a_record_older_than_normalized_by_names_the_version_that_staged_it(source, held):
    m = json.loads((held / manifest.MANIFEST_NAME).read_text())
    del m["normalized_by"]
    m["pagespring_version"] = "0.7.0"
    (held / manifest.MANIFEST_NAME).write_text(json.dumps(m), encoding="utf-8")
    source.body = _V2

    assert "cleaned by pagespring 0.7.0" in _notes(source, held)
    assert _record(held)["was"]["normalized_by"] == "0.7.0"


def test_notes_say_which_crawl_fell_short(source, held):
    _edit_manifest(held, truncated=True)
    source.body, source.facts = _V2, {"pages": 3, "lost": 2}

    notes = _notes(source, held)

    assert "The new crawl lost 2 pages, so some gone pages" in notes
    assert "The old crawl stopped short, so some new pages" in notes
    assert counts(_record(held)).endswith("1 same, 2 not fetched")


def test_notes_say_the_old_copy_was_not_the_one_recorded(source, held):
    (held / "app.html").write_text(_V1.replace("two", "by hand"), encoding="utf-8")
    source.body = _V2

    assert "no longer matched its recorded hash" in _notes(source, held)
    assert _integrity.integrity(held, manifest.read_manifest(held)) == "intact"


def test_notes_say_the_text_before_the_first_page_changed(source, held):
    source.body = _V1.replace("<h1>App</h1>", "<h1>App 2</h1>")

    assert _notes(source, held) == "The text before the first page changed."


def test_notes_say_when_only_markup_changed(source, held):
    source.body = _V1.replace("<p>text</p>", '<p class="n">text</p>')

    assert _notes(source, held) == (
        "No page's words changed, so only pictures, addresses or markup did."
    )


@pytest.mark.parametrize("pages", [["a", "b", "c", "d"], ["a", "b"]], ids=["new", "gone"])
def test_no_note_says_only_markup_changed_when_a_page_came_or_went(source, held, pages):
    """A page added or removed is a change of words though no kept page has one."""
    source.body = _doc(*((key, f"<p>{key}</p>") for key in ("a", "b", "c")))
    refresh.refresh_slug("app")
    source.body = _doc(*((key, f"<p>{key}</p>") for key in pages))

    assert _notes(source, held) == ""


def test_the_refresh_line_counts_pages_at_a_new_address(source, held):
    source.body = _V1.replace("/b -->", "/moved -->")

    assert refresh.refresh_slug("app")["detail"] == (
        "0 new, 0 gone, 0 edited, 3 same (1 at a new address)"
    )


def test_notes_say_when_pages_only_changed_places(source, held):
    first, *rest = _V1.split("<!-- source: ")
    source.body = "<!-- source: ".join([first, *reversed(rest)])

    assert _notes(source, held) == "The pages kept from the old copy are in another order."


def _change(held, **fields):
    record = {
        "schema_version": 1,
        "compared_at": "2026-12-27T18:02:11Z",
        "pages_by": "source",
        "was": {"ingested_at": "2026-08-02T00:00:00Z", "normalized_by": "0.9.0", "pages": 175},
        "now": {"ingested_at": "2026-12-27T18:02:10Z", "normalized_by": "0.30.0", "pages": 176},
        "new": [{"page": "n", "title": "Brand new"}],
        "gone": [],
        "edited": [
            {"page": "x", "title": "Big", "added": 834, "removed": 0, "was": "", "now": "2.5.7"},
            {"page": "y", "title": "Small", "added": 6, "removed": 14, "was": "<<", "now": "up"},
        ],
        "same": 162,
        "moved": 2,
        "notes": ["A note."],
    }
    (held / CHANGES_NAME).write_text(json.dumps(record | fields), encoding="utf-8")


def test_changes_prints_the_record(source, held):
    _change(held)

    r = runner.invoke(app, ["changes", "App"])

    assert r.exit_code == 0
    assert r.stdout.splitlines() == [
        "app: replaced 2026-12-27. Was 175 pages (staged 2026-08-02 by 0.9.0), now 176.",
        "A note.",
        "",
        "new (1)",
        "  Brand new",
        "gone (0)",
        "edited (2), largest first:",
        '  +834   −0  Big — "" → "2.5.7"',
        '    +6  −14  Small — "<<" → "up"',
        "162 pages the same (2 at a new address)",
    ]


def test_changes_counts_one_page_and_an_unknown_number(source, held):
    was = {"ingested_at": None, "normalized_by": "0.9.0", "pages": 1}
    _change(held, was=was, now=was | {"pages": None}, same=1, moved=0, edited=[], notes=[])

    said = runner.invoke(app, ["changes", "app"]).stdout.splitlines()

    assert "Was 1 page (staged on an unknown date by 0.9.0), now an unknown number" in said[0]
    assert said[-2:] == ["edited (0)", "1 page the same"]


def test_changes_prints_why_copies_were_not_compared(source, held):
    source.kind, source.body = "markdown", "# App\n"
    refresh.refresh_slug("app")

    r = runner.invoke(app, ["changes", "app"])

    assert r.exit_code == 0
    [line] = r.stdout.splitlines()
    assert line.endswith("Not compared: the old copy is html and the new one markdown")


@pytest.mark.parametrize(
    "slug, said",
    [
        (
            "app",
            "app has no change record: one is written when a refresh, or an ingest from the same",
        ),
        ("nosuch", "no readable manifest for nosuch"),
        ("..", "empty slug"),
    ],
)
def test_changes_with_nothing_to_show_exits_2(source, held, slug, said):
    r = runner.invoke(app, ["changes", slug])

    assert r.exit_code == 2
    assert said in r.stderr


@pytest.mark.parametrize("text", ["{", "[]", "{}", '{"schema_version": 1, "compared": false}'])
def test_changes_refuses_a_record_it_cannot_read(source, held, text):
    (held / CHANGES_NAME).write_text(text, encoding="utf-8")

    r = runner.invoke(app, ["changes", "app"])

    assert r.exit_code == 2
    assert "cannot be read" in r.stderr


def test_status_of_a_folder_with_no_manifest_names_the_manual_not_a_record(source, held):
    source.body = _V2
    refresh.refresh_slug("app")
    (held / manifest.MANIFEST_NAME).unlink()

    assert "app.html" in runner.invoke(app, ["status"]).stdout
