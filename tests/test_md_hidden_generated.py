"""``strip_hidden_blocks`` over generated pages. What must survive and what must go is known from
how each page was put together, not from a parser."""

from __future__ import annotations

import random
import re
from collections import Counter
from itertools import pairwise
from typing import NamedTuple

import pytest
from markdown_it import MarkdownIt

from pagespring.patterns import github_markdown
from pagespring.patterns._md_hidden import Stripped, strip_hidden_blocks

_PAGES = 4000
_OPENER_RE = re.compile(r" {0,3}<(script|style)", re.IGNORECASE)


class Piece(NamedTuple):
    kind: str
    text: str
    # A solid piece ends whatever container came before and starts none.
    solid: bool = False
    trait: bool = False  # keeps the whole page


class Page(NamedTuple):
    text: str
    kinds: list[str]
    alone: bool  # every isolated block stands alone at top level on a page with no refusal


class _Maker:
    def __init__(self, seed: int) -> None:
        self.r = random.Random(seed)
        self.n = 0

    def shown(self) -> str:
        self.n += 1
        return f"SHOWN{self.n:03d}X"

    def hidden(self) -> str:
        self.n += 1
        return f"HIDDEN{self.n:03d}X"

    def prose(self) -> Piece:
        a, b = self.shown(), self.shown()
        text = self.r.choice(
            [
                f"Text {a} and {b}.",
                f"# Heading {a}\n\nText {b}.",
                f"Title {a}\n-----\n{b}",
                f"Text {a} more {b}.",
                f"Text {a}\f{b}\x0bend.",
                f"Inline `<script>` {a} and <b>{b}</b>.",
                f"***\n\n| a |\n|---|\n| {a} |\n\n{b}",
            ]
        )
        return Piece("prose", text, solid=True)

    def fence(self) -> Piece:
        mark = self.r.choice("`~") * self.r.randint(3, 6)
        inner = [
            f"<script>{self.shown()}</script>",
            f"<style>\n{self.shown()}\n</style>",
            f"> {mark}",
            f"    {mark}",
            mark[:-1] if len(mark) > 3 else "``",
            self.shown(),
        ]
        self.r.shuffle(inner)
        body = self.r.choice(["\n", "\n\n"]).join(inner[: self.r.randint(2, 6)])
        return Piece("fence", f"{mark}html\n{body}\n{mark}", solid=True)

    def indented(self) -> Piece:
        return Piece("indented", f"    <script>\n    {self.shown()}\n    </script>")

    def listed(self) -> Piece:
        mark = self.r.choice(["- ", "* ", "1. "])
        pad = " " * len(mark)
        tail = self.r.choice(["", f"\n\n{pad}<script>{self.shown()}</script>"])
        return Piece("list", f"{mark}{self.shown()}\n{mark}{self.shown()}{tail}")

    def quoted(self) -> Piece:
        return Piece("quote", f"> {self.shown()}\n>\n> <script>{self.shown()}</script>")

    def refused(self) -> Piece:
        s = self.shown()
        text, unclear_end = self.r.choice(
            [
                (f"<script>a()</script> {s}", False),
                (f"<style>a {{}}</style> {s}", False),
                (f'<script src="x.js" />\n{s}\n</script>', True),
                (f'<script src="x.js" />\n\n{s}', True),
                (f'<script type="math/tex">{s}</script>', False),
                (f'<script type="text/template">\n<p>{s}</p>\n</script>', False),
                (f"<script>\n<!--\na('<script>');\n{s}\n</script>", False),
                (f"<script>\n```\n{s}\n```\n</script>", False),
                (f"<script>\n> ~~~\n{s}\n</script>", False),
                (f"<script>a('</script>'); {s}", False),
                (f"<script>a('</style>'); {s}\n</script>", True),
                (f'<script a=b"c>{s}</script>', False),
            ]
        )
        return Piece("refused", text, trait=unclear_end)

    def template(self) -> Piece:
        s = self.shown()
        sample = f"<script>\n{s}\n</script>"
        text = self.r.choice(
            [
                f"{{% highlight html %}}\n{sample}\n{{% endhighlight %}}",
                f"See {{{{< code >}}}}\n\n{sample}\n\n{{{{< /code >}}}}",
                f"{{{{% tab %}}}}\n\n{sample}\n\n{{{{% /tab %}}}}",
                f"Mid-line {{% raw %}} {s}",
            ]
        )
        return Piece("template", text, trait=True)

    def text_element(self) -> Piece:
        name = self.r.choice(["xmp", "XMP", "textarea", "plaintext"])
        lead = self.r.choice(["", "Paste: "])
        text = f"{lead}<{name}>\n\n<script>{self.shown()}</script>\n\n</{name}>"
        return Piece("text-element", text, trait=True)

    def attribute(self) -> Piece:
        body = self.r.choice(["a", f"<script>{self.hidden()}</script>"])
        return Piece("attribute", f'<div title="\n\n{body}\n\n">\n\n{self.shown()}\n\n</div>')

    def isolated(self) -> Piece:
        h = self.hidden()
        return Piece(
            "isolated",
            self.r.choice(
                [
                    f"<script>\n{h}\n</script>",
                    f"<script>{h}</script>",
                    f"<script>\na();\n\n# {h}\n\n- b\n</script>  ",
                    f"<style>\n.a {{ b: {h} }}\n\n    c\n</style>",
                    f'<script src="{h}.js"></script>',
                    f"<SCRIPT type='module'>\n{h}\n</SCRIPT>",
                    f'<script\n  src="{h}.js"\n  defer></script>',
                    f"<STYLE TYPE=text/css>\n> {h}\n</STYLE>",
                ]
            ),
        )

    def page(self) -> Page:
        makers = [self.isolated] * 5 + [self.prose] * 5 + [self.fence] * 3
        makers += [self.indented, self.listed, self.quoted, self.attribute]
        makers += self.r.choice([[], [self.refused] * 2, [self.template], [self.text_element]])
        pieces = [self.r.choice(makers)() for _ in range(self.r.randint(2, 9))]
        if self.r.random() < 0.05:
            # Last, since all that follows an unclosed script is inside it.
            pieces.append(Piece("unclosed", f"<script>\n{self.shown()}"))
        text = pieces[0].text
        for before, piece in pairwise(pieces):
            # An HTML block runs on to a blank line, so what follows a ``</div>`` starts after one.
            gaps = ["\n\n", "\n\n", "\n\n\n"] + ["\n"] * (before.kind != "attribute")
            text += self.r.choice(gaps) + piece.text
        text += self.r.choice(["", "\n", "\n\n"])
        crlf = self.r.random() < 0.05
        kinds = [p.kind for p in pieces] + ["crlf"] * crlf
        if crlf:
            text = text.replace("\n", "\r\n")
        return Page(text, kinds, not crlf and self._alone(pieces))

    @staticmethod
    def _alone(pieces: list[Piece]) -> bool:
        if any(p.trait for p in pieces):
            return False
        # A removal between two containers could join them, which keeps the page whole.
        rest = [p for p in pieces if p.kind != "isolated"]
        return all(a.solid or b.solid for a, b in pairwise(rest))


@pytest.fixture(scope="module")
def pages() -> list[Page]:
    return [_Maker(seed).page() for seed in range(_PAGES)]


def test_what_a_page_shows_survives(pages):
    for page in pages:
        out = strip_hidden_blocks(page.text).text
        lost = set(re.findall(r"SHOWN\d+X", page.text)) - set(re.findall(r"SHOWN\d+X", out))
        assert not lost, f"{lost} left {page.text!r}"


def test_an_isolated_block_goes(pages):
    checked = 0
    for page in pages:
        if page.alone and "isolated" in page.kinds and "attribute" not in page.kinds:
            result = strip_hidden_blocks(page.text)
            assert "HIDDEN" not in result.text, page.text
            assert result.removed == page.kinds.count("isolated"), page.text
            checked += 1
    assert checked > _PAGES // 10


def _block_lines(lines: list[str], start: int, name: str) -> int:
    """How many lines the element opening at ``start`` covers, to its first closing tag."""
    closer = f"</{name.lower()}>"
    return next(i for i, line in enumerate(lines[start:], 1) if closer in line.lower())


def _whole_blocks_cut(before: str, after: str) -> int:
    """How many blocks ``after`` lacks. Each cut starts at an opening line, ends at that element's
    closing line and leaves one empty line; every other line is ``before``'s, in order."""
    source = before.split("\n")
    i = cut = 0
    for line in after.split("\n"):
        assert i < len(source), (line, before)
        if line == source[i]:
            i += 1
            continue
        opener = _OPENER_RE.match(source[i])
        assert opener is not None and line == "", (line, source[i], before)
        i += _block_lines(source, i, opener[1])
        cut += 1
    assert i == len(source), before
    return cut


def test_the_output_is_the_input_less_whole_blocks(pages):
    cuts = 0
    for page in pages:
        result = strip_hidden_blocks(page.text)
        assert _whole_blocks_cut(page.text, result.text) == result.removed, page.text
        cuts += result.removed
    assert cuts > _PAGES // 2


_LEADS = {
    "none": "",
    "title": "---\ntitle: Guide\n---\n\n",
    "opener in front matter": "---\ntitle: Guide\nabout: >-\n  <script> tags load code\n---\n\n",
    "element in front matter": "---\ntitle: Guide\nhead: |\n  <style>\n  a {}\n  </style>\n---\n\n",
    "template in front matter": "---\ntitle: Guide\nabout: 'a {% raw %} tag'\n---\n\n",
    "block above a title": "---\ntitle: Guide\n---\n\n<script>a()</script>\n\n# Guide\n\n",
    "block above a ruled note": "<style>\na {}\n</style>\n\n---\nwarning: SHOWN999X\n---\n\n",
}
_TAILS = [
    "",
    "\n\n![a](img/a.png) and <img src='b.png'>",
    "\n\n[^1]: Note\n\n    ![b](b.png)",
    "\n\n- item\n\n        ![c](c.png)",
]


def test_a_staged_page_is_the_page_less_whole_blocks(tmp_path, monkeypatch):
    """Front matter, the title and image refs come out as they do with no block dropped."""
    file = tmp_path / "0000-a.md"
    cuts: Counter[str] = Counter()
    for seed in range(_PAGES // 2):
        maker = _Maker(seed)
        lead = maker.r.choice(list(_LEADS))
        body = maker.page().text.replace("\r\n", "\n") + maker.r.choice(_TAILS)
        file.write_text(f"<!-- source: https://example.com/docs/a.md -->\n\n{_LEADS[lead]}{body}\n")
        staged, removed = github_markdown._page_markdown(file)
        with monkeypatch.context() as m:
            m.setattr(github_markdown, "strip_hidden_blocks", lambda md: Stripped(md, 0, []))
            whole, _none = github_markdown._page_markdown(file)

        assert _whole_blocks_cut(whole, staged) == removed
        assert set(re.findall(r"SHOWN\d+X", whole)) == set(re.findall(r"SHOWN\d+X", staged))
        cuts[lead] += removed
    assert min(cuts[lead] for lead in _LEADS) > _PAGES // 50, cuts


def test_the_rest_of_the_page_renders_the_same(pages):
    """Not an independent check: it renders with the parser the rule reads with."""
    md = MarkdownIt("commonmark")

    def text(markdown: str) -> str:
        html = re.sub(
            r"<(script|style)\b.*?</\1>", "", md.render(markdown), flags=re.DOTALL | re.IGNORECASE
        )
        return re.sub(r"\s+", " ", html).strip()

    for page in pages[: _PAGES // 4]:
        assert text(strip_hidden_blocks(page.text).text) == text(page.text), page.text


def test_the_generator_reaches_every_shape(pages):
    seen = Counter(kind for page in pages for kind in set(page.kinds))
    for kind in [
        "prose",
        "fence",
        "indented",
        "list",
        "quote",
        "refused",
        "template",
        "text-element",
        "attribute",
        "isolated",
        "unclosed",
        "crlf",
    ]:
        assert seen[kind] > _PAGES // 50, (kind, seen)
    reasons = Counter(r for page in pages for r in strip_hidden_blocks(page.text).refused)
    assert set(reasons) >= {
        "template-page", "text-element-page", "cr-line-ending", "nested", "start-tag",
        "self-closing", "type", "unclosed", "text-after-close", "comment-in-script",
        "fence-line", "reparse-differs", "cut-short", "unclear-end",
    }  # fmt: skip
