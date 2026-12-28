"""A held picture is reused by the id its address and its file name share, with no request, when the
pattern's ``image_id`` gives one."""

import hashlib

import pytest

from pagespring import _image_cache, http, images, manifest
from pagespring.config import cfg
from pagespring.localize import localize_images

_WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 body"
_PNG = b"\x89PNG\r\n\x1a\n" + b"pngbody"
_A, _B = "a" * 40, "b" * 40
_OLD = "https://openstax.org/apps/image-cdn/v1/f=webp/apps/archive/20260407.195030/resources"
_NEW = "https://openstax.org/apps/image-cdn/v1/f=webp/apps/archive/20260604.144757/resources"


@pytest.fixture(autouse=True)
def _no_requests(monkeypatch):
    def refuse(url, **kwargs):
        raise AssertionError(f"asked the server for {url}")

    monkeypatch.setattr(http, "not_modified", refuse)
    monkeypatch.setattr(http, "fetch_bytes_meta", refuse)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)


def _tail_id(url):
    tail = url.rsplit("/", 1)[-1]
    return tail if len(tail) == 40 else None


def _held(slug_dir, files, *refs):
    (slug_dir / "images").mkdir()
    for name, data in files.items():
        (slug_dir / "images" / name).write_bytes(data)
    doc = slug_dir / "book.html"
    doc.write_text("".join(f'<img src="{ref}">\n' for ref in refs), encoding="utf-8")
    return doc


def _record(local, url, data):
    return {
        "local": local,
        "source_url": url,
        "etag": '"e"',
        "last_modified": None,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }


def _reuse(doc):
    return _image_cache.reuse_unchanged(doc, doc.parent, image_id=_tail_id)


def test_a_held_picture_with_no_record_is_reused_and_none_is_written(tmp_path):
    doc = _held(tmp_path, {f"{_A}.webp": _WEBP}, f"{_NEW}/{_A}")

    assert _reuse(doc) == 1

    assert doc.read_text(encoding="utf-8") == f'<img src="images/{_A}.webp">\n'
    assert not (tmp_path / images.SIDECAR_NAME).exists()


def test_a_name_taken_download_is_reused(tmp_path):
    doc = _held(tmp_path, {f"{_A}-2.webp": _WEBP}, f"{_NEW}/{_A}")

    assert _reuse(doc) == 1
    assert f"images/{_A}-2.webp" in doc.read_text(encoding="utf-8")


def test_a_recorded_picture_at_an_earlier_address_is_reused_and_keeps_its_record(tmp_path):
    doc = _held(tmp_path, {f"{_A}.webp": _WEBP}, f"{_NEW}/{_A}")
    record = _record(f"{_A}.webp", f"{_OLD}/{_A}", _WEBP)
    images.write_sidecar(tmp_path, [record])

    assert _reuse(doc) == 1
    assert images.read_sidecar(tmp_path) == [record]


def test_a_recorded_picture_at_its_own_address_is_not_asked_about(tmp_path):
    doc = _held(tmp_path, {f"{_A}.webp": _WEBP}, f"{_NEW}/{_A}")
    images.write_sidecar(tmp_path, [_record(f"{_A}.webp", f"{_NEW}/{_A}", _WEBP)])

    assert _reuse(doc) == 1


def test_a_picture_with_a_long_description_is_reused(tmp_path):
    doc = _held(tmp_path, {f"{_A}.webp": _WEBP}, f"{_NEW}/{_A}")
    tag = f'<img alt="{"word " * 600}" src="'
    doc.write_text(doc.read_text(encoding="utf-8").replace('<img src="', tag), encoding="utf-8")
    assert images.remote_image_urls(doc) == []

    assert _reuse(doc) == 1
    assert _image_cache.prune_orphans(doc, tmp_path) == 0


@pytest.mark.parametrize(
    "files",
    [
        {},
        {f"{_B}.webp": _WEBP},
        {f"{_A}.webp": _WEBP, f"{_A}-2.webp": _WEBP},
        {f"{_A}.webp": _WEBP, f"{_A}.png": _PNG},
        {f"{_A}.webp": _PNG},
        {f"{_A}.webp": b"<html>sign in</html>"},
        {f"{_A}.webp": b""},
        {f"{_A}-x2.webp": _WEBP},
    ],
    ids=["none", "other-id", "two", "two-types", "wrong-type", "page", "empty", "not-a-suffix"],
)
def test_a_ref_without_exactly_one_whole_file_stays_remote(tmp_path, files):
    doc = _held(tmp_path, files, f"{_NEW}/{_A}")
    before = doc.read_text(encoding="utf-8")

    assert _reuse(doc) == 0
    assert doc.read_text(encoding="utf-8") == before


def test_a_file_that_no_longer_matches_its_record_is_not_reused(tmp_path):
    doc = _held(tmp_path, {f"{_A}.webp": _WEBP + b"cut"}, f"{_NEW}/{_A}")
    images.write_sidecar(tmp_path, [_record(f"{_A}.webp", f"{_OLD}/{_A}", _WEBP)])

    assert _reuse(doc) == 0


def test_an_address_without_an_id_goes_on_as_before(tmp_path, monkeypatch):
    url = "https://openstax.org/figure.png"
    doc = _held(tmp_path, {f"{_A}.webp": _WEBP, "figure.png": _PNG}, f"{_NEW}/{_A}", url)
    images.write_sidecar(tmp_path, [_record("figure.png", url, _PNG)])
    asked = []
    monkeypatch.setattr(http, "not_modified", lambda u, **k: asked.append(u) or True)

    assert _reuse(doc) == 2
    assert asked == [url]


def test_localize_takes_the_openstax_id_and_a_failed_download_costs_no_held_picture(
    tmp_path, monkeypatch
):
    """The reuse settles a held picture's ref before any download, so the orphan sweep keeps it."""
    monkeypatch.setattr(cfg, "INCOMING_DIR", str(tmp_path))
    slug_dir = tmp_path / "book"
    slug_dir.mkdir()
    doc = _held(slug_dir, {f"{_A}.webp": _WEBP}, f"{_NEW}/{_A}", f"{_NEW}/{_B}")
    manifest.write_manifest(
        slug_dir,
        manifest.build_manifest(
            source_url="https://openstax.org/books/book",
            pattern="openstax",
            slug="book",
            kind="html",
            deliverable="book.html",
            pages=1,
            size_bytes=doc.stat().st_size,
            sha256=manifest.sha256_file(doc),
            images=0,
            ingested_at="2026-12-27T00:00:00Z",
        ),
    )

    def failing(url, **kwargs):
        raise TimeoutError("no network")

    monkeypatch.setattr(http, "fetch_bytes_meta", failing)

    result = localize_images("book")

    assert (result["reused"], result["localized"], result["pruned"]) == (1, 0, 0)
    assert result["remaining"] == 1
    assert (slug_dir / "images" / f"{_A}.webp").is_file()
