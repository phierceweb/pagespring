"""The per-slug ``manifest.json``: where a manual came from, which pattern acquired it, and a
content hash. Every field is an acquisition fact or the owner's choice, never a converter's setting."""

from __future__ import annotations

import json
from pathlib import Path
from typing import NotRequired, TypedDict, cast

from pw_core.pipeline.run_record import file_sha256
from pw_foundation.utils.io import atomic_write_text

from pagespring import __version__

MANIFEST_NAME = "manifest.json"
# Post-v1 keys are NotRequired — read them with .get, older files lack them.
SCHEMA_VERSION = 11


class Frozen(TypedDict):
    """The owner's mark that ``refresh`` must leave a manual alone."""

    since: str  # YYYY-MM-DD, UTC like ``ingested_at``
    reason: str


class Manifest(TypedDict):
    """The on-disk shape of ``incoming/<slug>/manifest.json``."""

    schema_version: int
    pagespring_version: str
    # the version whose normalize last ran over this slug: set at ingest and by renormalize
    normalized_by: NotRequired[str]
    source_url: str
    pattern: str
    route: NotRequired[str]  # the docs_probe strategy or hand-off; absent for other patterns
    slug: str
    kind: str
    title: NotRequired[str | None]  # acquire-time source title; read via .get (v1 files lack it)
    title_given: NotRequired[bool]  # the operator named the manual; refresh keeps that title
    etag: NotRequired[str | None]  # response validators from single-fetch acquires
    last_modified: NotRequired[str | None]
    truncated: NotRequired[bool]  # the crawl stopped short — the deliverable is partial
    # the source is one document, not a crawled index — a 1-page deliverable is correct
    single_document: NotRequired[bool]
    # raw/ was staged beside the deliverable, so renormalize can replay offline
    kept_raw: NotRequired[bool]
    # pages discovered but never staged — silent partial acquisition
    lost: NotRequired[int]
    # 2-up spread pages cut into single pages; `pages` counts the deliverable after the cut
    spreads_split: NotRequired[int]
    # when set, the hash the file must match once no image pass is open (its refs may be local,
    # so `sha256` cannot vouch for it); None when `sha256` describes the file
    localized_sha256: NotRequired[str | None]
    # present only while an image pass is open: the file's hash blind to what the
    # pass writes, which tells a killed pass's checkpoints from damage
    image_pass_open: NotRequired[str]
    frozen: NotRequired[Frozen]  # present only on a frozen manual; `unfreeze` removes it
    deliverable: str
    pages: int | None
    bytes: int
    sha256: str
    images: int
    ingested_at: str


def sha256_file(path: Path) -> str:
    """Hex SHA-256 of ``path``'s bytes (the deliverable's content identity)."""
    return file_sha256(path)


def build_manifest(
    *,
    source_url: str,
    pattern: str,
    slug: str,
    kind: str,
    deliverable: str,
    pages: int | None,
    size_bytes: int,
    sha256: str,
    images: int,
    ingested_at: str,
    title: str | None = None,
    title_given: bool = False,
    etag: str | None = None,
    last_modified: str | None = None,
    truncated: bool = False,
    single_document: bool = False,
    kept_raw: bool = False,
    lost: int = 0,
    spreads_split: int = 0,
    localized_sha256: str | None = None,
    route: str | None = None,
) -> Manifest:
    """Assemble a manifest from one ingest's facts (stamps schema + version)."""
    record: Manifest = {
        "schema_version": SCHEMA_VERSION,
        "pagespring_version": __version__,
        "normalized_by": __version__,
        "source_url": source_url,
        "pattern": pattern,
        "slug": slug,
        "kind": kind,
        "title": title,
        "title_given": title_given,
        "etag": etag,
        "last_modified": last_modified,
        "truncated": truncated,
        "single_document": single_document,
        "kept_raw": kept_raw,
        "lost": lost,
        "spreads_split": spreads_split,
        "localized_sha256": localized_sha256,
        "deliverable": deliverable,
        "pages": pages,
        "bytes": size_bytes,
        "sha256": sha256,
        "images": images,
        "ingested_at": ingested_at,
    }
    if route is not None:
        record["route"] = route
    return record


def stamp_normalized(record: Manifest, route: str | None) -> bool:
    """Record that this version's normalize ran over the slug, by ``route``; whether it changed."""
    before = (record.get("normalized_by"), record.get("route"))
    record["normalized_by"] = __version__
    if route is None:
        record.pop("route", None)
    else:
        record["route"] = route
    return (record.get("normalized_by"), record.get("route")) != before


def retitle(record: Manifest, given: str | None, acquired: str | None) -> bool:
    """Record a ``given`` title, or put ``acquired`` back over one given before; whether it changed.
    A record with neither is left as it is."""
    if given is None and not record.get("title_given"):
        return False
    before = (record.get("title"), record.get("title_given"))
    record["title"], record["title_given"] = (given or acquired), given is not None
    return (record["title"], record["title_given"]) != before


def write_manifest(slug_dir: Path, manifest: Manifest) -> Path:
    """Write ``manifest`` to ``slug_dir/manifest.json`` atomically and return it; a torn write would
    read as a corpus-wide ``manifest_missing``."""
    path = slug_dir / MANIFEST_NAME
    atomic_write_text(path, json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return path


def find_by_sha(incoming_root: Path, sha256: str, *, exclude_slug: str) -> str | None:
    """First OTHER slug under ``incoming_root`` whose manifest records
    ``sha256`` — the same-content-under-two-names detector."""
    if not incoming_root.is_dir():
        return None
    for d in sorted(p for p in incoming_root.iterdir() if p.is_dir()):
        if d.name == exclude_slug:
            continue
        m = read_manifest(d)
        if m is not None and m.get("sha256") == sha256:
            return d.name
    return None


def read_manifest(slug_dir: Path) -> Manifest | None:
    """``slug_dir/manifest.json``, or None when absent, undecodable, unparseable or not an object;
    callers read None as "no record", so a corrupt file never crashes a sweep."""
    path = slug_dir / MANIFEST_NAME
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    return cast("Manifest", data) if isinstance(data, dict) else None
