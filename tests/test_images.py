"""Optional image localizer — download + re-point refs (mocked fetch)."""

import hashlib
import re
import urllib.error
from email.message import Message

import pytest
from pw_core.fetch import images as core_images

from pagespring import _image_cache, http, images

_PNG = b"\x89PNG\r\n\x1a\n" + b"pngbody"
_JPG = b"\xff\xd8\xff" + b"jpgbody"


def test_downloads_md_and_html_refs_dedups(tmp_path, monkeypatch):
    doc = tmp_path / "doc.md"
    doc.write_text(
        "# Doc\n\n"
        "![a](https://x.com/a.png)\n\n"
        '<img src="https://x.com/pics/b.jpg" alt="b">\n\n'
        "![again](https://x.com/a.png)\n",
        encoding="utf-8",
    )

    def fake_fetch_bytes(url, **kwargs):
        return url, (_PNG if url.endswith("a.png") else _JPG), _meta()

    monkeypatch.setattr(http, "fetch_bytes_meta", fake_fetch_bytes)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    n = images.download_images(doc, tmp_path / "images")

    assert n == 2  # the duplicate URL is fetched once
    assert sorted(p.name for p in (tmp_path / "images").glob("*")) == ["a.png", "b.jpg"]
    text = doc.read_text(encoding="utf-8")
    assert "](images/a.png)" in text
    assert 'src="images/b.jpg"' in text
    assert "https://x.com" not in text  # every remote ref rewritten


def test_no_images_is_noop(tmp_path):
    doc = tmp_path / "d.md"
    doc.write_text("# nothing to download here\n", encoding="utf-8")
    assert images.download_images(doc, tmp_path / "images") == 0
    assert not (tmp_path / "images").exists()


def test_extensionless_url_sniffed(tmp_path, monkeypatch):
    doc = tmp_path / "d.md"
    doc.write_text("![x](https://cdn.example/assets/abcd1234)\n", encoding="utf-8")
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta()))
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    n = images.download_images(doc, tmp_path / "images")

    assert n == 1
    saved = [p.name for p in (tmp_path / "images").glob("*")]
    assert saved == ["abcd1234.png"]  # extension sniffed from magic bytes
    assert "](images/abcd1234.png)" in doc.read_text(encoding="utf-8")


def test_resume_seeds_used_names_so_prior_run_not_clobbered(tmp_path, monkeypatch):
    """On a re-run, an already-local ref is left alone, and a NEW image whose name
    would collide with a prior run's file gets a suffix instead of overwriting it."""
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    (images_dir / "old.png").write_bytes(_PNG)  # from a prior run
    doc = tmp_path / "d.md"
    doc.write_text("![a](images/old.png)\n![b](https://other.com/old.png)\n", encoding="utf-8")
    fetched = []

    def fetch(url, **kwargs):
        fetched.append(url)
        return url, _JPG, _meta()

    monkeypatch.setattr(http, "fetch_bytes_meta", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    n = images.download_images(doc, images_dir)

    assert fetched == ["https://other.com/old.png"]  # the already-local ref not re-fetched
    assert n == 1
    assert (images_dir / "old.png").read_bytes() == _PNG  # prior file untouched
    assert (images_dir / "old-2.png").read_bytes() == _JPG  # new one suffixed
    text = doc.read_text(encoding="utf-8")
    assert "](images/old.png)" in text and "](images/old-2.png)" in text
    assert "https://other.com" not in text


def test_checkpoints_progress_during_run(tmp_path, monkeypatch):
    """Progress is written to the deliverable as it goes (so a killed big-book run
    keeps what it localized): by the 2nd fetch, the 1st image is already in the doc."""
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://x.com/1.png)\n![b](https://x.com/2.png)\n", encoding="utf-8")
    doc_states = []

    def fetch(url, **kwargs):
        doc_states.append(doc.read_text(encoding="utf-8"))  # doc state at each fetch
        return url, _PNG, _meta()

    monkeypatch.setattr(http, "fetch_bytes_meta", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    images.download_images(doc, tmp_path / "images", checkpoint_every=1)

    assert "](images/1.png)" in doc_states[1]  # 1st image checkpointed before 2nd fetch


def test_paces_between_images(tmp_path, monkeypatch):
    """One polite delay per download — a localize of a big book is still a crawl."""
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://x.com/1.png)\n![b](https://x.com/2.png)\n", encoding="utf-8")
    paced: list[float] = []
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta()))
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: paced.append(0.25))

    images.download_images(doc, tmp_path / "images")

    assert len(paced) == 2


def test_failed_download_keeps_remote_ref(tmp_path, monkeypatch):
    """An unfetchable image keeps its remote ref, so the doc still renders and the
    remaining-count tells the caller to re-run."""
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://x.com/gone.png)\n![b](https://x.com/ok.png)\n", encoding="utf-8")

    def fetch(url, **kwargs):
        if url.endswith("gone.png"):
            raise urllib.error.HTTPError(url, 404, "gone", Message(), None)
        return url, _PNG, _meta()

    monkeypatch.setattr(http, "fetch_bytes_meta", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert images.download_images(doc, tmp_path / "images") == 1
    text = doc.read_text(encoding="utf-8")
    assert "](https://x.com/gone.png)" in text
    assert "](images/ok.png)" in text
    assert len(images.remote_image_urls(doc)) == 1


def test_non_image_body_keeps_remote_ref(tmp_path, monkeypatch):
    """A 200 carrying a login interstitial instead of image bytes must fail the ref,
    not get saved under a guessed .png extension."""
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://x.com/login.png)\n![b](https://x.com/ok.png)\n", encoding="utf-8")

    def fetch(url, **kwargs):
        if url.endswith("login.png"):
            return url, b"<!DOCTYPE html><html><body>Sign in</body></html>", _meta()
        return url, _PNG, _meta()

    monkeypatch.setattr(http, "fetch_bytes_meta", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert images.download_images(doc, tmp_path / "images") == 1
    assert [p.name for p in (tmp_path / "images").glob("*")] == ["ok.png"]
    text = doc.read_text(encoding="utf-8")
    assert "](https://x.com/login.png)" in text
    assert "](images/ok.png)" in text
    assert len(images.remote_image_urls(doc)) == 1


def test_a_titled_ref_and_an_uppercase_src_are_localized(tmp_path, monkeypatch):
    doc = tmp_path / "d.md"
    doc.write_text(
        '![a](https://x.com/a.png "A title")\n\n<IMG SRC="https://x.com/b.png">\n', encoding="utf-8"
    )
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta()))
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert images.download_images(doc, tmp_path / "images") == 2
    text = doc.read_text(encoding="utf-8")
    assert '](images/a.png "A title")' in text and 'SRC="images/b.png"' in text
    assert images.download_images(doc, tmp_path / "images") == 0


def test_a_ref_with_an_unreadable_host_or_port_does_not_stop_the_pass(tmp_path, monkeypatch):
    doc = tmp_path / "d.md"
    doc.write_text(
        "![b](https://[x/b.png)\n![p](https://x.com:99999/p.png)\n![ok](https://x.com/ok.png)\n",
        encoding="utf-8",
    )
    fetched: list[str] = []

    def fetch(url, **kwargs):
        fetched.append(url)
        return url, _PNG, _meta()

    monkeypatch.setattr(http, "fetch_bytes_meta", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert images.download_images(doc, tmp_path / "images") == 1
    assert fetched == ["https://x.com/ok.png"]
    text = doc.read_text(encoding="utf-8")
    assert "](https://[x/b.png)" in text and "](https://x.com:99999/p.png)" in text
    assert "](images/ok.png)" in text


def test_remote_image_urls_ignores_localized(tmp_path):
    doc = tmp_path / "d.md"
    doc.write_text(
        '![a](https://x/1.png)\n![b](images/2.png)\n<img src="https://x/3.png">\n',
        encoding="utf-8",
    )
    assert len(images.remote_image_urls(doc)) == 2  # local images/2.png not counted


# --- image sidecar: per-image provenance so a refresh can skip unchanged images ---


def _meta(etag=None, last_modified=None):
    return {"etag": etag, "last_modified": last_modified}


def _refs_by_url(src: str, localized: str) -> dict[str, str]:
    """Each image line's decoded remote URL in ``src`` → the ref its line holds in ``localized``."""
    target = re.compile(r"\]\((\S+?)\)")
    return {
        images.decode_ref(target.search(a)[1]): target.search(b)[1]
        for a, b in zip(src.splitlines(), localized.splitlines(), strict=True)
        if target.search(a)
    }


def test_localize_writes_a_sidecar_with_per_image_provenance(tmp_path, monkeypatch):
    """localize erases the remote URL, so the sidecar is the only record a refresh can reuse."""
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://x.com/a.png)\n![b](https://x.com/b.jpg)\n", encoding="utf-8")

    def fetch(url, **kwargs):
        body = _PNG if url.endswith("a.png") else _JPG
        return (
            url,
            body,
            _meta(
                etag='"aaa"' if url.endswith("a.png") else None,
                last_modified="Wed, 01 Jul 2026 00:00:00 GMT",
            ),
        )

    monkeypatch.setattr(http, "fetch_bytes_meta", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    images.download_images(doc, tmp_path / "images")
    recs = images.read_sidecar(tmp_path)

    by_url = {r["source_url"]: r for r in recs}
    assert set(by_url) == {"https://x.com/a.png", "https://x.com/b.jpg"}
    a = by_url["https://x.com/a.png"]
    assert a["local"] == "a.png"
    assert a["etag"] == '"aaa"'
    assert a["last_modified"] == "Wed, 01 Jul 2026 00:00:00 GMT"
    assert a["sha256"] == hashlib.sha256(_PNG).hexdigest()
    assert a["bytes"] == len(_PNG)


def test_sidecar_merges_across_resumed_runs(tmp_path, monkeypatch):
    """localize is resumable; a second pass must not drop the first pass's records."""
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://x.com/a.png)\n![b](https://x.com/b.jpg)\n", encoding="utf-8")
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    def only_a(url, **kwargs):
        if url.endswith("b.jpg"):
            raise urllib.error.HTTPError(url, 500, "boom", Message(), None)
        return url, _PNG, _meta()

    monkeypatch.setattr(http, "fetch_bytes_meta", only_a)
    images.download_images(doc, tmp_path / "images")
    assert [r["source_url"] for r in images.read_sidecar(tmp_path)] == ["https://x.com/a.png"]

    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _JPG, _meta()))
    images.download_images(doc, tmp_path / "images")

    assert {r["source_url"] for r in images.read_sidecar(tmp_path)} == {
        "https://x.com/a.png",
        "https://x.com/b.jpg",
    }


def test_reuse_unchanged_rewrites_refs_without_downloading(tmp_path, monkeypatch):
    """The payoff: on a refreshed deliverable, an image whose URL is in the sidecar
    and whose server answers 304 is re-pointed at the local file — no download."""
    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "a.png").write_bytes(_PNG)
    images.write_sidecar(
        tmp_path,
        [
            {
                "local": "a.png",
                "source_url": "https://x.com/a.png",
                "etag": '"aaa"',
                "last_modified": None,
                "sha256": hashlib.sha256(_PNG).hexdigest(),
                "bytes": len(_PNG),
            }
        ],
    )
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://x.com/a.png)\n![n](https://x.com/new.png)\n", encoding="utf-8")

    probed = []

    def not_modified(url, *, etag, last_modified):
        probed.append(url)
        return url == "https://x.com/a.png"

    monkeypatch.setattr(http, "not_modified", not_modified)

    reused = _image_cache.reuse_unchanged(doc, tmp_path)

    assert reused == 1
    assert probed == ["https://x.com/a.png"]  # the unknown URL is not probed
    text = doc.read_text(encoding="utf-8")
    assert "](images/a.png)" in text
    assert "](https://x.com/new.png)" in text  # left for localize to fetch
    assert len(images.remote_image_urls(doc)) == 1


def test_reuse_unchanged_paces_every_probe_it_sends(tmp_path, monkeypatch):
    """A probe carrying validators is a request to the image host, paced like a
    download; a record with none skips the probe for a full fetch, paced the same."""
    imgs = tmp_path / "images"
    imgs.mkdir()
    records = []
    for name, etag in (("a.png", '"aaa"'), ("b.png", '"bbb"'), ("c.png", None)):
        (imgs / name).write_bytes(_PNG)
        records.append(
            {
                "local": name,
                "source_url": f"https://x.com/{name}",
                "etag": etag,
                "last_modified": None,
                "sha256": hashlib.sha256(_PNG).hexdigest(),
                "bytes": len(_PNG),
            }
        )
    images.write_sidecar(tmp_path, records)
    doc = tmp_path / "d.md"
    doc.write_text(
        "".join(f"![{r['local']}]({r['source_url']})\n" for r in records), encoding="utf-8"
    )
    events = []

    def not_modified(url, *, etag, last_modified):
        events.append(("probe", url))
        return etag is not None

    def fetch(url, **kwargs):
        events.append(("fetch", url))
        return url, _PNG, _meta()

    monkeypatch.setattr(http, "not_modified", not_modified)
    monkeypatch.setattr(http, "fetch_bytes_meta", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: events.append(("sleep", None)))

    _image_cache.reuse_unchanged(doc, tmp_path)

    assert events == [
        ("probe", "https://x.com/a.png"),
        ("sleep", None),
        ("probe", "https://x.com/b.png"),
        ("sleep", None),
        ("fetch", "https://x.com/c.png"),
        ("sleep", None),
    ]


def test_reuse_unchanged_does_not_corrupt_a_prefix_sibling_ref(tmp_path, monkeypatch):
    """Sizing variants make one URL a prefix of another; an unanchored replace mangles the longer."""
    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "pic.png").write_bytes(_PNG)
    (imgs / "pic-2.png").write_bytes(_JPG)
    images.write_sidecar(
        tmp_path,
        [
            {
                "local": "pic.png",
                "source_url": "https://cdn/pic.png",
                "etag": '"p1"',
                "last_modified": None,
                "sha256": hashlib.sha256(_PNG).hexdigest(),
                "bytes": len(_PNG),
            },
            {
                "local": "pic-2.png",
                "source_url": "https://cdn/pic.png?wid=1200",
                "etag": '"p2"',
                "last_modified": None,
                "sha256": hashlib.sha256(_JPG).hexdigest(),
                "bytes": len(_JPG),
            },
        ],
    )
    doc = tmp_path / "d.md"
    doc.write_text(
        '<img src="https://cdn/pic.png">\n<img src="https://cdn/pic.png?wid=1200">\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(http, "not_modified", lambda u, **k: True)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 2

    text = doc.read_text(encoding="utf-8")
    assert 'src="images/pic.png"' in text
    assert 'src="images/pic-2.png"' in text
    assert "images/pic.png?wid=1200" not in text
    assert len(images.remote_image_urls(doc)) == 0


def test_reuse_unchanged_probes_the_decoded_url(tmp_path, monkeypatch):
    """The sidecar is keyed by the decoded URL that was actually fetched, so probing
    the document's `&amp;`-escaped form could never match the stored validators."""
    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "i.png").write_bytes(_PNG)
    images.write_sidecar(
        tmp_path,
        [
            {
                "local": "i.png",
                "source_url": "https://cdn/i.png?a=1&wid=9",
                "etag": '"i1"',
                "last_modified": None,
                "sha256": hashlib.sha256(_PNG).hexdigest(),
                "bytes": len(_PNG),
            }
        ],
    )
    doc = tmp_path / "d.md"
    doc.write_text('<img src="https://cdn/i.png?a=1&amp;wid=9">\n', encoding="utf-8")

    probed = []

    def not_modified(url, *, etag, last_modified):
        probed.append(url)
        return url == "https://cdn/i.png?a=1&wid=9"

    monkeypatch.setattr(http, "not_modified", not_modified)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 1
    assert probed == ["https://cdn/i.png?a=1&wid=9"]
    assert 'src="images/i.png"' in doc.read_text(encoding="utf-8")
    assert len(images.remote_image_urls(doc)) == 0


def test_reuse_matches_a_record_for_a_ref_with_a_bare_legacy_name(tmp_path, monkeypatch):
    """The sidecar keys on the URL as fetched, and a bare ``&reg=`` was fetched as written."""
    url = "https://cdn.example/i.png?v=1&reg=us"
    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "i.png").write_bytes(_PNG)
    images.write_sidecar(
        tmp_path,
        [
            {
                "local": "i.png",
                "source_url": url,
                "etag": '"i1"',
                "last_modified": None,
                "sha256": hashlib.sha256(_PNG).hexdigest(),
                "bytes": len(_PNG),
            }
        ],
    )
    doc = tmp_path / "d.md"
    doc.write_text(f"![a]({url})\n", encoding="utf-8")

    probed = []

    def not_modified(u, *, etag, last_modified):
        probed.append(u)
        return True

    monkeypatch.setattr(http, "not_modified", not_modified)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 1
    assert probed == [url]
    assert "](images/i.png)" in doc.read_text(encoding="utf-8")
    assert len(images.remote_image_urls(doc)) == 0


def _cached(tmp_path, local, url, data, *, etag='"old"'):
    """A localized image on disk, its sidecar record, and a doc whose ref is remote again."""
    imgs = tmp_path / "images"
    imgs.mkdir(exist_ok=True)
    (imgs / local).write_bytes(data)
    record = {
        "local": local,
        "source_url": url,
        "etag": etag,
        "last_modified": None,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }
    images.write_sidecar(tmp_path, [record])
    doc = tmp_path / "d.md"
    doc.write_text(f"![i]({url})\n", encoding="utf-8")
    return doc, record


def _unreachable(url, **kwargs):
    raise urllib.error.URLError("temporary failure in name resolution")


def test_reuse_unchanged_refreshes_a_changed_image_in_place(tmp_path, monkeypatch):
    """New bytes at an unchanged URL take the cached file's name and record."""
    doc, _rec = _cached(tmp_path, "banner.png", "https://x.com/banner.png", _PNG)
    fresh = _PNG + b"-v2"
    monkeypatch.setattr(http, "not_modified", lambda u, **k: False)
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, fresh, _meta(etag='"new"')))
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 1

    assert (tmp_path / "images" / "banner.png").read_bytes() == fresh
    assert "](images/banner.png)" in doc.read_text(encoding="utf-8")
    [rec] = images.read_sidecar(tmp_path)
    assert rec["etag"] == '"new"'
    assert rec["sha256"] == hashlib.sha256(fresh).hexdigest()
    assert rec["bytes"] == len(fresh)


@pytest.mark.parametrize("etag", ['"old"', None], ids=["probe-failed", "no-validators"])
def test_reuse_unchanged_keeps_the_cached_image_when_its_source_is_unreachable(
    tmp_path, monkeypatch, etag
):
    """The probe answers False for a network error too, and a tokened URL may not come back."""
    doc, rec = _cached(tmp_path, "fig.png", "https://x.com/fig.png?token=t", _PNG, etag=etag)
    monkeypatch.setattr(http, "not_modified", lambda u, **k: False)
    monkeypatch.setattr(http, "fetch_bytes_meta", _unreachable)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 0

    assert (tmp_path / "images" / "fig.png").read_bytes() == _PNG
    assert images.read_sidecar(tmp_path) == [rec]
    assert len(images.remote_image_urls(doc)) == 1  # still pending, so a later pass retries it


@pytest.mark.parametrize("code", [404, 410])
def test_reuse_unchanged_points_at_the_cached_image_when_its_source_is_gone(
    tmp_path, monkeypatch, code
):
    """A ref whose source is gone for good would otherwise stay remote on every pass."""
    doc, rec = _cached(tmp_path, "fig.png", "https://x.com/fig.png", _PNG)

    def gone(url, **kwargs):
        raise urllib.error.HTTPError(url, code, "gone", Message(), None)

    monkeypatch.setattr(http, "not_modified", lambda u, **k: False)
    monkeypatch.setattr(http, "fetch_bytes_meta", gone)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 1

    assert (tmp_path / "images" / "fig.png").read_bytes() == _PNG
    assert "](images/fig.png)" in doc.read_text(encoding="utf-8")
    assert images.read_sidecar(tmp_path) == [rec]


@pytest.mark.parametrize("code", [403, 429, 500, 503])
def test_reuse_unchanged_leaves_a_ref_remote_when_its_source_may_come_back(
    tmp_path, monkeypatch, code
):
    doc, _rec = _cached(tmp_path, "fig.png", "https://x.com/fig.png", _PNG)

    def failing(url, **kwargs):
        raise urllib.error.HTTPError(url, code, "nope", Message(), None)

    monkeypatch.setattr(http, "not_modified", lambda u, **k: False)
    monkeypatch.setattr(http, "fetch_bytes_meta", failing)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 0
    assert len(images.remote_image_urls(doc)) == 1


def test_reuse_unchanged_keeps_the_cached_image_when_a_page_comes_back(tmp_path, monkeypatch):
    """An expired token often answers 200 with a login page rather than an error."""
    doc, rec = _cached(tmp_path, "fig.png", "https://x.com/fig.png", _PNG)
    monkeypatch.setattr(http, "not_modified", lambda u, **k: False)
    monkeypatch.setattr(
        http, "fetch_bytes_meta", lambda u, **k: (u, b"<html>sign in</html>", _meta())
    )
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 0

    assert (tmp_path / "images" / "fig.png").read_bytes() == _PNG
    assert images.read_sidecar(tmp_path) == [rec]


def test_reuse_unchanged_reuses_identical_bytes_from_a_server_without_validators(
    tmp_path, monkeypatch
):
    doc, _rec = _cached(tmp_path, "a.png", "https://x.com/a.png", _PNG, etag=None)
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta(etag='"e1"')))
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 1

    assert "](images/a.png)" in doc.read_text(encoding="utf-8")
    assert [r["etag"] for r in images.read_sidecar(tmp_path)] == ['"e1"']


def test_reuse_unchanged_leaves_a_format_change_to_the_localizer(tmp_path, monkeypatch):
    """An extensionless URL's name carries the sniffed type, so new bytes of another
    type belong under another name — the old file stays until they land."""
    doc, rec = _cached(tmp_path, "hero.png", "https://cdn.x.com/assets/hero", _PNG)
    monkeypatch.setattr(http, "not_modified", lambda u, **k: False)
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _JPG, _meta()))
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 0

    assert (tmp_path / "images" / "hero.png").read_bytes() == _PNG
    assert images.read_sidecar(tmp_path) == [rec]
    assert len(images.remote_image_urls(doc)) == 1


def test_reuse_unchanged_is_a_noop_without_a_sidecar(tmp_path):
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://x.com/a.png)\n", encoding="utf-8")
    assert _image_cache.reuse_unchanged(doc, tmp_path) == 0


def test_remote_image_urls_agrees_with_pw_cores_counter(tmp_path):
    """remote_image_urls uses a private pw-core matcher; pin it to the counter, not copied regexes."""
    doc = tmp_path / "d.md"
    doc.write_text(
        "![a](https://x/1.png)\n"
        "![dup](https://x/1.png)\n"
        '<img src="https://x/2.jpg">\n'
        "![local](images/3.png)\n"
        "![notimage](https://x/page.html)\n"
        "![ext-less](https://cdn.example/assets/abcd1234)\n",
        encoding="utf-8",
    )
    urls = images.remote_image_urls(doc)
    assert len(urls) == core_images.count_remote_images(doc.read_text(encoding="utf-8"))
    assert "https://x/1.png" in urls
    assert urls.count("https://x/1.png") == 1  # deduped
    assert "images/3.png" not in urls


def test_changed_image_replaces_in_place_instead_of_suffixing(tmp_path, monkeypatch):
    """The localizer claims names against the disk, so a download beside the stale file would add a
    suffix on every refresh."""
    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "banner.png").write_bytes(_PNG)
    images.write_sidecar(
        tmp_path,
        [
            {
                "local": "banner.png",
                "source_url": "https://x.com/banner.png",
                "etag": '"v1"',
                "last_modified": None,
                "sha256": hashlib.sha256(_PNG).hexdigest(),
                "bytes": len(_PNG),
            }
        ],
    )
    doc = tmp_path / "d.md"
    doc.write_text("![b](https://x.com/banner.png)\n", encoding="utf-8")

    monkeypatch.setattr(http, "not_modified", lambda u, **k: False)  # server: changed
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _JPG, _meta(etag='"v2"')))

    _image_cache.reuse_unchanged(doc, tmp_path)
    images.download_images(doc, imgs)

    assert sorted(p.name for p in imgs.glob("*")) == ["banner.png"]  # no banner-2
    assert (imgs / "banner.png").read_bytes() == _JPG  # replaced in place
    assert "](images/banner.png)" in doc.read_text(encoding="utf-8")
    rec = images.read_sidecar(tmp_path)[0]
    assert rec["etag"] == '"v2"'


def test_prune_orphans_deletes_unreferenced_files_and_records(tmp_path):
    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "used.png").write_bytes(_PNG)
    (imgs / "gone.png").write_bytes(_JPG)
    images.write_sidecar(
        tmp_path,
        [
            {
                "local": "used.png",
                "source_url": "https://x/u.png",
                "etag": None,
                "last_modified": None,
                "sha256": "a",
                "bytes": 1,
            },
            {
                "local": "gone.png",
                "source_url": "https://x/g.png",
                "etag": None,
                "last_modified": None,
                "sha256": "b",
                "bytes": 1,
            },
        ],
    )
    doc = tmp_path / "d.md"
    doc.write_text("![u](images/used.png)\n", encoding="utf-8")

    pruned = _image_cache.prune_orphans(doc, tmp_path)

    assert pruned == 1
    assert sorted(p.name for p in imgs.glob("*")) == ["used.png"]
    assert [r["local"] for r in images.read_sidecar(tmp_path)] == ["used.png"]


def _record(local, url):
    return {
        "local": local,
        "source_url": url,
        "etag": None,
        "last_modified": None,
        "sha256": "s",
        "bytes": 1,
    }


def test_prune_orphans_keeps_only_the_files_a_remote_ref_could_still_settle_on(tmp_path):
    """A re-ingest stages every ref remote again: what the sidecar records for a remote URL stays,
    while a file merely named after one goes, since the localizer never reuses it."""
    imgs = tmp_path / "images"
    imgs.mkdir()
    for name in ("a.png", "rec.png", "b.png", "b-2.png", "c.jpg", "d.gif"):
        (imgs / name).write_bytes(_PNG)
    images.write_sidecar(tmp_path, [_record("rec.png", "https://x.com/r?w=1&h=2")])
    doc = tmp_path / "d.md"
    doc.write_text(
        "![a](images/a.png)\n![r](https://x.com/r?w=1&amp;h=2)\n"
        "![b](https://x.com/b.png)\n![c](https://cdn.x.com/c)\n",
        encoding="utf-8",
    )

    assert _image_cache.prune_orphans(doc, tmp_path) == 4

    assert sorted(p.name for p in imgs.glob("*")) == ["a.png", "rec.png"]


def test_one_dead_remote_ref_does_not_stop_the_sweep(tmp_path):
    """Leftovers are pruned while a ref that never localizes stays remote."""
    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "used.png").write_bytes(_PNG)
    (imgs / "used-2.png").write_bytes(_PNG)
    images.write_sidecar(
        tmp_path,
        [_record("used.png", "https://x.com/old"), _record("used-2.png", "https://x.com/u.png")],
    )
    doc = tmp_path / "d.md"
    doc.write_text("![u](images/used-2.png)\n![dead](https://x.com/dead.png)\n", encoding="utf-8")

    assert _image_cache.prune_orphans(doc, tmp_path) == 1

    assert [p.name for p in imgs.glob("*")] == ["used-2.png"]
    assert [r["local"] for r in images.read_sidecar(tmp_path)] == ["used-2.png"]


def test_two_urls_with_identical_bytes_get_separate_records(tmp_path, monkeypatch):
    """Joining by hash alone collapses same-byte files into one record, leaving the other untracked."""
    doc = tmp_path / "d.md"
    doc.write_text(
        "![a](https://x.com/logo.png)\n![b](https://y.com/banner.png)\n", encoding="utf-8"
    )
    monkeypatch.setattr(
        http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta(etag=f'"{u[-9:]}"'))
    )
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    images.download_images(doc, tmp_path / "images")

    recs = {r["source_url"]: r["local"] for r in images.read_sidecar(tmp_path)}
    assert recs == {
        "https://x.com/logo.png": "logo.png",
        "https://y.com/banner.png": "banner.png",
    }


def test_entity_escaped_url_is_decoded_before_fetching(monkeypatch):
    """The localizer hands back the attribute verbatim, ``&amp;`` included, and a CDN serves its
    default rendition for ``amp;wid``."""
    seen: list[str] = []

    def fake(url, **kwargs):
        seen.append(url)
        return url, b"\x89PNG\r\n\x1a\n", {"etag": None, "last_modified": None}

    monkeypatch.setattr(http, "fetch_bytes_meta", fake)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    fetcher = images._PacedFetcher()
    fetcher.get_bytes("https://s7.test/is/image/X/y?$png$&amp;jpegSize=200&amp;wid=1199")

    assert seen == ["https://s7.test/is/image/X/y?$png$&jpegSize=200&wid=1199"]
    assert "&amp;" not in fetcher.fetched[0][1]["source_url"]


@pytest.mark.parametrize(
    ("ref", "decoded"),
    [
        ("https://cdn.example/i.png?v=1&reg=us", "https://cdn.example/i.png?v=1&reg=us"),
        (
            "https://cdn.example/i.png?a=1&para=2&copy=3&not=4",
            "https://cdn.example/i.png?a=1&para=2&copy=3&not=4",
        ),
        ("https://cdn.example/i.png?a=1&amp;b=2", "https://cdn.example/i.png?a=1&b=2"),
        (
            "https://cdn.example/i.png?a=1&#38;b=2&#x26;c=3",
            "https://cdn.example/i.png?a=1&b=2&c=3",
        ),
        ("https://cdn.example/i.png?a=1&b=2", "https://cdn.example/i.png?a=1&b=2"),
        ("https://cdn.example/i.png?id=1&amp;reg=us", "https://cdn.example/i.png?id=1&reg=us"),
        ("https://cdn.example/i.png?a=1&copy2;b", "https://cdn.example/i.png?a=1&copy2;b"),
        ("https://cdn.example/i.png?a=1&notit;b", "https://cdn.example/i.png?a=1&notit;b"),
        ("https://cdn.example/i.png?a=1&amp;amp;b=2", "https://cdn.example/i.png?a=1&amp;b=2"),
        (
            "https://cdn.example/i.png?a=1&section=2&timestamp=3",
            "https://cdn.example/i.png?a=1&section=2&timestamp=3",
        ),
        ("https://cdn.example/i.png?a=1&quote=2", "https://cdn.example/i.png?a=1&quote=2"),
        ("https://cdn.example/i.png?a=1&#38b=2", "https://cdn.example/i.png?a=1&b=2"),
        ("https://cdn.example/i.png?a=1&#X26;b=2", "https://cdn.example/i.png?a=1&b=2"),
        ("https://cdn.example/i.png?a=1&#x26_x=2", "https://cdn.example/i.png?a=1&_x=2"),
        ("https://cdn.example/i.png?a=1&AMP;b=2", "https://cdn.example/i.png?a=1&b=2"),
        ("https://cdn.example/i.png?a=&#x2026;&b=&#X2F;", "https://cdn.example/i.png?a=…&b=/"),
        ("https://cdn.example/i.png?a=1&#0000000038;b=2", "https://cdn.example/i.png?a=1&b=2"),
        ("https://cdn.example/i.png?t=&frac12;&u=&hellip;", "https://cdn.example/i.png?t=½&u=…"),
    ],
)
def test_decode_ref_decodes_only_terminated_references(ref, decoded):
    assert images.decode_ref(ref) == decoded


@pytest.mark.parametrize(
    "ref",
    ["?x=&#" + "9" * 5000 + ";", "?a=1&#00000000038;b=2", "?a=1&#x0000000026;b=2"],
    ids=["5000-digits", "11-digit-decimal", "10-digit-hex"],
)
def test_a_numeric_reference_too_long_to_decode_stays_as_written(ref):
    assert images.decode_ref(f"https://cdn.example/i.png{ref}") == f"https://cdn.example/i.png{ref}"


def test_a_record_keyed_on_an_ascii_decoded_name_is_not_reused(tmp_path, monkeypatch):
    """A record keyed on ``"e=`` does not match the ref ``&quote=``, so that ref is fetched."""
    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "p.png").write_bytes(_PNG)
    old = {"local": "p.png", "source_url": 'https://cdn.example/p.png?a=1"e=2', "etag": '"e"'}
    old |= {"last_modified": None, "sha256": hashlib.sha256(_PNG).hexdigest(), "bytes": len(_PNG)}
    images.write_sidecar(tmp_path, [old])
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://cdn.example/p.png?a=1&quote=2)\n", encoding="utf-8")
    monkeypatch.setattr(http, "not_modified", lambda *a, **k: True)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 0


def test_local_name_decodes_as_the_fetch_does():
    bare = images.local_name("https://cdn.example/p.png?v=1&reg=us")
    assert bare == images.local_name("https://cdn.example/p.png?v=1&amp;reg=us")
    assert images.local_name("https://cdn.example/p.png?a=1&quote=2") != images.local_name(
        'https://cdn.example/p.png?a=1"e=2'
    )


def test_a_bare_legacy_entity_name_is_fetched_as_written(monkeypatch):
    """A bare ``&reg=`` is a query parameter in an HTML attribute; ``html.unescape`` reads ``®=``."""
    url = "https://cdn.example/i.png?v=1&reg=us"
    seen: list[str] = []

    def fake(u, **kwargs):
        seen.append(u)
        return u, b"\x89PNG\r\n\x1a\n", {"etag": None, "last_modified": None}

    monkeypatch.setattr(http, "fetch_bytes_meta", fake)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    fetcher = images._PacedFetcher()
    fetcher.get_bytes(url)

    assert seen == [url]
    assert fetcher.fetched[0][1]["source_url"] == url


def test_local_names_are_case_stable():
    """On a case-insensitive disk two names differing in case are one file, and a suffixed copy
    strands the other's ref."""
    assert images.local_name("https://x/Hero-Banner?$pjpeg$&wid=1920") == images.local_name(
        "https://x/hero-banner?$pjpeg$&wid=1920"
    )
    assert images.local_name("https://x/Panel.PNG") == "panel.png"


def test_query_only_different_urls_get_distinct_stable_names():
    a = images.local_name("https://cdn.example/servlet/image?id=101")
    b = images.local_name("https://cdn.example/servlet/image?id=102")
    assert a != b
    assert a == images.local_name("https://cdn.example/servlet/image?id=101")
    assert a.startswith("image-") and b.startswith("image-")


def test_a_query_less_name_is_unchanged():
    assert images.local_name("https://x.com/img/Photo.JPEG") == "photo.jpg"


def test_an_escaped_ampersand_names_the_image_as_its_decoded_url_does():
    """_PacedFetcher records the decoded URL, and the provenance tie-break re-derives the name."""
    assert images.local_name("https://x.com/p.png?a=1&amp;b=2") == images.local_name(
        "https://x.com/p.png?a=1&b=2"
    )


def test_same_byte_images_differing_only_in_query_are_both_recorded(tmp_path, monkeypatch):
    """Their proposed names differ, so the tie-break attributes each file."""
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta(etag='"e"')))
    doc = tmp_path / "d.md"
    doc.write_text(
        "![a](https://x.com/p.png?v=1)\n![b](https://x.com/p.png?v=2)\n", encoding="utf-8"
    )

    images.download_images(doc, tmp_path / "images")

    recorded = {r["source_url"]: r["local"] for r in images.read_sidecar(tmp_path)}
    assert set(recorded) == {"https://x.com/p.png?v=1", "https://x.com/p.png?v=2"}
    assert len(set(recorded.values())) == 2


@pytest.mark.parametrize(
    ("escaped", "decoded"),
    [
        ("&amp;reg=us", "&reg=us"),
        ("&amp;amp;x=1", "&amp;x=1"),
        ("&amp;lt;x=1", "&lt;x=1"),
        ("&reg=us", "&reg=us"),
    ],
)
def test_same_byte_escaped_refs_are_both_recorded(tmp_path, monkeypatch, escaped, decoded):
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta(etag='"e"')))
    monkeypatch.setattr(http, "not_modified", lambda *a, **k: True)
    src = (
        f"![a](https://cdn.example/p.png?id=1{escaped})\n"
        f"![b](https://cdn.example/p.png?id=2{escaped})\n"
    )
    doc = tmp_path / "d.md"
    doc.write_text(src, encoding="utf-8")

    images.download_images(doc, tmp_path / "images")
    localized = doc.read_text(encoding="utf-8")

    recorded = {r["source_url"]: r["local"] for r in images.read_sidecar(tmp_path)}
    assert set(recorded) == {
        f"https://cdn.example/p.png?id=1{decoded}",
        f"https://cdn.example/p.png?id=2{decoded}",
    }
    assert _refs_by_url(src, localized) == {u: f"images/{n}" for u, n in recorded.items()}
    doc.write_text(src, encoding="utf-8")
    assert _image_cache.reuse_unchanged(doc, tmp_path) == 2
    assert doc.read_text(encoding="utf-8") == localized


def test_a_markdown_ref_with_a_bare_legacy_name_is_localized_as_written(tmp_path, monkeypatch):
    seen: list[str] = []

    def fake(url, **kwargs):
        seen.append(url)
        return url, _PNG, _meta(etag='"e"')

    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    monkeypatch.setattr(http, "fetch_bytes_meta", fake)
    url = "https://cdn.example/p.png?v=1&section=2&reg=us"
    doc = tmp_path / "d.md"
    doc.write_text(f"![a]({url})\n", encoding="utf-8")

    images.download_images(doc, tmp_path / "images")

    assert seen == [url]
    assert [r["source_url"] for r in images.read_sidecar(tmp_path)] == [url]
    assert "images/" in doc.read_text(encoding="utf-8")


def test_existing_mixed_case_files_are_normalised_before_localize(tmp_path):
    """A mixed-case cached file is renamed lowercase along with its refs and
    record, before a download can land on it (see ``normalize_case``)."""
    slug_dir = tmp_path / "s"
    (slug_dir / "images").mkdir(parents=True)
    doc = slug_dir / "s.md"
    doc.write_text("![a](images/Panel_0001.jpg)\n![b](images/keep.png)\n", encoding="utf-8")
    (slug_dir / "images" / "Panel_0001.jpg").write_bytes(b"jpg")
    (slug_dir / "images" / "keep.png").write_bytes(b"png")
    images.write_sidecar(
        slug_dir,
        [
            {
                "local": "Panel_0001.jpg",
                "source_url": "https://x/Panel_0001.jpg",
                "etag": None,
                "last_modified": None,
                "sha256": "d" * 64,
                "bytes": 3,
            }
        ],
    )

    _image_cache.normalize_case(doc, slug_dir)

    assert (slug_dir / "images" / "panel_0001.jpg").is_file()
    assert "images/panel_0001.jpg" in doc.read_text(encoding="utf-8")
    assert "images/Panel_0001.jpg" not in doc.read_text(encoding="utf-8")
    assert images.read_sidecar(slug_dir)[0]["local"] == "panel_0001.jpg"
    assert (slug_dir / "images" / "keep.png").is_file()  # untouched


def test_provenance_does_not_claim_an_earlier_runs_identical_file(tmp_path, monkeypatch):
    """A logo reused elsewhere hashes like the earlier copy; claiming that file strands the new one."""
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    imgs = tmp_path / "images"
    doc = tmp_path / "d.md"

    # Run 1: x.com/logo.png -> images/logo.png
    doc.write_text("![a](https://x.com/logo.png)\n", encoding="utf-8")
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta(etag='"x"')))
    images.download_images(doc, imgs)
    assert (imgs / "logo.png").is_file()

    # Run 2: a different host serves the SAME bytes under a different name.
    doc.write_text("![b](https://y.com/zebra.png)\n", encoding="utf-8")
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta(etag='"y"')))
    images.download_images(doc, imgs)

    by_url = {r["source_url"]: r for r in images.read_sidecar(tmp_path)}
    assert by_url["https://x.com/logo.png"]["local"] == "logo.png", "earlier record rewritten"
    assert "https://y.com/zebra.png" in by_url, "this run's download went unrecorded"
    assert by_url["https://y.com/zebra.png"]["local"] != "logo.png", (
        "record attached to the earlier run's file"
    )
    assert (imgs / by_url["https://y.com/zebra.png"]["local"]).is_file()


def test_provenance_names_the_file_claimed_around_a_same_byte_file_already_there(
    tmp_path, monkeypatch
):
    """A bundled or unrecorded ``fig.png`` holding the same bytes is not this download's file."""
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "fig.png").write_bytes(_PNG)
    doc = tmp_path / "d.md"
    doc.write_text("![b](https://b.example/fig.png)\n", encoding="utf-8")
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta()))

    images.download_images(doc, imgs)

    [rec] = images.read_sidecar(tmp_path)
    assert rec["local"] == "fig-2.png"
    assert "](images/fig-2.png)" in doc.read_text(encoding="utf-8")


def test_provenance_claims_by_the_localizers_extension_list(tmp_path, monkeypatch):
    """``a.ico.foobar1`` names ``a.ico``: ``.ico`` is an image extension to the localizer only."""
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    doc = tmp_path / "d.md"
    doc.write_text("![i](https://cdn.example/a.ico.foobar1)\n", encoding="utf-8")
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta()))

    images.download_images(doc, tmp_path / "images")

    [rec] = images.read_sidecar(tmp_path)
    assert rec["local"] == "a.ico"
    assert "](images/a.ico)" in doc.read_text(encoding="utf-8")


def test_a_claim_naming_a_file_with_other_bytes_records_nothing(tmp_path, monkeypatch):
    """Should the claim ever disagree with the localizer, the file's hash keeps the pair out."""
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "other.png").write_bytes(_JPG)
    doc = tmp_path / "d.md"
    doc.write_text("![b](https://b.example/fig.png)\n", encoding="utf-8")
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta()))
    monkeypatch.setattr(images._PacedFetcher, "_claim", lambda self, url, data: "other.png")

    images.download_images(doc, imgs)

    assert images.read_sidecar(tmp_path) == []


def test_a_name_freed_by_a_dropped_cache_never_pairs_with_its_old_url(tmp_path, monkeypatch):
    """A new download under a name an older record still holds takes that name alone."""
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    imgs = tmp_path / "images"
    doc = tmp_path / "d.md"
    src = "![c](https://old.example/v1/fig.png)\n![b](https://cdn.example/v2/fig.png)\n"
    doc.write_text(src, encoding="utf-8")
    monkeypatch.setattr(
        http, "fetch_bytes_meta", lambda u, **k: (u, _PNG + u.encode(), _meta(etag='"e"'))
    )
    images.download_images(doc, imgs)

    def gone_or_served(url, **kwargs):
        if "old.example" in url:
            raise urllib.error.HTTPError(url, 404, "gone", Message(), None)
        return url, _PNG + url.encode(), _meta(etag='"e"')

    # A renormalize drops images/ and stages every ref remote again.
    for p in imgs.glob("*"):
        p.unlink()
    doc.write_text(src, encoding="utf-8")
    monkeypatch.setattr(http, "fetch_bytes_meta", gone_or_served)
    monkeypatch.setattr(http, "not_modified", lambda u, **k: False)
    images.download_images(doc, imgs)
    _image_cache.reuse_unchanged(doc, tmp_path)

    locals_ = [r["local"] for r in images.read_sidecar(tmp_path)]
    assert len(locals_) == len(set(locals_))
    assert "](https://old.example/v1/fig.png)" in doc.read_text(encoding="utf-8")


@pytest.mark.parametrize("answer", ["gone", "new-bytes"])
def test_a_record_whose_file_holds_other_bytes_is_never_reused(tmp_path, monkeypatch, answer):
    """A pass killed before it recorded leaves an older record on a file now holding another image."""
    doc, _rec = _cached(tmp_path, "fig.png", "https://old.example/fig.png", _PNG)
    other = _PNG + b"another figure"
    (tmp_path / "images" / "fig.png").write_bytes(other)

    def fetch(url, **kwargs):
        if answer == "gone":
            raise urllib.error.HTTPError(url, 404, "gone", Message(), None)
        return url, _PNG + b"-v2", _meta()

    monkeypatch.setattr(http, "not_modified", lambda u, **k: False)
    monkeypatch.setattr(http, "fetch_bytes_meta", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 0

    assert (tmp_path / "images" / "fig.png").read_bytes() == other
    assert "](https://old.example/fig.png)" in doc.read_text(encoding="utf-8")


def test_an_image_refreshed_by_a_killed_reuse_pass_still_settles_later(tmp_path, monkeypatch):
    """The record of a file refreshed in place is saved with it, not after the whole pass."""
    imgs = tmp_path / "images"
    imgs.mkdir()
    records = []
    for name in ("a", "b"):
        (imgs / f"{name}.png").write_bytes(_PNG + name.encode())
        records.append(
            {
                "local": f"{name}.png",
                "source_url": f"https://x.com/{name}.png",
                "etag": '"e"',
                "last_modified": None,
                "sha256": hashlib.sha256(_PNG + name.encode()).hexdigest(),
                "bytes": len(_PNG) + 1,
            }
        )
    images.write_sidecar(tmp_path, records)
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://x.com/a.png)\n![b](https://x.com/b.png)\n", encoding="utf-8")
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    def probe(url, **kwargs):
        if url.endswith("b.png"):
            raise KeyboardInterrupt
        return False

    monkeypatch.setattr(http, "not_modified", probe)
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG + b"new", _meta()))
    with pytest.raises(KeyboardInterrupt):
        _image_cache.reuse_unchanged(doc, tmp_path)

    def gone(url, **kwargs):
        raise urllib.error.HTTPError(url, 404, "gone", Message(), None)

    monkeypatch.setattr(http, "not_modified", lambda u, **k: False)
    monkeypatch.setattr(http, "fetch_bytes_meta", gone)
    _image_cache.reuse_unchanged(doc, tmp_path)

    assert "](images/a.png)" in doc.read_text(encoding="utf-8")


def test_provenance_guard_survives_a_corrupt_sidecar(tmp_path, monkeypatch):
    """Prior files are read from the directory: ``read_sidecar`` answers [] for a corrupt sidecar,
    exactly when the guard matters."""
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    imgs = tmp_path / "images"
    doc = tmp_path / "d.md"

    doc.write_text("![a](https://x.com/logo.png)\n", encoding="utf-8")
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta(etag='"x"')))
    images.download_images(doc, imgs)
    (tmp_path / images.SIDECAR_NAME).write_text('{"images": [', encoding="utf-8")

    doc.write_text("![b](https://y.com/zebra.png)\n", encoding="utf-8")
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta(etag='"y"')))
    images.download_images(doc, imgs)

    by_url = {r["source_url"]: r for r in images.read_sidecar(tmp_path)}
    rec = by_url.get("https://y.com/zebra.png")
    assert rec is not None, "this run's download went unrecorded"
    assert rec["local"] == "zebra.png", "record attached to the earlier run's file"
    assert (imgs / "zebra.png").is_file()


def test_same_byte_extensionless_query_images_are_recorded_and_reused(tmp_path, monkeypatch):
    """The localizer sniffs their extension onto the proposed name, so the tie-break must match the
    stem; unrecorded, every refresh re-downloads them onto ``-2`` names."""
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta(etag='"e"')))
    monkeypatch.setattr(http, "not_modified", lambda *a, **k: True)
    src = "![a](https://cdn.example/servlet/img?id=1)\n![b](https://cdn.example/servlet/img?id=2)\n"
    doc = tmp_path / "d.md"
    doc.write_text(src, encoding="utf-8")

    images.download_images(doc, tmp_path / "images")

    recorded = {r["source_url"]: r["local"] for r in images.read_sidecar(tmp_path)}
    assert recorded == {
        "https://cdn.example/servlet/img?id=1": images.local_name(
            "https://cdn.example/servlet/img?id=1"
        )
        + ".png",
        "https://cdn.example/servlet/img?id=2": images.local_name(
            "https://cdn.example/servlet/img?id=2"
        )
        + ".png",
    }
    doc.write_text(src, encoding="utf-8")
    assert _image_cache.reuse_unchanged(doc, tmp_path) == 2


@pytest.mark.parametrize(
    "urls",
    [
        ("https://x.example/one/img", "https://x.example/two/img"),
        (
            "https://a.example/logo.png",
            "https://b.example/logo.png",
            "https://c.example/l/logo.png",
        ),
    ],
    ids=["extensionless", "same-basename"],
)
@pytest.mark.parametrize("order", [1, -1], ids=["fetch-order", "reversed"])
def test_same_byte_images_saved_under_suffixed_names_are_recorded_and_reused(
    tmp_path, monkeypatch, urls, order
):
    """Each URL is recorded with the file its own ref points to, so a re-localize changes nothing."""
    urls = urls[::order]
    fetched: list[str] = []

    def fake(u, **kwargs):
        fetched.append(u)
        return u, _PNG, _meta(etag='"e"')

    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    monkeypatch.setattr(http, "fetch_bytes_meta", fake)
    monkeypatch.setattr(http, "not_modified", lambda *a, **k: True)
    src = "".join(f"![x]({u})\n" for u in urls)
    doc = tmp_path / "d.md"
    doc.write_text(src, encoding="utf-8")

    images.download_images(doc, tmp_path / "images")
    localized = doc.read_text(encoding="utf-8")
    names = sorted(p.name for p in (tmp_path / "images").iterdir())
    recorded = {r["source_url"]: f"images/{r['local']}" for r in images.read_sidecar(tmp_path)}
    assert recorded == _refs_by_url(src, localized)

    doc.write_text(src, encoding="utf-8")
    fetched.clear()
    assert _image_cache.reuse_unchanged(doc, tmp_path) == len(urls)
    images.download_images(doc, tmp_path / "images")
    assert fetched == []
    assert doc.read_text(encoding="utf-8") == localized
    assert sorted(p.name for p in (tmp_path / "images").iterdir()) == names


def test_an_interrupted_pass_never_records_one_url_with_anothers_file(tmp_path, monkeypatch):
    """A refetch writes into the recorded file, so a cross-paired record would overwrite the figure
    another ref shows."""
    a, b = "https://a.example/x.png", "https://b.example/x.png"
    served = {"https://z.example/z.png": b"\x89PNG\r\n\x1a\nz", a: _PNG, b: _PNG}

    def fake(u, **kwargs):
        if u == "https://c.example/c.png":
            raise KeyboardInterrupt
        return u, served[u], _meta(etag=f'"{len(served[u])}"')

    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    monkeypatch.setattr(http, "fetch_bytes_meta", fake)
    src = f"![z](https://z.example/z.png)\n![a]({a})\n![b]({b})\n![c](https://c.example/c.png)\n"
    doc = tmp_path / "d.md"
    doc.write_text(src, encoding="utf-8")
    with pytest.raises(KeyboardInterrupt):
        images.download_images(doc, tmp_path / "images", checkpoint_every=2)

    served[b] = b"\x89PNG\r\n\x1a\nB changed upstream"
    monkeypatch.setattr(http, "not_modified", lambda u, **k: u != b)
    _image_cache.reuse_unchanged(doc, tmp_path)
    served["https://c.example/c.png"] = b"\x89PNG\r\n\x1a\nc"
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, served[u], _meta()))
    images.download_images(doc, tmp_path / "images")
    _image_cache.prune_orphans(doc, tmp_path)

    shown = _refs_by_url(src, doc.read_text(encoding="utf-8"))
    assert (tmp_path / shown[a]).read_bytes() == _PNG
    assert (tmp_path / shown[b]).read_bytes() == served[b]


def test_a_killed_reuse_pass_leaves_the_deliverable_intact(tmp_path, monkeypatch):
    """A bare ``write_text`` truncates first, so a kill mid-rewrite would leave a partial manual."""
    import pw_foundation.utils.io as io_mod

    imgs = tmp_path / "images"
    imgs.mkdir()
    (imgs / "a.png").write_bytes(_PNG)
    images.write_sidecar(
        tmp_path,
        [
            {
                "local": "a.png",
                "source_url": "https://x.com/a.png",
                "etag": '"aaa"',
                "last_modified": None,
                "sha256": hashlib.sha256(_PNG).hexdigest(),
                "bytes": len(_PNG),
            }
        ],
    )
    doc = tmp_path / "d.md"
    original = "![a](https://x.com/a.png)\n"
    doc.write_text(original, encoding="utf-8")

    monkeypatch.setattr(http, "not_modified", lambda url, **kw: True)

    def boom(src, dst):
        raise OSError("killed mid-write")

    monkeypatch.setattr(io_mod.os, "replace", boom)

    with pytest.raises(OSError):
        _image_cache.reuse_unchanged(doc, tmp_path)

    assert doc.read_text(encoding="utf-8") == original, "the deliverable was destroyed"
    assert not list(tmp_path.glob(".d.md.*")), "temp file left behind"


def test_an_interrupted_localize_records_every_image_that_landed(tmp_path, monkeypatch):
    """The refs of landed images are already local, so the sidecar is their only
    record of where they came from."""
    doc = tmp_path / "d.md"
    doc.write_text(
        "".join(f"![{n}](https://x.com/{n}.png)\n" for n in range(1, 8)), encoding="utf-8"
    )

    def fetch(url, **kwargs):
        if url.endswith("/7.png"):
            raise KeyboardInterrupt
        return url, _PNG + url.encode(), _meta(etag=f'"{url[-5]}"')

    monkeypatch.setattr(http, "fetch_bytes_meta", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    with pytest.raises(KeyboardInterrupt):
        images.download_images(doc, tmp_path / "images", checkpoint_every=1)

    landed = sorted(p.name for p in (tmp_path / "images").glob("*"))
    assert landed == [f"{n}.png" for n in range(1, 7)]
    recs = {r["local"]: r for r in images.read_sidecar(tmp_path)}
    assert sorted(recs) == landed
    assert recs["3.png"]["source_url"] == "https://x.com/3.png"
    assert recs["3.png"]["etag"] == '"3"'


def test_reuse_unchanged_reuses_an_extensionless_url_with_a_dot_in_its_name(tmp_path, monkeypatch):
    """``asset-v3.1-large`` has no image extension, so the localizer named it by the
    sniffed type; a suffix check reading ``.1-large`` re-downloads it every pass."""
    url = "https://cdn.example.com/assets/asset-v3.1-large"
    doc, _rec = _cached(tmp_path, "asset-v3.1-large.png", url, _PNG, etag=None)
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda u, **k: (u, _PNG, _meta()))
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 1
    assert "](images/asset-v3.1-large.png)" in doc.read_text(encoding="utf-8")


def _no_requests(monkeypatch):
    """Refuse and record every request and wait a pass makes."""
    made = []

    def refuse(url=None, *args, **kwargs):
        made.append(url)
        raise urllib.error.URLError("the network is off")

    monkeypatch.setattr(http, "not_modified", refuse)
    monkeypatch.setattr(http, "fetch_bytes_meta", refuse)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: made.append("wait"))
    return made


def _republished(name, *, query=""):
    """One content-named picture's address before and after its guide is published again."""
    return [
        f"https://help.example/assets/{ids}/en_US/{name}.png{query}" for ids in ("A1/B1", "A2/B2")
    ]


@pytest.mark.parametrize("case", [str.lower, str.upper], ids=["lower", "upper"])
def test_a_picture_named_by_its_hash_is_reused_at_a_new_address_unasked(
    tmp_path, monkeypatch, case
):
    old, new = _republished(case(hashlib.md5(_PNG).hexdigest()))
    doc, rec = _cached(tmp_path, "kept-name-2.png", old, _PNG)
    doc.write_text(f'<img src="{new}">\n', encoding="utf-8")
    made = _no_requests(monkeypatch)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 1

    assert made == []
    assert doc.read_text(encoding="utf-8") == '<img src="images/kept-name-2.png">\n'
    assert images.read_sidecar(tmp_path) == [rec]


def test_a_picture_named_by_its_hash_is_reused_at_its_own_address_unasked(tmp_path, monkeypatch):
    url, _new = _republished(hashlib.md5(_PNG).hexdigest())
    doc, rec = _cached(tmp_path, "fig.png", url, _PNG)
    made = _no_requests(monkeypatch)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 1

    assert made == []
    assert doc.read_text(encoding="utf-8") == "![i](images/fig.png)\n"
    assert images.read_sidecar(tmp_path) == [rec]


def test_a_hash_name_without_an_extension_is_reused_at_a_new_address_unasked(tmp_path, monkeypatch):
    old, new = (u.removesuffix(".png") for u in _republished(hashlib.md5(_PNG).hexdigest()))
    doc, _rec = _cached(tmp_path, "fig.png", old, _PNG)
    doc.write_text(f"![i]({new})\n", encoding="utf-8")
    made = _no_requests(monkeypatch)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 1

    assert made == []
    assert doc.read_text(encoding="utf-8") == "![i](images/fig.png)\n"


def test_two_addresses_of_one_hash_name_end_on_one_file(tmp_path, monkeypatch):
    old, new = _republished(hashlib.md5(_PNG).hexdigest())
    doc, rec = _cached(tmp_path, "fig.png", old, _PNG)
    doc.write_text(f"![a]({old})\n![b]({new})\n", encoding="utf-8")
    made = _no_requests(monkeypatch)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 2

    assert made == []
    assert doc.read_text(encoding="utf-8") == "![a](images/fig.png)\n![b](images/fig.png)\n"
    assert images.read_sidecar(tmp_path) == [rec]


@pytest.mark.parametrize("held", ["query", "other-bytes", "damaged", "missing"])
def test_a_hash_name_that_proves_nothing_is_left_to_the_download_pass(tmp_path, monkeypatch, held):
    named = _JPG if held == "other-bytes" else _PNG
    query = "?wid=9" if held == "query" else ""
    old, new = _republished(hashlib.md5(named).hexdigest(), query=query)
    doc, rec = _cached(tmp_path, "fig.png", old, _PNG)
    doc.write_text(f"![i]({new})\n", encoding="utf-8")
    picture = tmp_path / "images" / "fig.png"
    if held == "damaged":
        picture.write_bytes(_PNG[:-1])
    elif held == "missing":
        picture.unlink()
    made = _no_requests(monkeypatch)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 0

    assert made == []
    assert doc.read_text(encoding="utf-8") == f"![i]({new})\n"
    assert images.read_sidecar(tmp_path) == [rec]


@pytest.mark.parametrize("held", ["query", "other-bytes"])
def test_a_hash_name_that_proves_nothing_is_asked_about_at_its_own_address(
    tmp_path, monkeypatch, held
):
    named = _JPG if held == "other-bytes" else _PNG
    query = "?wid=9" if held == "query" else ""
    url, _new = _republished(hashlib.md5(named).hexdigest(), query=query)
    doc, _rec = _cached(tmp_path, "fig.png", url, _PNG)
    asked = []
    monkeypatch.setattr(http, "not_modified", lambda u, **k: asked.append(u) or True)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert _image_cache.reuse_unchanged(doc, tmp_path) == 1

    assert asked == [url]


_MIXED_REFS = """\
![a](https://x.com/pic.png) ![b](https://x.com/pic.png?wid=9) ![c](https://x.com/pic.png "a title")
![d](https://x.com/pic.png 'a title') [a plain link](https://x.com/pic.png) https://x.com/pic.png
<img src="https://x.com/pic.png"> <img src='https://x.com/pic.png'> <img SRC="https://x.com/pic.png">
<img src="https://x.com/pic.png?wid=9&amp;v=2"> <img src="HTTPS://X.com/Up.png">
<img data-src="https://x.com/pic.png" src="https://x.com/pic.png"> <script src="https://x.com/pic.png">
<img src="https://x.com/pic.png'> <a href="https://x.com/pic.png">not a src</a>
src="https://x.com/pic.png with no closing quote, then <img src="https://x.com/pic.png">
![e](https://x.com/pic) ![f](https://x.com/pic_(1).png) <img src="https://x.com/pic_(1).png">
<img src="https://x.com/a b.png"> ![g](https://x.com/not-held.png)

```
![sample](https://x.com/pic.png) <img src="https://x.com/pic.png?wid=9">
```
"""


def _held_mixed_refs(tmp_path):
    """A doc of ``_MIXED_REFS`` with every ref held but one, and the refs it has."""
    doc = tmp_path / "d.md"
    doc.write_text(_MIXED_REFS, encoding="utf-8")
    refs = [u for u in images.remote_image_urls(doc) if "not-held" not in u]
    (tmp_path / "images").mkdir()
    records = []
    for n, url in enumerate(refs):
        data = _PNG + str(n).encode()
        (tmp_path / "images" / f"{n}.png").write_bytes(data)
        records.append(
            {
                "local": f"{n}.png",
                "source_url": images.decode_ref(url),
                "etag": '"e"',
                "last_modified": None,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
        )
    images.write_sidecar(tmp_path, records)
    return doc, refs


def test_reuse_repoints_exactly_what_the_localizers_own_rewrite_does(tmp_path, monkeypatch):
    doc, refs = _held_mixed_refs(tmp_path)
    monkeypatch.setattr(http, "not_modified", lambda u, **k: True)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    expected = _MIXED_REFS
    for n, url in enumerate(refs):
        expected = core_images._retarget(expected, url, f"images/{n}.png")

    assert _image_cache.reuse_unchanged(doc, tmp_path) == len(refs) >= 7

    assert doc.read_text(encoding="utf-8") == expected


def test_reuse_rewrites_the_manual_once_for_all_its_plain_refs(tmp_path, monkeypatch):
    """One rewrite per picture takes minutes on a guide with thousands of them."""
    doc, _refs = _held_mixed_refs(tmp_path)
    monkeypatch.setattr(http, "not_modified", lambda u, **k: True)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    alone = []
    retarget = core_images._retarget
    monkeypatch.setattr(
        core_images, "_retarget", lambda t, u, local: alone.append(u) or retarget(t, u, local)
    )

    _image_cache.reuse_unchanged(doc, tmp_path)

    assert alone and all(set(url) & set("( ") for url in alone)


def test_an_image_whose_fetch_raises_a_url_error_does_not_end_the_pass(tmp_path, monkeypatch):
    doc = tmp_path / "d.md"
    doc.write_text("![a](https://x.com/bad.png)\n![b](https://x.com/ok.png)\n", encoding="utf-8")

    def fetch(url, **kwargs):
        if url.endswith("bad.png"):
            raise ValueError("malformed URL")
        return url, _PNG, _meta()

    monkeypatch.setattr(http, "fetch_bytes_meta", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)

    assert images.download_images(doc, tmp_path / "images") == 1
    text = doc.read_text(encoding="utf-8")
    assert "](https://x.com/bad.png)" in text
    assert "](images/ok.png)" in text


def test_remote_image_starts_finds_every_ref_the_localizer_targets():
    doc = (
        '![a](https://x.com/a.png "t")\n<img alt="b" SRC="HTTPS://x.com/b.png">\n'
        "![c](https://x.com/page.html)\n<img src='https://x.com/d e.png'>\n![a](https://x.com/a.png)\n"
    )
    refs = images.remote_image_refs(doc)

    starts = images.remote_image_starts(doc)

    assert {max((r for r in refs if doc.startswith(r, s)), key=len) for s in starts} == set(refs)
    assert len(starts) == 4
