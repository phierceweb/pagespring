"""Drops a markdown page's standalone ``<script>`` and ``<style>`` blocks, as CommonMark reads them,
not kramdown or GitHub; one inside a quoted attribute spanning blank lines goes too."""

from __future__ import annotations

import re
from typing import NamedTuple

from markdown_it import MarkdownIt
from markdown_it.token import Token
from pw_foundation.log import get_logger

_PARSER = MarkdownIt("commonmark")
# At DEBUG it logs every rule it tries on every block, which a configured LOG_FILE would record.
_INFO = 20
get_logger("markdown_it").setLevel(_INFO)

_ELEMENT_RE = re.compile(r" {0,3}<(?:script|style)(?=[\s/>])", re.IGNORECASE | re.ASCII)
# A page holding one of these stays whole: it may show a script's source as text, or, with a CR,
# its lines may not be the parser's.
_PAGE_REFUSALS = (
    ("template-page", re.compile(r"\{%|\{\{<")),
    ("text-element-page", re.compile(r"<(?:xmp|plaintext|textarea)", re.IGNORECASE)),
    ("cr-line-ending", re.compile(r"\r")),
)
_WS = r"[ \t\n\f]"
_ATTRIBUTE = (
    rf"{_WS}+([A-Za-z_:][A-Za-z0-9_.:-]*)"
    rf"(?:{_WS}*=({_WS}*(?:\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+)))?"
)
_ATTRIBUTE_RE = re.compile(_ATTRIBUTE)
_START_RE = re.compile(
    rf" {{0,3}}<(script|style)((?:{_ATTRIBUTE})*+){_WS}*/?>", re.IGNORECASE | re.ASCII
)
_CLOSER_RE = {
    name: re.compile(rf"</{name}(?=[ \t\n\f/>])", re.IGNORECASE | re.ASCII)
    for name in ("script", "style")
}
# CommonMark ends a script or style block at any of these, its own or not.
_ANY_CLOSER_RE = re.compile(r"</(?:script|style|pre|textarea)>", re.IGNORECASE | re.ASCII)
_BLOCK_END_RE = re.compile(rf"</[a-z]+{_WS}*>{_WS}*", re.IGNORECASE | re.ASCII)
_TYPES = {
    "script": {"", "text/javascript", "application/javascript", "module"},
    "style": {"", "text/css"},
}
# Wider than a fence: any run of three after quote, list and indent marks.
_FENCE_LIKE_RE = re.compile(r"^[ \t>*+\-.)\d]*(?:```|~~~)", re.MULTILINE)
# Where such a block ends is in doubt, so what reads as a block after it may be a sample's text.
_UNCLEAR_END = {"self-closing", "cut-short"}


class Stripped(NamedTuple):
    text: str
    removed: int
    refused: list[str]  # why blocks stayed, or why the page was left whole


def _types(attributes: str) -> list[str]:
    return [
        (m[2] or "").strip().strip("\"'").strip().lower()
        for m in _ATTRIBUTE_RE.finditer(attributes)
        if m[1].lower() == "type"
    ]


def _refusal(token: Token, lines: list[str]) -> str | None:
    """Why the block stays, or None when it can go."""
    if token.level != 0:
        return "nested"
    block = token.content
    if token.map is None or "\n".join(lines[slice(*token.map)]) != block.removesuffix("\n"):
        return "source-differs"
    start = _START_RE.match(block)
    if start is None:
        return "start-tag"
    if start[0].endswith("/>"):
        return "self-closing"
    name = start[1].lower()
    if any(kind not in _TYPES[name] for kind in _types(start[2])):
        return "type"
    closer = _CLOSER_RE[name].search(block, start.end())
    if closer is None:
        return "cut-short" if _ANY_CLOSER_RE.search(block) else "unclosed"
    if _BLOCK_END_RE.fullmatch(block, closer.start()) is None:
        return "text-after-close"
    if name == "script" and "<!--" in block[start.end() : closer.start()]:
        return "comment-in-script"
    return "fence-line" if _FENCE_LIKE_RE.search(block) else None


def _shape(tokens: list[Token]) -> list[tuple[str, str, str, str, int]]:
    return [(t.type, t.tag, t.content, t.info, t.level) for t in tokens]


def strip_hidden_blocks(md: str) -> Stripped:
    """``md`` with each block it is sure of left as one blank line; ``audit`` counts by its own
    reading, so its figure need not match ``refused``."""
    if not re.search(r"<(?:script|style)", md, re.IGNORECASE):
        return Stripped(md, 0, [])
    if page := [reason for reason, trait in _PAGE_REFUSALS if trait.search(md)]:
        return Stripped(md, 0, page)
    lines = md.split("\n")
    refused: list[str] = []
    spans: list[tuple[int, int]] = []
    rest: list[Token] = []
    for token in _PARSER.parse(md):
        if token.type == "html_block" and _ELEMENT_RE.match(token.content):
            reason = _refusal(token, lines)
            if reason is None and token.map is not None:
                spans.append((token.map[0], token.map[1]))
                continue
            refused.append(reason or "source-differs")
        rest.append(token)
    if not spans:
        return Stripped(md, 0, refused)
    if _UNCLEAR_END.intersection(refused):
        return Stripped(md, 0, [*refused, "unclear-end"])
    for start, end in reversed(spans):
        lines[start:end] = [""]
    text = "\n".join(lines)
    if _shape(_PARSER.parse(text)) != _shape(rest):
        return Stripped(md, 0, [*refused, "reparse-differs"])
    return Stripped(text, len(spans), refused)
