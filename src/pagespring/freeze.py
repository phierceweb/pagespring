"""The owner's mark on a manual that ``refresh`` must leave alone: a source that is gone, or a copy to
keep as it is. Only ``unfreeze_slugs`` removes it; a same-source ingest carries it."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from pw_foundation.exceptions import InvalidInputError
from pw_foundation.log import get_logger
from pw_foundation.utils.dates import now_iso

from pagespring import manifest
from pagespring._integrity import read_usable
from pagespring.paths import slug_dir

log = get_logger(__name__)


def _held(slugs: Sequence[str]) -> list[tuple[Path, manifest.Manifest]]:
    """Each named slug's directory and record, once per folded slug, all read before any is written."""
    dirs = dict.fromkeys(slug_dir(s) for s in slugs)
    return [(d, read_usable(d)) for d in dirs]


def freeze_slugs(slugs: Sequence[str], *, reason: str) -> list[str]:
    """Mark each named manual frozen from today for ``reason``; returns the folded slugs.

    Raises:
        InvalidInputError: a blank or undecodable reason, or a name that folds to nothing.
        PreconditionError: a manual with no usable manifest. Nothing is written in either case.
    """
    reason = " ".join(reason.split())
    if not reason:
        raise InvalidInputError("--reason is blank: say why the manual is frozen")
    try:
        reason.encode()
    except UnicodeEncodeError:  # a byte the command line could not read
        raise InvalidInputError(f"--reason is not UTF-8: {reason!a}") from None
    held = _held(slugs)
    since = now_iso()[:10]
    for directory, m in held:
        m["frozen"] = {"since": since, "reason": reason}
        manifest.write_manifest(directory, m)
        log.info("freeze.done", slug=directory.name, reason=reason)
    return [directory.name for directory, _m in held]


def unfreeze_slugs(slugs: Sequence[str]) -> list[tuple[str, bool]]:
    """Remove the mark from each named manual; returns the folded slugs, each with whether it had one.

    Raises:
        InvalidInputError: a name that folds to nothing.
        PreconditionError: a manual with no usable manifest. Nothing is written in either case.
    """
    outcomes = []
    for directory, m in _held(slugs):
        was_frozen = m.pop("frozen", None) is not None
        if was_frozen:
            manifest.write_manifest(directory, m)
            log.info("unfreeze.done", slug=directory.name)
        outcomes.append((directory.name, was_frozen))
    return outcomes
