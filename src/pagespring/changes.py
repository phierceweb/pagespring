"""``changes.json``: what the source changed the last time a manual was replaced, page by page. An
ingest compares the held copy with the new one before overwriting it; ``changes`` prints the record."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, NotRequired, TypedDict, cast, final

from pw_foundation.exceptions import PreconditionError
from pw_foundation.log import get_logger, log_exception
from pw_foundation.utils.dates import now_iso
from pw_foundation.utils.io import atomic_write_text

from pagespring import manifest
from pagespring._integrity import deliverable_intact, usable
from pagespring._page_diff import Diff, EditedPage, PageRef, diff_copies
from pagespring._page_split import Copy, PagesBy, read_copy
from pagespring.paths import slug_dir

log = get_logger(__name__)

CHANGES_NAME = "changes.json"
_SCHEMA = 1
_MARKS = {
    "source": "by their source lines",
    "apple-id": "by Apple's page ids",
    "pdf-page": "as PDF pages",
    "whole": "not at all",
}


class CopyFacts(TypedDict):
    """The manifest facts that say which copy a record compared."""

    ingested_at: str | None
    normalized_by: str | None
    sha256: str
    pages: int | None
    lost: NotRequired[int]  # pages its crawl found and did not stage, when any


@final
class Compared(TypedDict):
    schema_version: int
    compared_at: str
    pages_by: PagesBy
    was: CopyFacts
    now: CopyFacts
    new: list[PageRef]
    gone: list[PageRef]
    edited: list[EditedPage]  # largest first
    same: int  # moved pages included
    moved: int
    notes: list[str]


@final
class NotCompared(TypedDict):
    schema_version: int
    compared_at: str
    compared: Literal[False]
    reason: str


ChangeRecord = Compared | NotCompared


def _facts(m: manifest.Manifest) -> CopyFacts:
    facts: CopyFacts = {
        "ingested_at": m.get("ingested_at"),
        "normalized_by": m.get("normalized_by") or m.get("pagespring_version"),
        "sha256": m["sha256"],
        "pages": m["pages"],
    }
    if lost := m.get("lost"):
        facts["lost"] = lost
    return facts


def _not_compared(reason: str) -> NotCompared:
    return {
        "schema_version": _SCHEMA,
        "compared_at": now_iso(),
        "compared": False,
        "reason": reason,
    }


def _repeats(copy: Copy) -> bool:
    return len({p.key for p in copy.pages}) < len(copy.pages)


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _shortfall(m: manifest.Manifest) -> str | None:
    """How a crawl fell short, as a clause; None when it staged all it found."""
    lost = f"lost {_count(m['lost'], 'page')}" if m.get("lost") else None
    short = "stopped short" if m.get("truncated") else None
    return " and ".join(filter(None, (lost, short))) or None


def _notes(
    held: manifest.Manifest,
    record: manifest.Manifest,
    copies: tuple[Copy, Copy],
    diff: Diff,
    *,
    intact: bool,
) -> list[str]:
    """What a reader must know to weigh the lists, each only when it holds."""
    old, new = copies
    notes = []
    # A PDF is staged as served unless its spreads were cut.
    cleaned = record["kind"] != "pdf" or held.get("spreads_split") or record.get("spreads_split")
    was_by = _facts(held)["normalized_by"]
    if cleaned and was_by != _facts(record)["normalized_by"]:
        notes.append(
            f"The old copy was cleaned by pagespring {was_by}, so some edits may be pagespring's own."
        )
    if not intact:
        notes.append(
            "The old copy no longer matched its recorded hash, so some edits may not be the source's."
        )
    if short := _shortfall(record):
        notes.append(f"The new crawl {short}, so some gone pages may still be at the source.")
    if short := _shortfall(held):
        notes.append(f"The old crawl {short}, so some new pages may have been there before.")
    textless = sum(1 for p in new.pages if not p.text) if new.pages_by == "pdf-page" else 0
    if textless:
        notes.append(f"{_count(textless, 'page')} with no text: a change there is not seen.")
    lead_changed = old.lead.raw != new.lead.raw and old.lead.text != new.lead.text
    if lead_changed:
        notes.append("The text before the first page changed.")
    if diff.reordered:
        notes.append("The pages kept from the old copy are in another order.")
    if not (diff.new or diff.gone or diff.edited or lead_changed or diff.reordered):
        only = (
            "pictures or layout" if new.pages_by == "pdf-page" else "pictures, addresses or markup"
        )
        notes.append(f"No page's words changed, so only {only} did.")
    return notes


def _compare(
    slug_dir: Path, held: manifest.Manifest, clean: Path, record: manifest.Manifest
) -> ChangeRecord:
    if held["kind"] != record["kind"]:
        return _not_compared(f"the old copy is {held['kind']} and the new one {record['kind']}")
    held_file = slug_dir / held["deliverable"]
    if not held_file.is_file():
        return _not_compared(f"the old copy's file, {held['deliverable']}, is missing")
    old, new = read_copy(held_file, held["kind"]), read_copy(clean, record["kind"])
    if old.pages_by != new.pages_by:
        return _not_compared(
            f"the old copy's pages are told apart {_MARKS[old.pages_by]}, "
            f"the new one's {_MARKS[new.pages_by]}"
        )
    for name, copy in (("old", old), ("new", new)):
        if _repeats(copy):
            return _not_compared(f"two pages of the {name} copy have the same address")
    diff = diff_copies(old, new)
    return {
        "schema_version": _SCHEMA,
        "compared_at": now_iso(),
        "pages_by": new.pages_by,
        "was": _facts(held),
        "now": _facts(record),
        "new": diff.new,
        "gone": diff.gone,
        "edited": diff.edited,
        "same": diff.same,
        "moved": diff.moved,
        "notes": _notes(held, record, (old, new), diff, intact=deliverable_intact(slug_dir, held)),
    }


def compare_held(
    slug_dir: Path, held: manifest.Manifest, clean: Path, record: manifest.Manifest
) -> ChangeRecord:
    """The manual ``held`` describes in ``slug_dir`` against ``clean``, about to replace it as ``record``.
    Never raises: what stops the comparison becomes the record's reason."""
    if not usable(held):
        return _not_compared("the old copy's manifest is missing required fields")
    try:
        return _compare(slug_dir, held, clean, record)
    except Exception as exc:
        log_exception(
            exc, message_prepend="changes.not_compared", additional_context={"slug": slug_dir.name}
        )
        return _not_compared(f"{type(exc).__name__}: {exc}")


def write_changes(slug_dir: Path, changes: ChangeRecord) -> None:
    """Write ``changes.json``; a failure is logged, since the manual it describes is already staged."""
    text = json.dumps(changes, indent=2, ensure_ascii=False) + "\n"
    try:
        atomic_write_text(slug_dir / CHANGES_NAME, text, encoding="utf-8")
    except (OSError, ValueError) as exc:
        log_exception(
            exc, message_prepend="changes.not_written", additional_context={"slug": slug_dir.name}
        )


def counts(changes: ChangeRecord) -> str:
    """One line for ``refresh``: how many pages are new, gone, edited and the same."""
    if "reason" in changes:
        return f"not compared: {changes['reason']}"
    moved = f" ({changes['moved']} at a new address)" if changes["moved"] else ""
    lost = changes["now"].get("lost")
    return (
        f"{len(changes['new'])} new, {len(changes['gone'])} gone, {len(changes['edited'])} edited, "
        f"{changes['same']} same{moved}{f', {lost} not fetched' if lost else ''}"
    )


def read_changes(slug: str) -> tuple[str, ChangeRecord]:
    """The folded slug and its change record.

    Raises:
        InvalidInputError: ``slug`` folds to nothing.
        PreconditionError: no readable manifest, or no readable change record.
    """
    directory = slug_dir(slug)
    if manifest.read_manifest(directory) is None:
        raise PreconditionError(f"no readable manifest for {directory.name} — ingest it first")
    path = directory / CHANGES_NAME
    if not path.is_file():
        raise PreconditionError(
            f"{directory.name} has no change record: one is written when a refresh, or an ingest "
            "from the same source, replaces the manual"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        data = None
    wanted = NotCompared if isinstance(data, dict) and "reason" in data else Compared
    if not isinstance(data, dict) or not wanted.__required_keys__ <= data.keys():
        raise PreconditionError(f"{path} cannot be read; the next change at the source replaces it")
    return directory.name, cast("ChangeRecord", data)
