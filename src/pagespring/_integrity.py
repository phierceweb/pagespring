"""Whether a staged deliverable is still the file its manifest records."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal, TypeGuard

from pw_foundation.exceptions import PreconditionError
from pw_foundation.log import get_logger
from pw_foundation.utils.hashing import content_hash

from pagespring import manifest
from pagespring._prose import prose
from pagespring._reingest import with_options

log = get_logger(__name__)

Integrity = Literal["intact", "interrupted", "damaged", "unverifiable"]

# A tag's attributes up to its own `>` (a quoted value may hold `>` or `<`). Stopping at the next
# unquoted `<` keeps a run of unclosed tags linear.
_ATTRS = r"""(?:[^<>"']|"[^"]*"|'[^']*')*?"""
_TAG_REF = rf"""(?i:<img\b{_ATTRS}(?<![\w-])src=|<image\b{_ATTRS}(?<![\w-])href=)["']"""
_LOCAL_PATH = r'(images/[^"\')\s]+)'
_HTML_IMG_RE = re.compile(rf"{_TAG_REF}{_LOCAL_PATH}")
_ANY_IMG_RE = re.compile(rf"(?:{_TAG_REF}|\]\(){_LOCAL_PATH}")


def local_image_refs(doc_text: str, *, kind: str) -> set[str]:
    """The ``images/…`` paths a deliverable renders, outside its code samples."""
    return local_refs_in_prose(prose(doc_text, kind=kind), kind=kind)


def local_refs_in_prose(text: str, *, kind: str) -> set[str]:
    """``local_image_refs`` of text already through ``prose``: real tags in html (where ``](`` is
    only ever a code sample's text), tags and ``](`` in any other kind."""
    pattern = _HTML_IMG_RE if kind == "html" else _ANY_IMG_RE
    return set(pattern.findall(text))


def _has_pass_ref(doc_text: str) -> bool:
    # pw-core's localizer rewrites `](…)` in any kind, an html code sample included.
    return bool(_ANY_IMG_RE.search(doc_text))


# What an image pass writes: a ref's target (pw-core's retarget) and the case of an
# images/ name (normalize_case).
_REF_TARGET_RE = re.compile(
    r"(\]\()(?:(?i:https?://)|images/)[^)]*"
    r'|((?i:src)=")(?:(?i:https?://)|images/)[^"]*'
    r"|((?i:src)=')(?:(?i:https?://)|images/)[^']*"
)
_IMAGE_NAME_RE = re.compile(r"images/[^\"'()<>\n]*")

# read_manifest returns any parseable JSON as-is, so a truncated file reaches
# callers missing the fields they index.
REQUIRED_FIELDS = ("source_url", "pattern", "kind", "deliverable", "pages", "sha256", "images")


def usable(m: object) -> TypeGuard[manifest.Manifest]:
    return isinstance(m, dict) and all(k in m for k in REQUIRED_FIELDS)


def image_pass_ran(slug_dir: Path, m: manifest.Manifest, doc_text: str) -> bool:
    """Whether an image pass may have re-pointed refs: images>0 (0 after a kill mid-pass), or
    images/ exists and the file still carries a local ref (a re-ingest keeps the dir)."""
    return m.get("images", 0) > 0 or ((slug_dir / "images").is_dir() and _has_pass_ref(doc_text))


def _pass_digest(path: Path) -> str:
    """Hash of ``path`` blind to what an image pass writes, so every checkpoint of one
    pass shares it."""
    text = _REF_TARGET_RE.sub(r"\1\2\3", path.read_text(encoding="utf-8", errors="replace"))
    return content_hash(_IMAGE_NAME_RE.sub(lambda n: n[0].lower(), text))


def integrity(slug_dir: Path, m: manifest.Manifest) -> Integrity:
    """How the file stands against its recorded hash: a difference only where an open image pass
    writes is progress, and a pass that recorded no hash leaves it unverifiable."""
    name = m.get("deliverable")
    if not isinstance(name, str) or not name:
        return "damaged"
    path = slug_dir / name
    if not path.is_file() or not path.stat().st_size:
        return "damaged"
    actual = manifest.sha256_file(path)
    recorded = m.get("localized_sha256")
    if actual == (recorded or m.get("sha256")):
        return "intact"
    if opened := m.get("image_pass_open"):
        return "interrupted" if _pass_digest(path) == opened else "damaged"
    if recorded or m.get("kind") == "pdf" or not (slug_dir / "images").is_dir():
        return "damaged"
    # Only re-pointed refs can explain the mismatch; a file without any is not the one
    # an image pass left.
    doc_text = path.read_text(encoding="utf-8", errors="replace")
    return "unverifiable" if _has_pass_ref(doc_text) else "damaged"


def deliverable_intact(slug_dir: Path, m: manifest.Manifest) -> bool:
    """Whether the staged file may stand: anything but damaged (re-staging would undo
    its localized refs, whose remote URLs may no longer resolve)."""
    return integrity(slug_dir, m) != "damaged"


def read_usable(slug_dir: Path) -> manifest.Manifest:
    """``slug_dir``'s manifest, refused with ``PreconditionError`` when absent or unusable."""
    m = manifest.read_manifest(slug_dir)
    if m is None:
        raise PreconditionError(f"no manifest for {slug_dir}/ — ingest it first")
    if not usable(m):
        raise PreconditionError(
            f"manifest.json in {slug_dir}/ is missing required fields — re-ingest{with_options(m)}"
        )
    return m


def open_for_image_pass(slug_dir: Path, m: manifest.Manifest) -> None:
    """Refuse an image pass over a deliverable that no longer matches its record, then mark the pass
    open so a killed pass's checkpoints read as progress rather than damage."""
    state = integrity(slug_dir, m)
    deliverable = slug_dir / m["deliverable"]
    if state == "damaged":
        raise PreconditionError(
            f"{deliverable} no longer matches the hash its manifest records — re-ingest "
            f"{slug_dir.name}{with_options(m)}; localize would record the damaged file as verified"
        )
    if state == "unverifiable":
        log.warning("localize.unverifiable", slug=slug_dir.name, deliverable=str(deliverable))
    if state == "interrupted":
        log.info("localize.resuming", slug=slug_dir.name)
    m["image_pass_open"] = _pass_digest(deliverable)
    manifest.write_manifest(slug_dir, m)
