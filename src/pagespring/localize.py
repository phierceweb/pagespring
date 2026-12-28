"""Image localization over a staged deliverable: the pass `ingest --download-images`
runs after staging, and `localize` runs on its own to resume one."""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple, TypedDict

from pw_foundation.exceptions import PreconditionError
from pw_foundation.log import get_logger

from pagespring import manifest
from pagespring._integrity import open_for_image_pass, read_usable
from pagespring._prose import prose
from pagespring.paths import slug_dir
from pagespring.registry import pattern_by_name

log = get_logger(__name__)


class _ImagePass(NamedTuple):
    """One image pass's counts: what it fetched, skipped, dropped, and left."""

    localized: int
    reused: int
    pruned: int
    remaining: int  # remote refs left outside code samples
    gone: int  # of ``remaining``, refs whose source answered 404/410
    total: int  # images now in incoming/<slug>/images/


def _image_pass(deliverable: Path, incoming_dir: Path, m: manifest.Manifest) -> _ImagePass:
    """Localize ``deliverable``'s remote images. Ingest and localize share it: skipping the reuse
    probe and orphan sweep re-downloads every image onto a ``-2`` name on each re-ingest."""
    from pagespring import _image_cache, images

    images_dir = incoming_dir / "images"
    # Before anything reads the cache — see normalize_case.
    _image_cache.normalize_case(deliverable, incoming_dir)
    # A refreshed deliverable's refs are remote again; those to a picture already held are
    # re-pointed, not re-fetched. Only some patterns can vouch for an address or read an id in it.
    pattern = pattern_by_name(m["pattern"])
    reused = _image_cache.reuse_unchanged(
        deliverable,
        incoming_dir,
        is_fixed=getattr(pattern, "image_is_fixed", None),
        image_id=getattr(pattern, "image_id", None),
    )
    localized = images.download_images(deliverable, images_dir)
    # A code sample's ref is fetched like any other, but one that never lands is not unfinished work.
    rendered = prose(deliverable.read_text(encoding="utf-8"), kind=m["kind"])
    remaining, gone = images.unfetched_refs(rendered, incoming_dir)
    pruned = _image_cache.prune_orphans(deliverable, incoming_dir)
    total = sum(1 for p in images_dir.iterdir() if p.is_file()) if images_dir.exists() else 0
    return _ImagePass(localized, reused, pruned, remaining, gone, total)


def _recorded_image_pass(deliverable: Path, incoming_dir: Path, m: manifest.Manifest) -> _ImagePass:
    """Run ``_image_pass`` inside ``open_for_image_pass``, then record the image count and hash,
    even when cut short; a kill that skips this leaves the pass open for the next to resume."""
    open_for_image_pass(incoming_dir, m)
    finished = False
    try:
        passed = _image_pass(deliverable, incoming_dir, m)
        finished = True
        return passed
    finally:
        # The refs were re-pointed, so the staged sha no longer describes the file.
        digest = manifest.sha256_file(deliverable)
        images_dir = incoming_dir / "images"
        m["images"] = (
            sum(1 for f in images_dir.iterdir() if f.is_file()) if images_dir.is_dir() else 0
        )
        unchanged_record = digest == m.get("localized_sha256")
        m["localized_sha256"] = (
            digest if finished or digest != m["sha256"] or unchanged_record else None
        )
        m.pop("image_pass_open", None)
        manifest.write_manifest(incoming_dir, m)


class LocalizeResult(TypedDict):
    """Stats from one localize pass over an already-staged deliverable."""

    slug: str
    localized: int  # images downloaded THIS run
    reused: int  # refs re-pointed from the sidecar without a download
    pruned: int  # image files deleted because the deliverable no longer references them
    remaining: int  # remote refs still left outside code samples (0 ⇒ fully localized)
    gone: int  # of ``remaining``, refs whose source answered 404/410: a re-run cannot fetch them
    images_total: int  # images now in incoming/<slug>/images/


def localize_images(slug: str) -> LocalizeResult:
    """Download a staged deliverable's remote images into ``images/`` and re-point refs, without a
    re-crawl. Resumable: re-run until ``remaining`` equals ``gone``.

    Raises:
        PreconditionError: the slug has no readable manifest, or its deliverable is missing or
            no longer matches its record.
    """
    incoming_dir = slug_dir(slug)
    m = read_usable(incoming_dir)
    deliverable = incoming_dir / m["deliverable"]
    if not deliverable.exists():
        raise PreconditionError(f"deliverable missing: {deliverable}")

    # A PDF carries its images inline — no refs to re-point, and reading it as
    # text raises UnicodeDecodeError.
    if m["kind"] == "pdf":
        log.info("localize.skipped", slug=slug, reason="pdf carries its images inline")
        return {
            "slug": slug,
            "localized": 0,
            "reused": 0,
            "pruned": 0,
            "remaining": 0,
            "gone": 0,
            "images_total": m["images"],
        }

    p = _recorded_image_pass(deliverable, incoming_dir, m)
    log.info(
        "localize.done",
        slug=slug,
        localized=p.localized,
        reused=p.reused,
        pruned=p.pruned,
        remaining=p.remaining,
        gone=p.gone,
        images=p.total,
    )
    return {
        "slug": slug,
        "localized": p.localized,
        "reused": p.reused,
        "pruned": p.pruned,
        "remaining": p.remaining,
        "gone": p.gone,
        "images_total": p.total,
    }
