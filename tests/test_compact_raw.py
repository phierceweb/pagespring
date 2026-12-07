"""compact-raw: gzip a kept raw's plain page text in place, leaving the deliverable and manifest."""

import gzip
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pagespring import compact, manifest, orchestrate, raw_io, renormalize
from pagespring.base import AcquireResult
from pagespring.cli import app


@pytest.fixture(autouse=True)
def _incoming_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrate.cfg, "INCOMING_DIR", str(tmp_path / "incoming"))


def _plain_raw(raw: Path) -> dict[str, bytes]:
    """A raw as an earlier version kept it: plain pages beside files that stay plain."""
    raw.mkdir(parents=True)
    for n in range(3):
        (raw / f"{n:04d}-p.html").write_text(f"<section>page {n}\r\n</section>\n" * 40)
    (raw / "0003-q.md").write_text("# Q\n" * 40)
    (raw / "book-tree.json").write_text('{"contents": []}')
    (raw / "spec.yaml").write_text("openapi: 3.0.0\n")
    (raw / "manual.pdf").write_bytes(b"%PDF-1.7 body")
    (raw / "images").mkdir()
    (raw / "images" / "a.html").write_text("<p>not page text</p>")
    return {
        name: (raw / name).read_bytes()
        for name in ("book-tree.json", "spec.yaml", "manual.pdf", "images/a.html")
    }


def test_compress_dir_gzips_page_text_and_leaves_the_rest(tmp_path):
    raw = tmp_path / "raw"
    kept = _plain_raw(raw)
    (raw / "0004-r.mdx").write_text("# R\n" * 40)
    before = {p.name: raw_io.read_page(p) for p in raw_io.pages(raw, "*.html")}
    plain_bytes = sum(
        p.stat().st_size for p in raw.iterdir() if p.suffix in (".html", ".md", ".mdx")
    )

    files, saved = raw_io.compress_dir(raw)

    assert files == 5
    gz_bytes = sum(p.stat().st_size for p in raw.glob("*.gz"))
    assert saved == plain_bytes - gz_bytes > 0
    assert sorted(p.name for p in raw.glob("*.gz")) == [
        "0000-p.html.gz",
        "0001-p.html.gz",
        "0002-p.html.gz",
        "0003-q.md.gz",
        "0004-r.mdx.gz",
    ]
    assert not [p for p in raw.iterdir() if p.suffix in (".html", ".md", ".mdx")]
    assert {p.name: raw_io.read_page(p) for p in raw_io.pages(raw, "*.html")} == {
        f"{k}.gz": v for k, v in before.items()
    }
    assert {name: (raw / name).read_bytes() for name in kept} == kept


def test_a_second_run_compresses_nothing(tmp_path):
    raw = tmp_path / "raw"
    _plain_raw(raw)
    raw_io.compress_dir(raw)

    assert raw_io.compress_dir(raw) == (0, 0)


def test_an_interrupt_between_write_and_unlink_still_reads_and_a_rerun_completes(
    tmp_path, monkeypatch
):
    raw = tmp_path / "raw"
    _plain_raw(raw)
    texts = [raw_io.read_page(p) for p in raw_io.pages(raw, "*.html")]
    real_unlink = Path.unlink

    def killed(self, *a, **k):
        if self.name == "0001-p.html":
            raise KeyboardInterrupt
        return real_unlink(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", killed)
    with pytest.raises(KeyboardInterrupt):
        raw_io.compress_dir(raw)
    monkeypatch.setattr(Path, "unlink", real_unlink)

    assert (raw / "0001-p.html").exists() and (raw / "0001-p.html.gz").exists()
    assert [raw_io.read_page(p) for p in raw_io.pages(raw, "*.html")] == texts

    raw_io.compress_dir(raw)
    assert not list(raw.glob("*.html"))
    assert [raw_io.read_page(p) for p in raw_io.pages(raw, "*.html")] == texts


def test_a_gz_left_without_its_plain_twin_is_not_rewritten(tmp_path):
    raw = tmp_path / "raw"
    path = raw_io.write_page(raw, "0000-p.html", "x")
    mtime = path.stat().st_mtime_ns

    assert raw_io.compress_dir(raw) == (0, 0)
    assert path.stat().st_mtime_ns == mtime


class _Legacy:
    """Writes its raw plain, as an earlier version did."""

    name = "fake"
    single_fetch = False
    opt_in = False

    def match(self, url):
        return True

    def acquire(self, url, workdir):
        raw = workdir / "raw"
        _plain_raw(raw)
        return AcquireResult(raw_dir=raw, kind="html", slug="app", pages=4)

    def normalize(self, acq, workdir):
        out = workdir / f"{acq.slug}.html"
        out.write_text("".join(raw_io.read_page(p) for p in raw_io.pages(acq.raw_dir, "*.html")))
        return out


def _ingest(monkeypatch, pattern=None, **kw):
    p = pattern or _Legacy()
    monkeypatch.setattr(orchestrate, "classify", lambda url: p)
    monkeypatch.setattr(renormalize, "pattern_by_name", lambda name: p)
    orchestrate.run_ingest("https://docs.example.com/", keep_raw=True, **kw)


def test_compacting_a_slug_leaves_its_deliverable_and_manifest_and_replays_unchanged(
    tmp_path, monkeypatch
):
    _ingest(monkeypatch)
    slug = tmp_path / "incoming" / "app"
    deliverable, record = (slug / "app.html").read_bytes(), (slug / "manifest.json").read_bytes()

    res = compact.compact_slug("app")

    assert (res["status"], res["files"]) == ("compacted", 4)
    assert (slug / "app.html").read_bytes() == deliverable
    assert (slug / "manifest.json").read_bytes() == record
    assert renormalize.run_renormalize("app")["changed"] is False


def test_a_slug_without_raw_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrate, "classify", lambda url: _Legacy())
    orchestrate.run_ingest("https://docs.example.com/")

    assert compact.compact_slug("app")["status"] == "skipped"


def test_an_archive_slug_keeps_its_extracted_tree_plain(tmp_path, monkeypatch):
    _ingest(monkeypatch)
    slug = tmp_path / "incoming" / "app"
    m = manifest.read_manifest(slug)
    m["pattern"] = "archive_download"
    manifest.write_manifest(slug, m)

    res = compact.compact_slug("app")

    assert res["status"] == "skipped"
    assert len(list((slug / "raw").glob("*.html"))) == 3


def test_the_command_prints_one_line_per_slug(tmp_path, monkeypatch):
    _ingest(monkeypatch)
    (tmp_path / "incoming" / "bare").mkdir()

    out = CliRunner().invoke(app, ["compact-raw", "--all"])

    assert out.exit_code == 0, out.output
    lines = [line for line in out.output.splitlines() if line.startswith(("app:", "bare:"))]
    assert len(lines) == 2
    assert lines[0].startswith("app: 4 files compressed")
    assert lines[1] == "bare: skipped — no raw/"


def test_the_command_takes_slugs(tmp_path, monkeypatch):
    _ingest(monkeypatch)

    out = CliRunner().invoke(app, ["compact-raw", "app"])

    assert out.exit_code == 0, out.output
    assert "\napp: 4 files compressed" in f"\n{out.output}"
    assert gzip.decompress((tmp_path / "incoming" / "app" / "raw" / "0000-p.html.gz").read_bytes())


def test_the_command_needs_a_slug_or_all():
    out = CliRunner().invoke(app, ["compact-raw"])

    assert out.exit_code == 2
