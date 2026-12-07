"""_unrendered: the script, style and iframe text a reader rarely sees, counted for ``audit``;
no step after normalize removes it."""

import random
import time

import pytest

from pagespring import _unrendered

# A page of a markdown deliverable that is a markdown file, as its source marker names it.
_MD_PAGE = "<!-- source: https://x.test/docs/page.md -->\n\n"

# Each markdown block, with the elements the matcher counts and the characters inside them.
_MD_COUNTED = [
    ("a\n\n<script>\nvar x = 1;\n</script>\n\nb\n", (1, 12)),
    ('a\n<script src="x.js"></script>\nb\n', (1, 0)),
    ("<style>\np { color: red; }\n</style>\n# T\n", (1, 19)),
    ("<SCRIPT>\nx\n</SCRIPT>\nb\n", (1, 3)),
    ("   <script>x</script>\nb\n", (1, 1)),
    ("<script>x</script >\nb\n", (1, 1)),
    ('<script\n  src="x.js">\n</script>\nb\n', (1, 1)),
    ("a\n<script>x</script>", (1, 1)),
    ("<script>x</script> tail\nb\n", (1, 1)),
    ("<script>a</script><style>b</style>\nz\n", (2, 2)),
    ("<script>a</script> <script>bb</script>\nz\n", (2, 3)),
    ("<script>a</script>    <script>b</script>\nz\n", (1, 1)),
    ("a\r\n<script>\r\nx\r\n</script>\r\nb\r\n", (1, 5)),
    ("<script>\nx\n\n<style>\na{}\n</style>\nz\n", (1, 5)),
    ("<script>\nconst s = 1;\n```\n</script>\n\n```\n<script>keep</script>\n```\n", (1, 18)),
    ("```\ncode\n```\n<script>x</script>\nb\n", (1, 1)),
    ("<scripted>\nkeep\n</scripted>\n<script>x</script>\nb\n", (1, 1)),
    ('<script\tsrc="x.js">x</script>\nb\n', (1, 1)),
    ('<style media="print">\na{}\n</style>\nb\n', (1, 5)),
]
_MD_IDS = [
    "body",
    "external",
    "style",
    "upper-case",
    "three-spaces",
    "spaced-closer",
    "tag-over-two-lines",
    "at-the-end",
    "text-after-the-closer",
    "two-on-a-line",
    "after-a-closing-tag-and-a-space",
    "after-a-closing-tag-four-spaces-in",
    "crlf",
    "after-an-unclosed-one",
    "fence-line-in-the-body",
    "after-a-closed-fence",
    "after-a-longer-name",
    "tab-after-the-name",
    "space-after-the-name",
]


@pytest.mark.parametrize(("md", "counted"), _MD_COUNTED, ids=_MD_IDS)
def test_a_markdown_script_or_style_block_is_counted(md, counted):
    assert _unrendered.found(_MD_PAGE + md, kind="markdown") == counted


@pytest.mark.parametrize(
    "md",
    [
        "    <script>x</script>\nb\n",
        "```html\n<script>\nx\n</script>\n```\nb\n",
        "~~~\n<style>a{}</style>\n~~~\n",
        "Use <script> var a; </script> here.\n",
        "<script>\nx\n\nb\n",
        "<scripted>\nx\n</scripted>\n",
        "<scripts>\nx\n</script>\n",
        "<styles>\nx\n</style>\n",
        "<script-x>\ny\n</script-x>\n",
        "<script <b>x</b></script>\n",
        'a\n<iframe src="u">x</iframe>\n',
        "<script\x0b>\nx\n</script>\n",
        "<style\f>\nx\n</style>\n",
    ],
    ids=[
        "four-spaces",
        "backtick-fence",
        "tilde-fence",
        "mid-line",
        "unclosed",
        "longer-name",
        "script-one-letter-longer",
        "style-one-letter-longer",
        "hyphenated-name",
        "tag-never-ends",
        "iframe",
        "vertical-tab-after-the-name",
        "form-feed-after-the-name",
    ],
)
def test_markdown_that_is_not_a_script_or_style_block_is_not_counted(md):
    assert _unrendered.found(_MD_PAGE + md, kind="markdown") == (0, 0)


_RST_SAMPLE = "Put it in the page::\n\n   <script>\n   init();\n   </script>\n\nThen reload.\n"


@pytest.mark.parametrize(
    ("source", "read"),
    [
        ("https://x.test/docs/page.md", True),
        ("https://raw.example/README.MD", True),
        ("https://x.test/guide.mdx", True),
        ("https://x.test/page.md?plain=1#top", True),
        ("docs/my notes.md", True),
        ("docs/templates.rst", False),
        ("docs/notes.txt", False),
        ("https://docs.x.test/user-guide/", False),
        ("https://x.test/llms-full.txt", False),
    ],
)
def test_a_page_is_read_only_when_its_source_is_a_markdown_file(source, read):
    """An rST or text file, or text a search index held, reads a line-start <script> as a sample."""
    page = f"<!-- source: {source} -->\n\n{_RST_SAMPLE}"

    assert _unrendered.found(page, kind="markdown") == ((1, 15) if read else (0, 0))


def test_a_markdown_deliverable_without_page_markers_is_not_read():
    doc = "# T\n\n<script>\nx\n</script>\n"

    assert _unrendered.found(doc, kind="markdown") == (0, 0)


def test_text_before_the_first_page_marker_belongs_to_no_page():
    before = "<script>\nx\n</script>\n"
    doc = f"{before}{_MD_PAGE}<script>\ny\n</script>\nz\n"

    assert _unrendered.found(doc, kind="markdown") == (1, 3)


def test_pages_are_read_each_by_its_own_source():
    rst = "<!-- source: docs/a.rst -->\n\n<script>\nkept\n</script>\n"
    md = "<!-- source: docs/b.md -->\n\n<script>\nread\n</script>\ntext\n"
    doc = "\n---\n\n".join([rst, md, rst])

    assert _unrendered.found(doc, kind="markdown") == (1, 6)


def test_a_block_never_closes_on_the_next_page():
    doc = f"{_MD_PAGE}<script>\nx\n\n---\n\n{_MD_PAGE}</script>\nb\n"

    assert _unrendered.found(doc, kind="markdown") == (0, 0)


def test_a_fence_left_open_on_one_page_does_not_reach_the_next():
    first = f"{_MD_PAGE}```\ncode\n\n---\n\n"
    doc = f"{first}{_MD_PAGE}<script>\nx\n</script>\nb\n"

    assert _unrendered.found(doc, kind="markdown") == (1, 3)


def test_a_page_whose_source_cannot_be_read_is_left_alone():
    doc = "<!-- source: http://[bad.md -->\n\n<script>\nx\n</script>\n"

    assert _unrendered.found(doc, kind="markdown") == (0, 0)


def test_a_source_marker_inside_a_line_opens_no_page():
    doc = "<!-- source: docs/a.rst -->\n\nSee <!-- source: b.md --> here.\n<script>\nx\n</script>\n"

    assert _unrendered.found(doc, kind="markdown") == (0, 0)


@pytest.mark.parametrize(
    ("text", "kind", "want"),
    [
        (
            _MD_PAGE + "a\n<script>\nvar x = 1;\n</script>\n<style>p{}</style>\n",
            "markdown",
            (2, 15),
        ),
        (_MD_PAGE + 'a\n<script src="x.js"></script>\n', "markdown", (1, 0)),
        (_MD_PAGE + "# T\n\ntext\n", "markdown", (0, 0)),
        (_MD_PAGE + "```\n<script>x</script>\n```\n", "markdown", (0, 0)),
        (_MD_PAGE + "Use <script> var a; </script> here.\n", "markdown", (0, 0)),
        (
            '<iframe src="u">abc</iframe><iframe src="v"></iframe><script>xy</script><style>z</style>',
            "html",
            (3, 6),
        ),
        ('<p>a</p><iframe src="u"></iframe>', "html", (0, 0)),
        (
            '<script>if (s.indexOf("<!--") === 0) skip();</script><p>V</p>'
            '<iframe src="e">&lt;p&gt;old&lt;/p&gt;</iframe><style>p{color:red}</style>'
            "<!-- source: https://x.test/p2 -->",
            "html",
            (3, 70),
        ),
        ('<iframe src="u"><p>fallback</p></iframe>', "html", (1, 15)),
        ('<p>a</p><iframe src="u">&lt;!-- no-selfclose --&gt;</iframe><p>b</p>', "html", (1, 27)),
        ('<IFRAME SRC="u">x</IFRAME>', "html", (1, 1)),
        ('<iframe src="a">x</iframe><p>t</p><iframe src="b">y</iframe>', "html", (2, 2)),
        ('<iframe title="a &gt; b" src="u">x</iframe>', "html", (1, 1)),
        ('<iframe src="u">\nx\n</iframe >', "html", (1, 3)),
        (
            '<style>/* <!-- legacy */ p{}</style><iframe src="u">x</iframe><!-- c -->',
            "html",
            (2, 22),
        ),
        ('<!-- a --!><iframe src="u">x</iframe><p>b</p><!-- c -->', "html", (1, 1)),
        ('<!-- <iframe src="a">x</iframe> -->', "html", (1, 1)),
        ('<iframe src="u"> \n </iframe>', "html", (0, 0)),
        ('<iframe src="u">x<p>b</p>', "html", (0, 0)),
        ('<iframe-box>z</iframe-box><iframe src="u"></iframe>', "html", (0, 0)),
        ('<script>var s = "<iframe>x</iframe>";</script>', "html", (1, 29)),
        ('<iframe src="u">a > b</iframe>', "html", (1, 5)),
        ('<iframe src="u">old <!-- fallback</iframe><script>track();</script>', "html", (2, 25)),
        ("<script>1</script><p>x</p><iframe<!-- -->>visible words</iframe>", "html", (1, 1)),
        ('<iframe src="u">x<p>b</p><script>y</script>', "html", (1, 1)),
        ('<script>var s = "<script>";</script>', "html", (1, 19)),
        (
            '<!-- old: <iframe src="a"> -->\n<p>Visible paragraph.</p>\n'
            '<iframe src="b"></iframe>\n<p>After.</p>',
            "html",
            (1, 47),
        ),
    ],
    ids=[
        "md-two-blocks",
        "md-external",
        "md-clean",
        "md-fenced",
        "md-mid-line",
        "html-mixed",
        "html-empty-iframe",
        "html-after-a-comment-opener-in-a-script",
        "html-iframe-holding-markup",
        "html-escaped-comment",
        "html-upper-case",
        "html-two-iframes",
        "html-escaped-bracket-in-a-title",
        "html-iframe-over-lines",
        "html-after-a-style-holding-a-comment-opener",
        "html-after-a-comment-ending-bang",
        "html-inside-a-comment",
        "html-blank-iframe",
        "html-unclosed-iframe",
        "html-another-element",
        "html-iframe-inside-a-script",
        "html-angle-bracket-inside",
        "html-comment-opener-inside",
        "html-malformed-opener",
        "html-unclosed-opener-then-a-script",
        "html-script-naming-its-own-tag",
        "html-opener-in-a-comment-pairs-with-a-later-closer",
    ],
)
def test_found_counts_the_elements_and_the_characters_inside_them(text, kind, want):
    assert _unrendered.found(text, kind=kind) == want


def test_a_run_of_unclosed_openers_is_read_in_linear_time():
    """A closing-tag search from each opener is quadratic; at this size it would run for minutes."""
    cases = [
        (_MD_PAGE + "<script>\n" * 200_000, "markdown"),
        (_MD_PAGE + "<style\n" * 200_000, "markdown"),
        ("<!-- source: a.md -->\n<script>\n" * 100_000, "markdown"),
        ("<iframe src=u>" * 200_000, "html"),
        ("<iframe " * 200_000, "html"),
    ]
    for text, kind in cases:
        start = time.perf_counter()
        assert _unrendered.found(text, kind=kind) == (0, 0)
        assert time.perf_counter() - start < 2


@pytest.mark.parametrize(
    ("text", "kind", "want"),
    [
        (_MD_PAGE + "a\n<script>\nx\n</script>\nb\n", "markdown", _MD_PAGE + "a\nb\n"),
        (
            "<!-- source: docs/a.rst -->\n\n<script>\nx\n</script>\n",
            "markdown",
            "<!-- source: docs/a.rst -->\n\n<script>\nx\n</script>\n",
        ),
        (
            '<p>a</p><script>x</script><iframe src="u"><p>t</p></iframe><iframe src="v"></iframe>'
            "<style>c</style><p>b</p>",
            "html",
            '<p>a</p><iframe src="v"></iframe><p>b</p>',
        ),
    ],
    ids=["markdown-page", "rst-page", "html"],
)
def test_without_found_removes_every_element_found_counts_whole(text, kind, want):
    assert _unrendered.without_found(text, kind=kind) == want


_WORDS = ["alpha", "beta", "gamma", "delta", "x = 1;", "a < b", "end."]
_BODY_LINES = [
    "var x = 1;",
    "",
    "```",
    "~~~",
    "  indented",
    "`tick",
    "<b>bold</b>",
    "# not a heading",
]


def _md_block(rng: random.Random) -> tuple[str, int]:
    """A script or style block, and the characters inside it."""
    name, other = rng.choice([("script", "style"), ("style", "script")])
    tag = rng.choice([name, name.upper(), name.capitalize()])
    indent = " " * rng.randint(0, 3)
    close = f"</{rng.choice([name, name.upper()])}{rng.choice(['', ' '])}>"
    tail = rng.choice(["", "", "  ", " trailing words"])
    if rng.random() < 0.3:
        attrs = rng.choice([' src="a.js"', "", ' type="text/x"\n   defer'])
        inner = ""
    else:
        attrs = rng.choice(["", ' id="s"'])
        lines = rng.choices([*_BODY_LINES, f"<{other}>", f"</{other}>"], k=rng.randint(0, 5))
        inner = "\n" + "".join(f"{line}\n" for line in lines)
    return f"{indent}<{tag}{attrs}>{inner}{close}{tail}\n", len(inner)


def _md_kept(rng: random.Random) -> str:
    """Something a script-looking line sits in without being a block as the reading counts one."""
    word, sample = rng.choice(_WORDS), rng.choice(["<script>s()</script>", "<style>p{}</style>"])
    fence = rng.choice(["```", "~~~", "````"])
    return rng.choice(
        [
            f"{word} {rng.choice(_WORDS)}\n",
            "\n",
            f"Use {sample} here.\n",
            f"    {sample}\n",
            f"{fence}html\n{sample}\n<script>\n{word}\n</script>\n{fence}\n",
            f"- {fence}\n  {sample}\n  {fence}\n",
            f"> {sample}\n",
            f"<scripted>{word}</scripted>\n",
            f"<p>{word}</p>\n",
            f"<scrıpt>\n{word}\n</scrıpt>\n",
            f"<ſtyle>\n{word}\n</ſtyle>\n",
            f"<script\xa0>\n{word}\n</script>\n",
            f"    {fence}\n\n<script>\n{word}\n</script>\n{fence}\n",
            f"- {fence}\n  {sample}\n\n<script>\n{word}\n</script>\n{fence}\n",
        ]
    )


_MD_SOURCES = [
    "https://x.test/docs/a.md",
    "https://raw.example/README.MD",
    "https://x.test/b.mdx",
    "docs/my notes.md",
    "https://x.test/c.md?plain=1",
]
_OTHER_SOURCES = [
    "docs/a.rst",
    "docs/notes.txt",
    "https://docs.x.test/user-guide/",
    "https://x.test/llms-full.txt",
]


def _labelled_page(rng: random.Random, *, read: bool) -> tuple[str, int, int]:
    """One page's text, and the blocks and characters ``found`` counts on it."""
    doc, count, chars = [], 0, 0
    for _ in range(rng.randint(1, 8)):
        if rng.random() < 0.35:
            block, inside = _md_block(rng)
            doc.append(block)
            count, chars = count + read, chars + (inside if read else 0)
        else:
            doc.append(_md_kept(rng))
    if rng.random() < 0.15:  # nothing after it on its page closes it, and pages close their own
        doc.append(f"<{rng.choice(['script', 'style'])}>\nnever closed\n")
    return "".join(doc), count, chars


def _labelled_markdown(rng: random.Random) -> tuple[str, tuple[int, int]]:
    """A markdown deliverable and what ``found`` counts."""
    doc, count, chars = [], 0, 0
    if rng.random() < 0.2:  # text before the first marker belongs to no page
        doc.append(_labelled_page(rng, read=False)[0])
    for n in range(rng.randint(1, 4)):
        read = rng.random() < 0.7
        source = rng.choice(_MD_SOURCES if read else _OTHER_SOURCES)
        marker = f"{chr(10) + '---' + chr(10) * 2 if n else ''}<!-- source: {source} -->\n\n"
        page, page_count, page_chars = _labelled_page(rng, read=read)
        doc.append(marker + page)
        count, chars = count + page_count, chars + page_chars
    return "".join(doc), (count, chars)


def _labelled_html(rng: random.Random) -> tuple[str, tuple[int, int]]:
    doc, count, chars = [], 0, 0
    for _ in range(rng.randint(1, 12)):
        word = rng.choice(_WORDS[:4])
        opener = rng.choice(
            [
                '<iframe src="u">',
                '<IFRAME SRC="u" title="a &gt; b">',
                "<iframe\n>",
                '<iframe\tsrc="u">',
                '<iframe\x0csrc="u">',
                '<iframe\rsrc="u">',
                '<iframe/src="u">',
            ]
        )
        closer = rng.choice(
            [
                "</iframe>",
                "</IFRAME>",
                "</iframe >",
                "</iframe\x0c>",
                "</iframe\t\n>",
                "</iframe\r>",
            ]
        )
        # Names a parser reads as no script, style or iframe: it reads them as ASCII.
        other = rng.choice(["iframe-box", "iframe\x0b", "iframe\xa0", "ıframe", "scrıpt", "ſtyle"])
        kind = rng.choice(
            ["text", "empty", "blank", "holds", "script", "style", "other", "comment"]
        )
        if kind == "holds":
            # An end tag a parser reads as text inside one does not close it.
            ends = ["old </ıframe> x", "old </iframe\x0b> x"]
            inner = rng.choice(
                ["&lt;!-- c --&gt;", f"<p>{word}</p>", f"\n {word} \n", "<script>", "a > b", *ends]
            )
            doc.append(f"{opener}{inner}{closer}")
            count, chars = count + 1, chars + len(inner)
            continue
        if kind == "comment":
            # Comments are not read: an element written in one counts like any other.
            doc.append(f"<!-- {opener}{word}{closer}<script>{word}</script> -->")
            count, chars = count + 2, chars + 2 * len(word)
            continue
        if kind in ("script", "style"):
            inner = rng.choice(["", word, '"<iframe>x</iframe>"', "a < b"])
            piece = f"<{kind}>{inner}</{kind}>"
            count, chars = count + 1, chars + len(inner)
        else:
            piece = {
                "text": f"<p>{word}</p>",
                "empty": f"{opener}{closer}",
                "blank": f"{opener} \n {closer}",
                "other": f"<{other}>{word}</{other}>",
            }[kind]
        doc.append(piece)
    return "".join(doc), (count, chars)


@pytest.mark.parametrize(
    ("build", "kind", "seed"),
    [(_labelled_markdown, "markdown", 21), (_labelled_html, "html", 22)],
    ids=["markdown", "html"],
)
def test_found_agrees_with_documents_built_from_labelled_parts(build, kind, seed):
    """The truth comes from how each document was put together, never from reading it back."""
    rng = random.Random(seed)
    reached = 0
    for _ in range(10_000):
        doc, counted = build(rng)
        reached += counted != (0, 0)
        assert _unrendered.found(doc, kind=kind) == counted, repr(doc)
    assert reached > 5000


@pytest.mark.parametrize(
    ("md", "counted"),
    [
        ("Example:\n\n    ```\n\n<script>\nx\n</script>\n", 0),
        ("- ```\n  code\n\nPara\n\n<script>\nx\n</script>\n", 0),
        ("<script>\na\n</script> ```\n\n<script>\nb\n</script>\n", 1),
        ("- ```\n  code\n```\n\n<script>\nx\n</script>\n", 1),
        ('<script data-x="a<b">\nx\n</script>\n', 0),
        ("<script>a</script> then <script>b</script>\nz\n", 1),
        ("<script>a</script>    <script>b</script>\nz\n", 1),
        ("<script>a</script>\t<script>b</script>\nz\n", 1),
    ],
    ids=[
        "indented-fence",
        "list-item-fence",
        "fence-after-a-closing-tag",
        "list-fence-closed-outside",
        "opening-tag-holding-a-lt",
        "second-after-text-on-a-closing-line",
        "second-four-spaces-in-on-a-closing-line",
        "second-after-a-tab-on-a-closing-line",
    ],
)
def test_a_block_read_differently_from_a_renderer_changes_the_count(md, counted):
    """A CommonMark renderer shows one script more in each case but
    list-fence-closed-outside, where its item ends the fence and it shows none."""
    assert _unrendered.found(_MD_PAGE + md, kind="markdown")[0] == counted


@pytest.mark.parametrize(
    ("md", "counted"),
    [
        ("Use <script>x</script> here.\n", (0, 0)),
        ("<script>a</script> <script>bb</script>\nz\n", (2, 3)),
        ("<script>a</script>    <script>b</script>\nz\n", (1, 1)),
        ("<script>a</script>   <script>b</script>\nz\n", (2, 2)),
        ("<script>\nx\nfoo </script><script>b</script>\nz\n", (2, 8)),
        ("<script>a</script> foo <script>b</script>\nz\n", (1, 1)),
    ],
    ids=[
        "after-prose",
        "after-a-counted-closing-tag",
        "after-one-but-indented-deeper",
        "after-one-and-three-spaces",
        "after-text-ending-in-a-counted-closing-tag",
        "after-prose-that-follows-a-closing-tag",
    ],
)
def test_an_element_after_text_on_its_line_is_counted_only_after_a_counted_closing_tag(md, counted):
    assert _unrendered.found(_MD_PAGE + md, kind="markdown") == counted


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("<p>a</p><scrıpt>x</scrıpt>", "html"),
        ('<!-- <ıframe src="old"> --><p>b</p>', "html"),
        ("<ſtyle>p{}</ſtyle>", "html"),
        ('<iframe\xa0src="u">Visible words</iframe>', "html"),
        ('<iframe\x0bsrc="u">Visible words</iframe>', "html"),
        (_MD_PAGE + "<scrıpt>\nx\n</scrıpt>\n<ſtyle>\np{}\n</ſtyle>\n", "markdown"),
    ],
    ids=["dotless-i", "commented-dotless-i", "long-s", "nbsp", "vertical-tab", "markdown"],
)
def test_a_name_that_folds_to_a_tag_name_only_outside_ascii_is_no_element(text, kind):
    """``ı`` folds to ``i`` and ``ſ`` to ``s`` under Unicode case folding; a browser ends a tag
    name at ASCII whitespace only. None of these is a script, style or iframe."""
    assert _unrendered.found(text, kind=kind) == (0, 0)
    assert _unrendered.without_found(text, kind=kind) == text
