"""Text a deliverable holds that a reader rarely sees: a ``<script>`` or ``<style>`` body, or
anything inside an ``<iframe>``. ``audit`` counts it; no step after normalize removes it."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import NamedTuple
from urllib.parse import urlsplit

from pagespring.patterns._md_code import fence_closes, fence_open

# A page is what a source marker opens at the start of a line; markdown is read only on a page
# taken from a markdown file. Unanchored, the search keeps its fast literal prefix.
_PAGE_RE = re.compile(r"<!-- source: (.*?) -->")
_MARKDOWN_FILES = (".md", ".mdx")
# A block opens a line, as CommonMark's HTML block does; mid-line it is prose or a flattened sample.
_MD_OPEN_RE = re.compile(r" {0,3}<(script|style)(?=[ \t>]|$)", re.IGNORECASE | re.ASCII)
# ASCII only, as a parser reads a tag name: Unicode folding takes ``ı`` for i and ``ſ`` for s.
_HTML_OPEN_RE = re.compile(
    r"<(iframe|script|style)(?=[\t\n\f\r />])[^<>]*>", re.IGNORECASE | re.ASCII
)
_TAG_END_RE = re.compile(r"[^<>]*>")
_CLOSE_RE = {
    name: re.compile(rf"</{name}[\t\n\f\r ]*>", re.IGNORECASE | re.ASCII)
    for name in ("iframe", "script", "style")
}


class _Element(NamedTuple):
    name: str
    start: int  # the span a removal of the whole element takes
    end: int
    inner_start: int
    inner_end: int


def page_markers(text: str) -> list[re.Match[str]]:
    """The source markers that start a line, each opening a page; one cannot span a line, so one
    found mid-line never hides one that starts the next."""
    return [m for m in _PAGE_RE.finditer(text) if m.start() == 0 or text[m.start() - 1] == "\n"]


def _markdown_pages(text: str) -> Iterator[tuple[int, int]]:
    """Spans of the pages whose source marker names a markdown file: an rST or text file, or text a
    search index held, reads a line-start ``<script>`` as a sample, so its page is not counted."""
    markers = page_markers(text)
    for i, marker in enumerate(markers):
        end = markers[i + 1].start() if i + 1 < len(markers) else len(text)
        try:
            path = urlsplit(marker[1]).path
        except ValueError:
            continue
        if path.lower().endswith(_MARKDOWN_FILES):
            yield marker.start(), end


def _md_block(
    text: str, pos: int, opened: re.Match[str], unclosed: set[str], end: int
) -> _Element | None:
    """The element opening at line start ``pos`` and closing before ``end``, with the rest of its
    closing line when that is blank; None when its tag or the element never closes."""
    name = opened[1].lower()
    tag = None if name in unclosed else _TAG_END_RE.match(text, pos + opened.end(), end)
    if tag is None:
        return None
    close = _CLOSE_RE[name].search(text, tag.end(), end)
    if close is None:
        # No later opener of this name can close either, which keeps a run of them linear.
        unclosed.add(name)
        return None
    newline = text.find("\n", close.end(), end)
    line_end = end if newline < 0 else newline + 1
    stop = close.end() if text[close.end() : line_end].strip() else line_end
    return _Element(name, pos, stop, tag.end(), close.start())


def _md_elements(text: str, start: int, end: int) -> Iterator[_Element]:
    """Script and style blocks outside fences on the page ``text[start:end]``; text left after a
    closing tag is read as a fresh line."""
    pos = start
    fence: str | None = None
    unclosed: set[str] = set()
    while pos < end:
        newline = text.find("\n", pos, end)
        line_end = end if newline < 0 else newline + 1
        bare = text[pos:line_end].rstrip("\r\n")
        if fence is not None:
            if fence_closes(bare, fence):
                fence = None
            pos = line_end
            continue
        opened = _MD_OPEN_RE.match(bare)
        element = _md_block(text, pos, opened, unclosed, end) if opened else None
        if element is None:
            fence = fence_open(bare)
            pos = line_end
            continue
        yield element
        pos = element.end


def _html_elements(text: str) -> Iterator[_Element]:
    """Iframe, script and style elements; one's content is raw text, so no element opens in it.
    Comments are not read, so an opener written in one pairs with the next closing tag."""
    pos = 0
    unclosed: set[str] = set()
    while (opened := _HTML_OPEN_RE.search(text, pos)) is not None:
        name = opened[1].lower()
        close = None if name in unclosed else _CLOSE_RE[name].search(text, opened.end())
        if close is None:
            unclosed.add(name)
            pos = opened.end()
            continue
        yield _Element(name, opened.start(), close.end(), opened.end(), close.start())
        pos = close.end()


def _elements(text: str, kind: str) -> Iterator[_Element]:
    if kind != "markdown":
        return _html_elements(text)
    return (el for start, end in _markdown_pages(text) for el in _md_elements(text, start, end))


def _holds_text(text: str, element: _Element) -> bool:
    return bool(text[element.inner_start : element.inner_end].strip())


def found(text: str, *, kind: str) -> tuple[int, int]:
    """How many unrendered elements ``text`` holds and the characters inside them; an html iframe
    counts only when it holds text, a markdown one never."""
    count = chars = 0
    for element in _elements(text, kind):
        if element.name == "iframe" and not _holds_text(text, element):
            continue
        count += 1
        chars += element.inner_end - element.inner_start
    return count, chars


def without_found(text: str, *, kind: str) -> str:
    """``text`` less every element ``found`` counts, whole: a reading for a check to judge, never
    staged."""
    out: list[str] = []
    pos = 0
    for element in _elements(text, kind):
        if element.name == "iframe" and not _holds_text(text, element):
            continue
        out.append(text[pos : element.start])
        pos = element.end
    out.append(text[pos:])
    return "".join(out)
