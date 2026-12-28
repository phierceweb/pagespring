"""What differs between two copies of a manual, page by page: pages new, gone and edited, how far each
edit goes, and how many pages only moved."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from difflib import SequenceMatcher
from typing import NamedTuple, TypedDict

from pagespring._page_split import Copy, Page

EXCERPT_CHARS = 60
# Past this many words on the two sides of one run of differing blocks, no words are compared.
_MAX_RUN_WORDS = 20_000


class PageRef(TypedDict):
    page: str  # the page's key: its source URL, Apple id or PDF page number
    title: str


class EditedPage(PageRef):
    added: int  # words
    removed: int
    was: str  # the first run of words that differs, cut short
    now: str


class Diff(NamedTuple):
    new: list[PageRef]
    gone: list[PageRef]
    edited: list[EditedPage]  # largest first
    same: int
    moved: int  # of ``same``, pages found at a new address
    reordered: bool


def _opcodes(a: Sequence[str], b: Sequence[str]) -> Sequence[tuple[str, int, int, int, int]]:
    # autojunk leaves out any item that is over 1% of a list of 200 or more, such as a common word.
    return SequenceMatcher(None, a, b, autojunk=False).get_opcodes()


def _excerpt(words: list[str]) -> str:
    return " ".join(words[:EXCERPT_CHARS])[:EXCERPT_CHARS]


def _edit(old: Page, new: Page, title: str) -> EditedPage:
    """The words added and removed: blocks compared first, words only inside the runs that differ,
    since comparing a long page word by word takes most of a minute."""
    added = removed = 0
    first: tuple[str, str] | None = None
    for op, i, j, k, m in _opcodes(old.blocks, new.blocks):
        if op == "equal":
            continue
        was, now = " ".join(old.blocks[i:j]).split(), " ".join(new.blocks[k:m]).split()
        too_long = len(was) + len(now) > _MAX_RUN_WORDS
        runs = [("replace", 0, len(was), 0, len(now))] if too_long else _opcodes(was, now)
        for run, a, b, c, d in runs:
            if run != "equal":
                removed += b - a
                added += d - c
                first = first or (_excerpt(was[a:b]), _excerpt(now[c:d]))
    was_text, now_text = first or ("", "")
    return {
        "page": new.key,
        "title": title,
        "added": added,
        "removed": removed,
        "was": was_text,
        "now": now_text,
    }


def _largest_first(edited: list[EditedPage]) -> list[EditedPage]:
    return sorted(edited, key=lambda e: -(e["added"] + e["removed"]))


def _ref(page: Page) -> PageRef:
    return {"page": page.key, "title": page.title}


def _diff_marked(old: list[Page], new: list[Page]) -> Diff:
    held = {p.key: p for p in old}
    served = {p.key for p in new}
    added = [p for p in new if p.key not in held]
    gone = [p for p in old if p.key not in served]
    unpaired: dict[str, list[Page]] = defaultdict(list)
    if gone:
        for page in added:
            unpaired[page.text].append(page)
    moved_from, moved_to = set(), set()
    for page in gone:
        if page.text and unpaired[page.text]:
            moved_from.add(page.key)
            moved_to.add(unpaired[page.text].pop(0).key)
    edited = [
        _edit(held[p.key], p, p.title)
        for p in new
        if p.key in held and held[p.key].raw != p.raw and held[p.key].text != p.text
    ]
    return Diff(
        new=[_ref(p) for p in added if p.key not in moved_to],
        gone=[_ref(p) for p in gone if p.key not in moved_from],
        edited=_largest_first(edited),
        same=len(new) - len(added) - len(edited) + len(moved_to),
        moved=len(moved_to),
        reordered=[p.key for p in old if p.key in served] != [p.key for p in new if p.key in held],
    )


def _diff_aligned(old: list[Page], new: list[Page]) -> Diff:
    """PDF pages, which carry no key: equal pages are aligned, and the pages between them pair in order."""
    added: list[PageRef] = []
    gone: list[PageRef] = []
    edited: list[EditedPage] = []
    same = 0
    for op, i, j, k, m in _opcodes([p.text for p in old], [p.text for p in new]):
        if op == "equal":
            same += j - i
            continue
        paired = min(j - i, m - k)
        for was, now in zip(old[i : i + paired], new[k : k + paired], strict=True):
            title = now.title if was.key == now.key else f"{now.title} (was {was.title})"
            edited.append(_edit(was, now, title))
        gone += [_ref(p) for p in old[i + paired : j]]
        added += [_ref(p) for p in new[k + paired : m]]
    return Diff(added, gone, _largest_first(edited), same, moved=0, reordered=False)


def diff_copies(old: Copy, new: Copy) -> Diff:
    """``new`` against ``old``, two copies whose pages are told apart the same way by unique keys."""
    if new.pages_by == "pdf-page":
        return _diff_aligned(old.pages, new.pages)
    return _diff_marked(old.pages, new.pages)
