"""Page text in ``raw/``: written gzipped, read alike gzipped or plain (kept before compression).
Sidecars, specs, PDFs, archive trees and ``raw/images`` stay plain with their own readers."""

from __future__ import annotations

import gzip
from pathlib import Path

from pw_foundation.utils.io import atomic_write_bytes

_GZ = ".gz"


def write_page(raw_dir: Path, name: str, text: str) -> Path:
    """``raw_dir/<name>.gz``, written atomically with a zero mtime so equal text gives equal bytes."""
    return _write(raw_dir, name, text.encode("utf-8"))


def _write(raw_dir: Path, name: str, data: bytes) -> Path:
    path = raw_dir / f"{name}{_GZ}"
    raw_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(path, gzip.compress(data, mtime=0))
    return path


def read_page(path: Path, *, errors: str = "strict") -> str:
    """A page's text, line endings translated as ``Path.read_text`` translates them."""
    if path.name.endswith(_GZ):
        with gzip.open(path, "rt", encoding="utf-8", errors=errors) as f:
            return f.read()
    return path.read_text(encoding="utf-8", errors=errors)


def logical_name(path: Path) -> str:
    return path.name.removesuffix(_GZ)


def logical_stem(path: Path) -> str:
    return Path(logical_name(path)).stem


def pages(raw_dir: Path, pattern: str) -> list[Path]:
    """The pages matching ``pattern`` in either form, by logical name; a plain page wins over its
    gzipped twin (a compress cut short between write and unlink)."""
    found: dict[str, Path] = {p.name: p for p in raw_dir.glob(f"{pattern}{_GZ}")}
    found.update({p.name: p for p in raw_dir.glob(pattern)})
    chosen: dict[str, Path] = {}
    for path in found.values():
        name = logical_name(path)
        if name not in chosen or not path.name.endswith(_GZ):
            chosen[name] = path
    return [chosen[name] for name in sorted(chosen)]


def find(raw_dir: Path, name: str) -> Path | None:
    for path in (raw_dir / name, raw_dir / f"{name}{_GZ}"):
        if path.is_file():
            return path
    return None


_PAGE_TEXT = (".html", ".md", ".mdx")


def compress_dir(raw_dir: Path) -> tuple[int, int]:
    """Gzip each plain page in ``raw_dir``, then drop the plain copy; files compressed and bytes
    saved. A rerun finishes a run cut short between a write and its unlink."""
    files = saved = 0
    for path in sorted(raw_dir.iterdir()):
        if path.suffix not in _PAGE_TEXT or not path.is_file():
            continue
        before = path.stat().st_size
        written = _write(raw_dir, path.name, path.read_bytes())
        path.unlink()
        files += 1
        saved += before - written.stat().st_size
    return files, saved
