"""A deliverable as pages of the words a reader sees, for ``changes`` to compare: what tells its pages
apart, each page's title, and its text in blocks."""

from __future__ import annotations

import html
import re
import unicodedata
from functools import cached_property
from pathlib import Path
from typing import Literal, NamedTuple
from urllib.parse import unquote

import pypdfium2 as pdfium

from pagespring import _unrendered
from pagespring._page_edges import BLOCK_TAGS
from pagespring.patterns._md_code import prose_outside_code

PagesBy = Literal["source", "apple-id", "pdf-page", "whole"]

_APPLE_SECTION_RE = re.compile(r'^<section data-slug="([^"]*)">', re.MULTILINE)
_HIDDEN_RE = re.compile(r"<(script|style)(?=[\s/>]).*?</\1\s*>", re.DOTALL | re.IGNORECASE)
# A quote opens a value, which may hold ``>``, only after ``=``: Apple's guides hold ``<a "="" …>``. An
# autolink (``<https://…>``) is text, so a name ends at a space, a slash or the tag's own end.
_NAME = r"([A-Za-z][A-Za-z0-9-]*(?::[A-Za-z][\w-]*)?)(?=[\s/>])"
_TAG_RE = re.compile(
    rf"""<!--.*?-->|<[!?][A-Za-z][^<>]*>|</?{_NAME}(?:(?:=\s*"[^"]*"|=\s*'[^']*'|[^<>])*+>|[^<>]*>)""",
    re.DOTALL,
)
_BLOCK_NAMES = frozenset([*BLOCK_TAGS.split("|"), "h1", "h2", "h3", "h4", "h5", "h6"])
_BREAK = "\0"
# The text of ``[text](target)`` or ``![text](target "title")``; a target may hold paired parentheses.
_MD_TARGET = (
    r"""\(\s*(?:<[^<>\n]*>|[^\s()]*(?:\([^\s()]*\)[^\s()]*)*)(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)"""
)
_MD_LINK_RE = re.compile(rf"!?\[([^\[\]]*)\]{_MD_TARGET}")
_HTML_HEADING = r"<h([1-6])(?=[\s>])[^>]*>(.*?)</h\1\s*>"
_HTML_HEADING_RE = re.compile(_HTML_HEADING, re.DOTALL | re.IGNORECASE)
_MD_HEADING_RE = re.compile(
    rf"{_HTML_HEADING}|^ {{0,3}}#{{1,6}}[ \t]+(.+?)(?:[ \t]+#+)?[ \t]*$",
    re.DOTALL | re.IGNORECASE | re.MULTILINE,
)


def _words(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def _html_blocks(chunk: str) -> list[str]:
    def tag(m: re.Match[str]) -> str:
        return _BREAK if m[1] and m[1].lower() in _BLOCK_NAMES else " "

    text = _TAG_RE.sub(tag, _HIDDEN_RE.sub(" ", chunk.replace(_BREAK, " ")))
    return [words for part in text.split(_BREAK) if (words := _words(html.unescape(part)))]


def _markdown_blocks(chunk: str) -> list[str]:
    text = _TAG_RE.sub(" ", chunk)
    # Twice, for a picture that is itself a link's text.
    text = _MD_LINK_RE.sub(r"\1", _MD_LINK_RE.sub(r"\1", text))
    return [words for line in text.splitlines() if (words := _words(line))]


class Page:
    """One page: ``key`` names it in its manual, ``raw`` is its markup or a PDF page's text."""

    def __init__(self, key: str, raw: str, kind: str, fallback: str) -> None:
        self.key, self.raw = key, raw
        self._kind, self._fallback = kind, fallback

    @cached_property
    def blocks(self) -> list[str]:
        """The page's text cut where a block, or a line of markdown or PDF text, ends."""
        if self._kind == "html":
            return _html_blocks(self.raw)
        if self._kind == "markdown":
            return _markdown_blocks(self.raw)
        return [words for line in self.raw.splitlines() if (words := _words(line))]

    @cached_property
    def text(self) -> str:
        """Every word of the page, one space between them."""
        return " ".join(self.blocks)

    @cached_property
    def title(self) -> str:
        """The first heading that holds words, else what the page's mark or number calls it."""
        if self._kind == "pdf":
            return self._fallback
        if self._kind == "markdown":
            headings = (
                " ".join(_markdown_blocks(m[2] or m[3] or ""))
                for m in _MD_HEADING_RE.finditer(prose_outside_code(self.raw))
            )
        else:
            headings = (" ".join(_html_blocks(m[2])) for m in _HTML_HEADING_RE.finditer(self.raw))
        return next(filter(None, headings), self._fallback)


class Copy(NamedTuple):
    """One staged copy of a manual, cut into pages."""

    pages_by: PagesBy
    lead: Page  # what stands before the first page, not a page itself
    pages: list[Page]


def _marked(text: str, kind: str, marks: list[re.Match[str]], by: PagesBy) -> Copy:
    ends = [m.start() for m in marks[1:]] + [len(text)]
    pages = []
    for mark, end in zip(marks, ends, strict=True):
        name = mark[1]
        if by == "apple-id":
            key, fallback = name.rsplit("-", 1)[-1], name
        else:
            key, fallback = name, unquote(name.rstrip("/").rsplit("/", 1)[-1])
        pages.append(Page(key, text[mark.end() : end], kind, fallback))
    return Copy(by, Page("", text[: marks[0].start()], kind, ""), pages)


def _read_pdf(path: Path) -> Copy:
    pdf = pdfium.PdfDocument(str(path))
    try:
        pages = [
            Page(str(n), pdf[n - 1].get_textpage().get_text_range(), "pdf", f"p. {n}")
            for n in range(1, len(pdf) + 1)
        ]
    finally:
        pdf.close()
    return Copy("pdf-page", Page("", "", "pdf", ""), pages)


def read_copy(path: Path, kind: str) -> Copy:
    """``path`` cut at its source marks, its Apple sections or its PDF pages; one page when it has at
    most one mark. Raises what a file that cannot be read raises."""
    if kind == "pdf":
        return _read_pdf(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    marks = _unrendered.page_markers(text)
    if len(marks) > 1:
        return _marked(text, kind, marks, "source")
    sections = list(_APPLE_SECTION_RE.finditer(text))
    if len(sections) > 1:
        return _marked(text, kind, sections, "apple-id")
    return Copy("whole", Page("", "", kind, ""), [Page("whole", text, kind, "the whole manual")])
