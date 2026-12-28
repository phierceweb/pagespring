"""Page chrome a pattern did not strip shows as the same block at the edge of most pages; a page
is one ``<!-- source: … -->`` part of the deliverable."""

from __future__ import annotations

import re
from collections import Counter

from pagespring import _unrendered
from pagespring.patterns._md_code import prose_outside_code

# A code sample is not chrome, however many pages end with the same one.
_HTML_CODE_RE = re.compile(
    r"<(pre|code)(?=[\t\n\f\r />])[^>]*>.*?</\1\s*>", re.DOTALL | re.IGNORECASE
)
_HEADING_RE = re.compile(r"<h[1-6]\b.*?</h[1-6]>", re.DOTALL | re.IGNORECASE)
# The tags that end a block of text; headings are left out here, removed before the split.
BLOCK_TAGS = (
    "p|li|div|section|article|td|th|tr|table|ul|ol|dl|dt|dd|figure|figcaption|nav|aside|"
    "header|footer|blockquote|pre|br|hr|button|summary|details"
)
_BLOCK_TAG_RE = re.compile(rf"</?(?:{BLOCK_TAGS})\b[^>]*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")

_EDGE_BLOCKS = 3
_MIN_PAGES = 8
_MIN_SHARE_PCT = 80
# Chrome is short: a longer block is a paragraph of the manual, a shorter one a bullet or a rule.
_MIN_CHARS, _MAX_CHARS = 4, 200
# Only this much of each end of a long reading is split into blocks; nothing further in is seen.
_WINDOW = 4000


def _blocks(chunk: str, kind: str) -> list[str]:
    """Short blocks in order, less ``<hN>`` headings (html) or ``#`` lines (markdown)."""
    if kind == "markdown":
        parts = [line for line in chunk.splitlines() if not line.lstrip().startswith("#")]
    else:
        parts = _BLOCK_TAG_RE.split(_HEADING_RE.sub(" ", chunk))
    texts = (_SPACE_RE.sub(" ", _TAG_RE.sub("", part)).strip() for part in parts)
    return [text for text in texts if _MIN_CHARS <= len(text) <= _MAX_CHARS]


def _edge_blocks(page: str, kind: str) -> set[str]:
    if len(page) <= 2 * _WINDOW:
        blocks = _blocks(page, kind)
        return set(blocks[:_EDGE_BLOCKS] + blocks[-_EDGE_BLOCKS:])
    head, tail = _blocks(page[:_WINDOW], kind), _blocks(page[-_WINDOW:], kind)
    return set(head[:_EDGE_BLOCKS] + tail[-_EDGE_BLOCKS:])


def _reading(page: str, kind: str) -> str:
    """One page, its marker first, without code or what ``_unrendered.found`` counts; read alone,
    so nothing a page leaves open, nor its own markup rule, reaches another page."""
    page = _unrendered.without_found(page, kind=kind)
    return prose_outside_code(page) if kind == "markdown" else _HTML_CODE_RE.sub(" ", page)


def repeated_edge_blocks(text: str, *, kind: str) -> list[tuple[str, int, int]]:
    """Each short block among the first or last short blocks of most pages, as (block, pages with
    it, pages), most frequent first; few pages or no page markers give none."""
    markers = _unrendered.page_markers(text)
    if len(markers) < _MIN_PAGES:
        return []
    ends = [marker.start() for marker in markers[1:]] + [len(text)]
    carried: Counter[str] = Counter()
    for marker, end in zip(markers, ends, strict=True):
        carried.update(_edge_blocks(_reading(text[marker.start() : end], kind), kind))
    hits = [
        (block, count, len(markers))
        for block, count in carried.items()
        if count * 100 >= _MIN_SHARE_PCT * len(markers)
    ]
    return sorted(hits, key=lambda hit: (-hit[1], hit[0]))
