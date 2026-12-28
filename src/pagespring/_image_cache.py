"""Upkeep of a slug's ``images/`` cache around a download pass: case-fold names, reuse the pictures
already held, prune what the deliverable no longer references."""

from __future__ import annotations

import re
import urllib.error
from collections.abc import Callable
from pathlib import Path

from pw_core.fetch import images as _core
from pw_core.pipeline.run_record import file_sha256
from pw_foundation.log import get_logger
from pw_foundation.utils.hashing import content_hash
from pw_foundation.utils.io import atomic_write_bytes, atomic_write_text

from pagespring import http
from pagespring.images import (
    _MD_ANY_SCHEME_RE,
    GONE_CODES,
    ImageRecord,
    decode_ref,
    local_name,
    read_sidecar,
    remote_image_urls,
    write_sidecar,
)

log = get_logger(__name__)

# A picture its server names by the MD5 of its bytes, at an address with no query.
_HASH_NAMED_RE = re.compile(r"[^?#]*/([0-9A-Fa-f]{32})(?:\.[A-Za-z0-9]+)?")
_TAKEN_SUFFIX_RE = re.compile(r"-[0-9]+\Z")
_PLAIN_REF_RE = re.compile(r"""[^\s"'()]+""")
_SRC_RE = re.compile(r"""((?i:src)=)(["'])((?i:https?)://[^\s"'()]++)\2""")


def normalize_case(doc_path: Path, slug_dir: Path) -> int:
    """Lowercase mixed-case image filenames with their refs and records: on a case-insensitive disk
    a download keeps the old case, and ``prune_orphans`` then deletes a file still in use."""
    images_dir = slug_dir / "images"
    if not images_dir.is_dir():
        return 0
    stale = [p for p in sorted(images_dir.iterdir()) if p.is_file() and p.name != p.name.lower()]
    if not stale:
        return 0
    text = doc_path.read_text(encoding="utf-8")
    records = {r["local"]: r for r in read_sidecar(slug_dir)}
    for old in stale:
        target = images_dir / old.name.lower()
        if target.exists() and not target.samefile(old):
            continue  # a distinct file already owns the lowercase name
        old.rename(target)
        text = text.replace(f"images/{old.name}", f"images/{target.name}")
        rec = records.pop(old.name, None)
        if rec is not None:
            rec["local"] = target.name
            records[target.name] = rec
    atomic_write_text(doc_path, text, encoding="utf-8")
    write_sidecar(slug_dir, sorted(records.values(), key=lambda r: r["source_url"]))
    log.info("images.case_normalized", slug=slug_dir.name, renamed=len(stale))
    return len(stale)


def _hash_name(url: str) -> str | None:
    named = _HASH_NAMED_RE.fullmatch(url)
    return named[1].lower() if named else None


def _files_by_id(images_dir: Path) -> dict[str, list[Path]]:
    """Held files by the id naming them: the whole stem, and the stem less the ``-N`` a download
    adds when its name is taken."""
    found: dict[str, list[Path]] = {}
    for path in sorted(images_dir.iterdir()) if images_dir.is_dir() else ():
        if path.is_file():
            for name in {path.stem, _TAKEN_SUFFIX_RE.sub("", path.stem)}:
                found.setdefault(name, []).append(path)
    return found


def _with_unseen(urls: list[str], text: str, image_id: Callable[[str], str | None]) -> list[str]:
    """``urls`` and the ``src`` addresses with an id that pw-core's matcher passes over: it reads no
    ``<img>`` whose earlier attributes, a long ``alt`` among them, run past its limit."""
    found = (m[3] for m in _SRC_RE.finditer(text))
    return list(dict.fromkeys([*urls, *(u for u in found if image_id(decode_ref(u)))]))


def _is_whole(path: Path, rec: ImageRecord | None) -> bool:
    """Whether ``path`` holds the image type its name says and, when recorded, the recorded bytes."""
    with path.open("rb") as f:
        sniffed = _core.sniff_image_ext(f.read(_core._SVG_SCAN_BYTES))
    if sniffed != path.suffix:
        return False
    return rec is None or file_sha256(path) == rec["sha256"]


def reuse_unchanged(
    doc_path: Path,
    slug_dir: Path,
    *,
    is_fixed: Callable[[str], bool] | None = None,
    image_id: Callable[[str], str | None] | None = None,
) -> int:
    """Re-point refs at held pictures: unasked by ``image_id``, by their bytes' hash or if ``is_fixed``,
    else those still served unchanged, served anew (replaced in place) or lost. Returns the count."""
    records = {r["source_url"]: r for r in read_sidecar(slug_dir)}
    if not records and image_id is None:
        return 0
    by_hash = {name: r for url, r in records.items() if (name := _hash_name(url))}
    images_dir = slug_dir / "images"
    by_id = _files_by_id(images_dir) if image_id is not None else {}
    by_local = {r["local"]: r for r in records.values()}
    settled: dict[str, str] = {}
    refreshed = 0
    urls = remote_image_urls(doc_path)
    if image_id is not None:
        urls = _with_unseen(urls, doc_path.read_text(encoding="utf-8"), image_id)
    for url in urls:
        # The sidecar keys on the decoded URL; the rewrite must match the escaped form in the doc.
        decoded = decode_ref(url)
        held = by_id.get(image_id(decoded) or "", []) if image_id is not None else []
        if len(held) == 1 and _is_whole(held[0], by_local.get(held[0].name)):
            settled[url] = f"images/{held[0].name}"
            continue
        name = _hash_name(decoded)
        rec = records.get(decoded) or (by_hash.get(name) if name else None)
        if rec is None:
            continue
        cached = images_dir / rec["local"]
        # A pass killed before it recorded can leave this record on a file now holding another image.
        if not cached.is_file() or file_sha256(cached) != rec["sha256"]:
            continue
        if name is None or content_hash(cached.read_bytes(), algo="md5") != name:
            if rec["source_url"] != decoded:
                continue
            unchanged = is_fixed is not None and is_fixed(decoded)
            if not unchanged and (rec["etag"] or rec["last_modified"]):
                unchanged = http.not_modified(
                    decoded, etag=rec["etag"], last_modified=rec["last_modified"]
                )
                http.polite_sleep()
            if not unchanged:
                cached_sha = rec["sha256"]
                if not _refetch_into(rec, images_dir, decoded):
                    continue
                if rec["sha256"] != cached_sha:
                    # Saved now: a pass killed later must not leave the new bytes under the old hash.
                    write_sidecar(slug_dir, sorted(records.values(), key=lambda r: r["source_url"]))
                    refreshed += 1
        settled[url] = f"images/{rec['local']}"
    if settled:
        text = _repoint(doc_path.read_text(encoding="utf-8"), settled)
        atomic_write_text(doc_path, text, encoding="utf-8")
        if records:
            write_sidecar(slug_dir, sorted(records.values(), key=lambda r: r["source_url"]))
        log.info("images.reuse", slug=slug_dir.name, reused=len(settled), refreshed=refreshed)
    return len(settled)


def _repoint(text: str, local: dict[str, str]) -> str:
    """``_core._retarget`` for every ref in ``local`` in one pass: the same spots, each address looked
    up whole, since a CDN's sizing variants make one URL a prefix of another."""
    text = _MD_ANY_SCHEME_RE.sub(lambda m: f"]({local[m[1]]}" if m[1] in local else m[0], text)
    text = _SRC_RE.sub(
        lambda m: f"{m[1]}{m[2]}{local[m[3]]}{m[2]}" if m[3] in local else m[0], text
    )
    for url, path in local.items():
        if not _PLAIN_REF_RE.fullmatch(url):
            text = _core._retarget(text, url, path)
    return text


def _refetch_into(rec: ImageRecord, images_dir: Path, url: str) -> bool:
    """Fetch ``url`` and, when its bytes still belong under ``rec["local"]``, write them there and
    update ``rec``; True leaves both untouched when the source is gone, False when it failed."""
    try:
        _final, data, meta = http.fetch_bytes_meta(url)
    except urllib.error.HTTPError as exc:
        # Gone for good, so the ref settles on its cached copy instead of retrying.
        if exc.code in GONE_CODES:
            log.info("images.source_gone", url=url, code=exc.code, local=rec["local"])
            return True
        log.warning("images.refetch_failed", url=url, error=str(exc))
        return False
    except Exception as exc:
        log.warning("images.refetch_failed", url=url, error=str(exc))
        return False
    finally:
        http.polite_sleep()
    sniffed = _core.sniff_image_ext(data)
    name = local_name(url)
    suffix = Path(name).suffix.lower()
    # The localizer's own rule: only a known image extension is one.
    expected_ext = suffix if suffix in _core._IMAGE_EXTENSIONS else sniffed
    if sniffed is None or expected_ext != Path(rec["local"]).suffix:
        # Not an image (an expired token's login page), or a type that the
        # localizer would name differently; either way the cached copy stays.
        log.warning("images.refetch_kept", url=url, sniffed=sniffed, local=rec["local"])
        return False
    digest = content_hash(data)
    if digest != rec["sha256"]:
        atomic_write_bytes(images_dir / rec["local"], data)
        rec["sha256"], rec["bytes"] = digest, len(data)
    rec["etag"], rec["last_modified"] = meta["etag"], meta["last_modified"]
    return True


def _settleable(doc_path: Path, slug_dir: Path) -> set[str]:
    """Files the sidecar records for a remote ref still in the document: the files it can settle on."""
    wanted = {decode_ref(url) for url in remote_image_urls(doc_path)}
    return {r["local"] for r in read_sidecar(slug_dir) if r["source_url"] in wanted}


def prune_orphans(doc_path: Path, slug_dir: Path) -> int:
    """Delete images the document no longer references (the sidecar can miss a replaced file), and
    their records, keeping any file a ref that is still remote could settle on."""
    images_dir = slug_dir / "images"
    if not images_dir.is_dir():
        return 0

    text = doc_path.read_text(encoding="utf-8")
    settleable = _settleable(doc_path, slug_dir)
    pruned = 0
    for path in sorted(images_dir.glob("*")):
        if not path.is_file() or f"images/{path.name}" in text or path.name in settleable:
            continue
        path.unlink(missing_ok=True)
        pruned += 1
    if pruned:
        kept = [r for r in read_sidecar(slug_dir) if (images_dir / r["local"]).is_file()]
        write_sidecar(slug_dir, kept)
        log.info("images.pruned", slug=slug_dir.name, pruned=pruned)
    return pruned
