"""Suite-wide guards for the real corpus: ``INCOMING_DIR`` defaults to the repo's gitignored
``incoming/``, so a test writing or deleting there destroys manuals with no copy."""

import functools
import os
import shutil
from pathlib import Path

import pw_core.fetch.images as core_images
import pytest
import structlog
from pw_core.fetch import Body

from pagespring import _image_cache, _staging, changes, http, images, manifest, orchestrate, raw_io
from pagespring.config import cfg
from pagespring.patterns import _raw_ledger, apple_help, openstax

# Read before `_sandbox_incoming_dir` rewrites it: a corpus configured elsewhere
# (PAGESPRING_ENV_FILE / INCOMING_DIR) is as unrecoverable as the repo one.
_PROTECTED = {
    Path(__file__).resolve().parents[1] / "incoming",
    Path(cfg.INCOMING_DIR).resolve(),
}


def _refuse_if_protected(verb, target):
    resolved = Path(target).resolve()
    for corpus in _PROTECTED:
        if resolved == corpus or corpus in resolved.parents:
            raise AssertionError(
                f"test tried to {verb} {resolved}, inside the real corpus — "
                "point cfg.INCOMING_DIR at a tmp dir"
            )


def _guarded(fn, verb, pos, kw=None):
    """`fn` refused when its path argument — positional `pos`, or keyword `kw` —
    lands inside a protected corpus."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        _refuse_if_protected(verb, kwargs[kw] if kw and kw in kwargs else args[pos])
        return fn(*args, **kwargs)

    return wrapper


@pytest.fixture(autouse=True)
def _entry_fetch_through_fetch_text(request, monkeypatch):
    """Detection reads its entry page with ``http.fetch_body``; answer it from whatever
    ``http.fetch_text`` is at call time, so a test's fake of that serves both."""
    if request.node.get_closest_marker("real_fetch_body"):
        return

    def fetch_body(url, **kwargs):
        final, text = http.fetch_text(url, **kwargs)
        return Body(final, text.encode("utf-8"), "utf-8", {"etag": None, "last_modified": None})

    monkeypatch.setattr(http, "fetch_body", fetch_body)


@pytest.fixture(autouse=True, scope="session")
def _uncached_loggers():
    """``capture_logs()`` reconfigures structlog, which a logger cached on first use never sees, so
    no configuration this session, ``setup_logging``'s included, may turn caching on."""
    real = structlog.configure

    def configure(**kwargs):
        real(**{**kwargs, "cache_logger_on_first_use": False})

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(structlog, "configure", configure)
        real(cache_logger_on_first_use=False)
        yield


@pytest.fixture(autouse=True)
def _default_crawl_settings(monkeypatch):
    """A developer's ``.env`` cap or delay must not change what a crawl test stages or waits."""
    monkeypatch.delenv("PAGESPRING_MAX_PAGES", raising=False)
    monkeypatch.delenv("PAGESPRING_CRAWL_DELAY_S", raising=False)


@pytest.fixture(autouse=True, scope="session")
def _sandbox_incoming_dir(tmp_path_factory):
    """Point ``INCOMING_DIR`` away from the corpus for every test; per-file fixtures still narrow it
    to their own ``tmp_path``."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(cfg, "INCOMING_DIR", str(tmp_path_factory.mktemp("incoming")))
        yield


@pytest.fixture(autouse=True, scope="session")
def _refuse_to_touch_the_corpus():
    """Reject any delete or overwrite aimed at the corpus, whatever ``INCOMING_DIR`` says, at the
    point of danger: a wrongly redirecting fixture runs after conftest's setup."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            orchestrate,
            "_clear_except",
            _guarded(orchestrate._clear_except, "clear", 0, "directory"),
        )
        mp.setattr(shutil, "rmtree", _guarded(shutil.rmtree, "delete", 0, "path"))
        mp.setattr(shutil, "copy2", _guarded(shutil.copy2, "overwrite", 1, "dst"))
        mp.setattr(shutil, "copytree", _guarded(shutil.copytree, "overwrite", 1, "dst"))
        mp.setattr(Path, "unlink", _guarded(Path.unlink, "delete", 0))
        mp.setattr(Path, "write_text", _guarded(Path.write_text, "overwrite", 0))
        mp.setattr(Path, "write_bytes", _guarded(Path.write_bytes, "overwrite", 0))
        # Atomic writes land through `os.replace`, reaching none of the guards above,
        # and each module imported the name directly — so patch per binding site.
        for module, attr in (
            (manifest, "atomic_write_text"),
            (changes, "atomic_write_text"),
            (_staging, "atomic_write_bytes"),
            (images, "atomic_write_text"),
            (_image_cache, "atomic_write_text"),
            (_image_cache, "atomic_write_bytes"),
            (apple_help, "atomic_write_json"),
            (openstax, "atomic_write_json"),
            (raw_io, "atomic_write_bytes"),
            (_raw_ledger, "atomic_write_json"),
            (core_images, "atomic_write_text"),
            (core_images, "atomic_write_bytes"),
        ):
            mp.setattr(module, attr, _guarded(getattr(module, attr), "overwrite", 0, "path"))
        yield


@pytest.fixture
def env_sandbox(monkeypatch):
    """A private ``os.environ`` for tests that load a settings file: ``load_dotenv`` writes into the
    real environment, and an inherited key outranks the file under test."""
    settings = ("INCOMING_DIR", "CRAWL_STALL_AFTER_S")
    monkeypatch.setattr(os, "environ", {k: v for k, v in os.environ.items() if k not in settings})


@pytest.fixture
def text_pdf():
    """Builds a PDF of one page for each text, by hand, so it does not rest on the library that reads it."""

    def build(*texts: str) -> bytes:
        objs = ["", "", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
        for text in texts:
            stream = f"BT /F1 12 Tf 10 200 Td ({text}) Tj ET" if text else "0 0 9 9 re f"
            objs.append(
                "<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 300]/Resources<</Font<</F1 3 0 R>>>>"
                f"/Contents {len(objs) + 2} 0 R>>"
            )
            objs.append(f"<</Length {len(stream)}>>stream\n{stream}\nendstream")
        kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(texts)))
        objs[0] = "<</Type/Catalog/Pages 2 0 R>>"
        objs[1] = f"<</Type/Pages/Kids[{kids}]/Count {len(texts)}>>"
        out, offsets = bytearray(b"%PDF-1.4\n"), []
        for i, obj in enumerate(objs, 1):
            offsets.append(len(out))
            out += f"{i} 0 obj {obj} endobj\n".encode()
        xref = len(out)
        out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
        out += b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
        out += f"trailer <</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF\n".encode()
        return bytes(out)

    return build
