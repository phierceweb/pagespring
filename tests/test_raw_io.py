"""raw_io: page text in raw/ is gzipped on write and read the same as a plain page."""

import gzip
import random
import subprocess

import pytest

from pagespring import raw_io

_TEXTS = ["", "<p>page</p>", "café — \U0001f600\n" * 50, "line\r\nend\r\n", "a\rb\n"]


@pytest.mark.parametrize("text", _TEXTS)
def test_a_written_page_reads_back_as_a_plain_one_does(tmp_path, text):
    """Line endings read as ``read_text`` reads them, so a page reads alike in either form."""
    path = raw_io.write_page(tmp_path, "0001-a.html", text)
    plain = tmp_path / "0001-a.html"
    plain.write_text(text, encoding="utf-8")

    assert path == tmp_path / "0001-a.html.gz"
    assert raw_io.read_page(path) == plain.read_text(encoding="utf-8") == raw_io.read_page(plain)


@pytest.mark.parametrize("text", _TEXTS)
def test_an_independent_decoder_returns_the_input(tmp_path, text):
    path = raw_io.write_page(tmp_path, "0001-a.md", text)

    out = subprocess.run(["gzip", "-dc", str(path)], capture_output=True, check=True).stdout
    assert out.decode("utf-8") == text


def test_a_plain_page_reads_the_same_as_a_gzipped_one(tmp_path):
    (tmp_path / "0001-a.html").write_text("<p>plain</p>", encoding="utf-8")
    raw_io.write_page(tmp_path, "0002-b.html", "<p>plain</p>")

    assert {raw_io.read_page(p) for p in raw_io.pages(tmp_path, "*.html")} == {"<p>plain</p>"}


def test_two_writes_of_one_text_are_byte_identical(tmp_path):
    a = raw_io.write_page(tmp_path / "a", "0001-x.html", "same text" * 100)
    b = raw_io.write_page(tmp_path / "b", "0001-x.html", "same text" * 100)

    assert a.read_bytes() == b.read_bytes()


def test_a_write_creates_its_directory_and_replaces_a_page(tmp_path):
    raw = tmp_path / "raw"
    raw_io.write_page(raw, "0001-a.html", "old")
    raw_io.write_page(raw, "0001-a.html", "new")

    assert raw_io.read_page(raw / "0001-a.html.gz") == "new"
    assert [p.name for p in raw.iterdir()] == ["0001-a.html.gz"]


def test_a_mixed_directory_lists_in_logical_name_order(tmp_path):
    rng = random.Random(7)
    names = [f"{i:04d}-p.html" for i in range(40)]
    for name in rng.sample(names, len(names)):
        if rng.random() < 0.5:
            raw_io.write_page(tmp_path, name, name)
        else:
            (tmp_path / name).write_text(name, encoding="utf-8")

    listed = raw_io.pages(tmp_path, "*.html")
    assert [raw_io.logical_name(p) for p in listed] == names
    assert [raw_io.read_page(p) for p in listed] == names


def test_the_plain_file_wins_when_both_exist(tmp_path):
    raw_io.write_page(tmp_path, "0001-a.html", "compressed")
    (tmp_path / "0001-a.html").write_text("plain", encoding="utf-8")

    assert raw_io.pages(tmp_path, "*.html") == [tmp_path / "0001-a.html"]
    assert raw_io.find(tmp_path, "0001-a.html") == tmp_path / "0001-a.html"


def test_find_names_a_gzipped_page_by_its_logical_name(tmp_path):
    raw_io.write_page(tmp_path, "welcome.html", "w")

    assert raw_io.find(tmp_path, "welcome.html") == tmp_path / "welcome.html.gz"
    assert raw_io.find(tmp_path, "missing.html") is None


def test_pages_matches_only_the_pattern_given(tmp_path):
    raw_io.write_page(tmp_path, "0001-a.html", "a")
    raw_io.write_page(tmp_path, "0002-b.md", "b")
    (tmp_path / "book-tree.json").write_text("{}", encoding="utf-8")

    assert [p.name for p in raw_io.pages(tmp_path, "*.html")] == ["0001-a.html.gz"]
    assert [p.name for p in raw_io.pages(tmp_path, "*.md")] == ["0002-b.md.gz"]


@pytest.mark.parametrize(
    ("name", "logical", "stem"),
    [
        ("0001-a.html.gz", "0001-a.html", "0001-a"),
        ("0001-a.html", "0001-a.html", "0001-a"),
        ("welcome.md.gz", "welcome.md", "welcome"),
        ("notes.gz.html", "notes.gz.html", "notes.gz"),
    ],
)
def test_logical_name_and_stem_ignore_the_gzip_suffix(tmp_path, name, logical, stem):
    assert raw_io.logical_name(tmp_path / name) == logical
    assert raw_io.logical_stem(tmp_path / name) == stem


@pytest.mark.parametrize(
    ("name", "data"),
    [("bad.html.gz", gzip.compress(b"ok \xff", mtime=0)), ("bad.html", b"ok \xff")],
)
def test_read_page_passes_errors_through(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)

    with pytest.raises(UnicodeDecodeError):
        raw_io.read_page(tmp_path / name)
    assert raw_io.read_page(tmp_path / name, errors="replace") == "ok �"


def test_a_page_is_written_with_a_zero_mtime(tmp_path):
    path = raw_io.write_page(tmp_path, "0001-a.html", "x")

    assert path.read_bytes()[4:8] == b"\0\0\0\0"
