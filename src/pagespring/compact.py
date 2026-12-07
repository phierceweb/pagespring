"""``compact-raw``: gzip the plain page text a slug's kept ``raw/`` holds, in place."""

from __future__ import annotations

from typing import Literal, TypedDict

from pw_foundation.log import get_logger

from pagespring import manifest, raw_io
from pagespring.paths import slug_dir

log = get_logger(__name__)

# An archive's extracted tree is read as extracted, member by member.
_PLAIN_RAW_PATTERNS = frozenset({"archive_download"})


class CompactResult(TypedDict):
    slug: str
    status: Literal["compacted", "skipped"]
    files: int
    saved: int
    detail: str


def compact_slug(slug: str) -> CompactResult:
    """Compress ``incoming/<slug>/raw/``'s page text; the deliverable and manifest stay as they are."""
    incoming_dir = slug_dir(slug)
    raw = incoming_dir / "raw"
    if not raw.is_dir():
        return {"slug": slug, "status": "skipped", "files": 0, "saved": 0, "detail": "no raw/"}
    m = manifest.read_manifest(incoming_dir)
    if m is not None and m.get("pattern") in _PLAIN_RAW_PATTERNS:
        detail = "an archive's extracted tree stays plain"
        return {"slug": slug, "status": "skipped", "files": 0, "saved": 0, "detail": detail}
    files, saved = raw_io.compress_dir(raw)
    log.info("compact.done", slug=slug, files=files, saved=saved)
    return {"slug": slug, "status": "compacted", "files": files, "saved": saved, "detail": ""}
