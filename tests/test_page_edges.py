"""_page_edges: a block at the edge of most pages is reported; headings, mid-page repeats and
deliverables too short to judge are not."""

import random

import pytest

from pagespring._page_edges import _WINDOW, repeated_edge_blocks


def _page(n: int, *, top: str = "", bottom: str = "") -> str:
    """One html page: unique heading and paragraphs between an optional first and last block."""
    body = "".join(f"<p>Paragraph {k} of page {n}, unlike any other.</p>" for k in range(6))
    return f"<h2>Topic {n}</h2>{top}{body}{bottom}"


def _html(pages: list[str]) -> str:
    parts = [
        f"<!-- source: https://x.test/p{n} -->\n<section>\n{page}\n</section>\n"
        for n, page in enumerate(pages)
    ]
    return "<!DOCTYPE html>\n<html><body>\n" + "\n".join(parts) + "\n</body>\n</html>\n"


def _markdown(pages: list[str]) -> str:
    return "\n\n---\n\n".join(
        f"<!-- source: https://x.test/p{n}.md -->\n\n{page}" for n, page in enumerate(pages)
    )


_STAMP = '<div class="lastmod">Product 4.0.0</div>'


def test_a_block_ending_every_page_is_reported_with_its_page_count():
    doc = _html([_page(n, bottom=_STAMP) for n in range(10)])

    assert repeated_edge_blocks(doc, kind="html") == [("Product 4.0.0", 10, 10)]


def test_a_block_opening_every_page_is_reported():
    doc = _html([_page(n, top="<nav><p>Home / Manual</p></nav>") for n in range(10)])

    assert repeated_edge_blocks(doc, kind="html") == [("Home / Manual", 10, 10)]


def test_the_third_block_from_either_edge_is_still_an_edge():
    pages = []
    for n in range(10):
        lead = f"<p>Lead {n}.</p><p>Second lead {n}.</p><p>Home / Manual</p>"
        tail = f"<p>Product 4.0.0</p><p>Closing {n}.</p><p>Last words {n}.</p>"
        pages.append(_page(n, top=lead, bottom=tail))

    assert repeated_edge_blocks(_html(pages), kind="html") == [
        ("Home / Manual", 10, 10),
        ("Product 4.0.0", 10, 10),
    ]


@pytest.mark.parametrize(("carrying", "want"), [(7, []), (8, [("Product 4.0.0", 8, 10)])])
def test_a_block_is_reported_from_four_pages_in_five(carrying, want):
    doc = _html([_page(n, bottom=_STAMP if n < carrying else "") for n in range(10)])

    assert repeated_edge_blocks(doc, kind="html") == want


@pytest.mark.parametrize(("pages", "want"), [(7, []), (8, [("Product 4.0.0", 8, 8)])])
def test_a_deliverable_under_eight_pages_is_not_judged(pages, want):
    doc = _html([_page(n, bottom=_STAMP) for n in range(pages)])

    assert repeated_edge_blocks(doc, kind="html") == want


def test_a_heading_every_page_shares_is_not_reported():
    doc = _html(
        [f"<h2>Overview</h2>{_page(n)}<h3>See also</h3>" for n in range(10)],
    )

    assert repeated_edge_blocks(doc, kind="html") == []


def test_a_block_repeated_mid_page_is_not_reported():
    pages = []
    for n in range(10):
        before = "".join(f"<p>Opening paragraph {k} of page {n}.</p>" for k in range(3))
        after = "".join(f"<p>Closing paragraph {k} of page {n}.</p>" for k in range(3))
        pages.append(f"{before}<p>Go to the Settings app.</p>{after}")

    assert repeated_edge_blocks(_html(pages), kind="html") == []


def test_a_block_at_both_edges_of_a_page_counts_that_page_once():
    banner = "<p>Product 4.0.0</p>"
    doc = _html([_page(n, top=banner, bottom=banner) for n in range(10)])

    assert repeated_edge_blocks(doc, kind="html") == [("Product 4.0.0", 10, 10)]


def test_blocks_are_compared_by_their_text_whatever_the_markup():
    stamps = [
        '<div class="lastmod">Product 4.0.0</div>',
        "<p>\n  Product   <b>4.0.0</b>\n</p>",
    ]
    doc = _html([_page(n, bottom=stamps[n % 2]) for n in range(10)])

    assert repeated_edge_blocks(doc, kind="html") == [("Product 4.0.0", 10, 10)]


def test_several_blocks_come_most_frequent_first():
    pages = [
        _page(n, top="<p>Table of Contents</p>" if n < 8 else "", bottom=_STAMP) for n in range(10)
    ]

    assert repeated_edge_blocks(_html(pages), kind="html") == [
        ("Product 4.0.0", 10, 10),
        ("Table of Contents", 8, 10),
    ]


@pytest.mark.parametrize(
    ("block", "reported"),
    [("Top", False), ("Home", True), ("x" * 200, True), ("x" * 201, False)],
    ids=["three-chars", "four-chars", "200-chars", "201-chars"],
)
def test_a_block_of_four_to_two_hundred_characters_is_judged(block, reported):
    doc = _html([_page(n, bottom=f"<p>{block}</p>") for n in range(10)])

    assert repeated_edge_blocks(doc, kind="html") == ([(block, 10, 10)] if reported else [])


def test_a_long_page_is_still_read_at_both_edges():
    def filler(n: int) -> str:
        return "".join(f"<p>Sentence {k} of long page {n}.</p>" for k in range(400))

    doc = _html([f"<p>Home / Manual</p>{filler(n)}{_STAMP}" for n in range(8)])

    assert repeated_edge_blocks(doc, kind="html") == [
        ("Home / Manual", 8, 8),
        ("Product 4.0.0", 8, 8),
    ]


def test_markdown_pages_are_judged_by_their_lines():
    pages = [
        f"# Same title\n\nFirst line of page {n}.\n\nSecond line of page {n}.\n\n"
        f"Third line of page {n}.\n\nFourth line of page {n}.\n\nWas this page helpful?\n"
        for n in range(10)
    ]

    assert repeated_edge_blocks(_markdown(pages), kind="markdown") == [
        ("Was this page helpful?", 10, 10)
    ]


def test_a_deliverable_without_page_markers_is_not_judged():
    sections = "".join(
        f'<section data-slug="t{n}">{_page(n, bottom=_STAMP)}</section>' for n in range(10)
    )

    assert repeated_edge_blocks(f"<html><body>{sections}</body></html>", kind="html") == []


def test_a_fenced_example_ending_every_markdown_page_is_not_chrome():
    pages = [
        f"# T{n}\n\nBody {n} one.\n\nBody {n} two.\n\n```bash\npip install p{n}\n```\n"
        for n in range(10)
    ]

    assert repeated_edge_blocks(_markdown(pages), kind="markdown") == []


def test_a_script_block_ending_every_markdown_page_is_not_chrome():
    pages = [
        f"# T{n}\n\nBody {n} one.\n\nBody {n} two.\n\n<script>\nmakeQR();\n</script>\n"
        for n in range(10)
    ]

    assert repeated_edge_blocks(_markdown(pages), kind="markdown") == []


@pytest.mark.parametrize(
    "code",
    [
        "<pre>pip install pkg</pre>",
        "<pre><code>pip install pkg</code></pre>",
        "<p><code>pip install pkg</code></p>",
        "<script>makeQR();</script>",
        "<style>p { width: 100%; }</style>",
    ],
    ids=["pre", "pre-code", "inline-code", "script", "style"],
)
def test_code_every_html_page_ends_with_is_not_chrome(code):
    doc = _html([_page(n, bottom=code) for n in range(10)])

    assert repeated_edge_blocks(doc, kind="html") == []


def test_a_source_marker_inside_a_line_opens_no_page():
    """Split there, 10 pages would read as 11, and a block on 8 of them would fall under 80%."""
    pages = [_page(n, bottom=_STAMP if n < 8 else "") for n in range(10)]
    pages[9] += "<p>See <!-- source: https://x.test/quoted --> for the format.</p>"

    assert repeated_edge_blocks(_html(pages), kind="html") == [("Product 4.0.0", 8, 10)]


def _md_doc(pages: list[str], mdx: frozenset[int] = frozenset()) -> str:
    return "\n\n---\n\n".join(
        f"<!-- source: https://x.test/p{n}.{'mdx' if n in mdx else 'md'} -->\n\n{page}"
        for n, page in enumerate(pages)
    )


def _md_page(n: int, tail: str = "", stamp: bool = True) -> str:
    return f"# T{n}\n\nLine one of page {n}.\n\nLine two of page {n}.\n{'\nProduct 4.0.0\n' if stamp else ''}{tail}"


def test_a_fence_left_open_on_one_page_hides_no_other_page():
    pages = [_md_page(n) for n in range(12)]
    pages[2] = _md_page(2, stamp=False) + "\n````bash\nexample\n```\n\nProduct 4.0.0\n"

    assert repeated_edge_blocks(_md_doc(pages), kind="markdown") == [("Product 4.0.0", 11, 12)]


def test_an_mdx_script_cut_at_a_later_sample_hides_no_other_page():
    mdx = (
        '<Head>\n  <script src="https://cdn.example.com/player.js" />\n</Head>\n\n## Install\n\n'
        'Add this:\n\n```html\n<script>\n  Player.mount("#player");\n</script>\n```\n'
    )
    pages = [_md_page(n) for n in range(12)]
    pages[2] = _md_page(2, stamp=False) + mdx + "\nProduct 4.0.0\n"

    assert repeated_edge_blocks(_md_doc(pages, frozenset({2})), kind="markdown") == [
        ("Product 4.0.0", 11, 12)
    ]


def test_a_comment_naming_code_hides_no_later_page():
    pages = [_page(n, bottom="<p>Product 4.0.0</p>") for n in range(10)]
    pages[1] = "<!-- legacy: wrap samples in <code> -->" + pages[1]
    pages[8] += "<p><code>pkg</code></p>"

    assert repeated_edge_blocks(_html(pages), kind="html") == [("Product 4.0.0", 10, 10)]


def test_markup_on_one_page_leaves_indented_code_on_the_others_out():
    pages = [
        f"# T{n}\n\nLine one of page {n}.\n\nRun p{n}:\n\n    pip install pkg\n" for n in range(10)
    ]
    pages[0] = '<p align="center"><img src="logo.png"></p>\n\n' + pages[0]

    assert repeated_edge_blocks(_md_doc(pages), kind="markdown") == []


def test_a_marker_left_mid_line_by_a_script_opens_no_page():
    """Read as a page, it would make 11 of a 10-page deliverable, and the stamp would fall under 80%."""
    pages = [_page(n, bottom=_STAMP if n < 8 else "") for n in range(10)]
    pages[9] += "\n<script>x</script><!-- source: https://x.test/quoted --><p>Tail words.</p>"

    assert repeated_edge_blocks(_html(pages), kind="html") == [("Product 4.0.0", 8, 10)]


def test_a_script_holding_a_comment_opener_is_not_chrome():
    tail = '<script>var a = "<!--";</script><script>\nmakeQR();\n</script>'
    doc = _html([_page(n, bottom=tail) for n in range(10)])

    assert repeated_edge_blocks(doc, kind="html") == []


_MD_TAILS = [
    "",
    "\n```bash\npip install pkg\n```\n",
    "\n````bash\npip install pkg\n```\n",
    "\n<script>\nmakeQR();\n</script>\n",
    "\n<style>\np { width: 100%; }\n</style>\n",
    "\nRun it:\n\n    pip install pkg\n",
]
_HTML_TAILS = [
    "",
    "<pre>pip install pkg</pre>",
    "<pre><code>pip install pkg</code></pre>",
    "<p><code>pip install pkg</code></p>",
    "<script>makeQR();</script>",
    '<script>var a = "<!--";</script>',
    "<style>p { width: 100%; }</style>",
    "<!-- note: wrap samples in <code> -->",
]


def test_a_stamp_is_reported_by_the_share_of_pages_carrying_it_whatever_code_ends_them():
    """Truth from construction: the stamp's page count. Code at a page's end, closed or not, must
    not reach past its own page."""
    rng = random.Random(7)
    for _ in range(600):
        kind = rng.choice(["markdown", "html"])
        n_pages = rng.randint(8, 14)
        carrying = rng.randint(0, n_pages)
        stamped = set(rng.sample(range(n_pages), carrying))
        markup_page = rng.randrange(n_pages)  # at most one page turns indented-code reading off
        if kind == "markdown":
            pages = []
            for n in range(n_pages):
                lead = '<p align="center"><img src="logo.png"></p>\n\n' if n == markup_page else ""
                pages.append(lead + _md_page(n, rng.choice(_MD_TAILS), stamp=n in stamped))
            doc = _md_doc(pages)
        else:
            doc = _html(
                [
                    _page(n, bottom=(_STAMP if n in stamped else "") + rng.choice(_HTML_TAILS))
                    for n in range(n_pages)
                ]
            )
        want = "Product 4.0.0"
        expected = [(want, carrying, n_pages)] if carrying * 100 >= 80 * n_pages else []
        assert repeated_edge_blocks(doc, kind=kind) == expected, (kind, doc)


@pytest.mark.parametrize(
    ("kind", "doc"),
    [
        ("html", _html([_page(n, bottom="<script><p>Product 4.0.0</p>") for n in range(10)])),
        (
            "markdown",
            _md_doc(
                [_md_page(n, "\n<pre>\nProduct 4.0.0\n</pre>\n", stamp=False) for n in range(10)]
            ),
        ),
        (
            "markdown",
            "\n\n---\n\n".join(
                f"<!-- source: docs/p{n}.rst -->\n\n"
                + _md_page(n, "\n<script>\nProduct 4.0.0\n</script>\n", stamp=False)
                for n in range(10)
            ),
        ),
    ],
    ids=["element-left-unclosed", "html-pre-in-markdown", "script-on-an-rst-page"],
)
def test_code_the_reading_does_not_recognize_is_read_as_blocks(kind, doc):
    """Code the reading does not take for code is read as blocks."""
    assert ("Product 4.0.0", 10, 10) in repeated_edge_blocks(doc, kind=kind)


def _long(n: int, k: int) -> str:
    return "<p>" + f"Paragraph {k} of page {n}, a long one. " * 8 + "</p>"


def test_a_short_block_among_long_paragraphs_counts_as_an_edge():
    pages = [
        "".join(_long(n, k) for k in range(4))
        + "<p>Note</p>"
        + "".join(_long(n, k) for k in range(4, 8))
        for n in range(10)
    ]

    assert ("Note", 10, 10) in repeated_edge_blocks(_html(pages), kind="html")


def test_a_short_block_behind_a_long_run_of_markup_is_missed():
    lead = f"<svg>{'<g/>' * 1500}</svg><p>Home / Manual</p>"
    pages = [lead + "".join(_long(n, k) for k in range(40)) + _STAMP for n in range(10)]

    hits = [block for block, _, _ in repeated_edge_blocks(_html(pages), kind="html")]
    assert "Product 4.0.0" in hits
    assert "Home / Manual" not in hits


def test_a_short_block_behind_markup_the_window_cuts_is_read_in_part():
    """Somewhere across the block, the window's edge cuts it and its first part reads as a block."""
    whole, parts = "Home / Manual of things", set()
    for k in range((_WINDOW - 240) // 4, (_WINDOW + 40) // 4):
        lead = f"<svg>{'<g/>' * k}</svg><p>{whole}</p>"
        pages = [lead + "".join(_long(n, j) for j in range(30)) for n in range(10)]
        for block, _, _ in repeated_edge_blocks(_html(pages), kind="html"):
            if block != whole and whole.startswith(block):
                parts.add(block)
    assert parts


def test_a_stamp_on_a_hash_line_is_left_out():
    pages = [f"# T{n}\n\nOne {n}.\n\nTwo {n}.\n\n#v4.0.0 release build\n" for n in range(10)]

    assert repeated_edge_blocks(_markdown(pages), kind="markdown") == []


def test_iframe_text_is_left_out_in_html_and_read_in_markdown():
    tail = "<iframe>Ad slot text</iframe>"
    html_doc = _html([_page(n, bottom=tail) for n in range(10)])
    md_doc = _markdown([f"# T{n}\n\nOne {n}.\n\nTwo {n}.\n\n{tail}\n" for n in range(10)])

    assert repeated_edge_blocks(html_doc, kind="html") == []
    assert ("Ad slot text", 10, 10) in repeated_edge_blocks(md_doc, kind="markdown")


def test_a_markdown_heading_that_is_not_a_hash_line_is_a_block():
    pages = [
        f"Overview\n========\n\nOne {n}.\n\nTwo {n}.\n\nThree {n}.\n\nFour {n}.\n"
        for n in range(10)
    ]

    hits = repeated_edge_blocks(_markdown(pages), kind="markdown")
    assert ("Overview", 10, 10) in hits
    assert ("========", 10, 10) in hits


def test_an_html_heading_in_markdown_is_a_block_and_an_indented_hash_line_is_not():
    html_heading = [f"# T{n}\n\nOne {n}.\n\nTwo {n}.\n\n<h2>See also</h2>\n" for n in range(10)]
    indented_hash = [
        f"# T{n}\n\nOne {n}.\n\nTwo {n}.\n\n  #v4.0.0 release build\n" for n in range(10)
    ]

    assert ("See also", 10, 10) in repeated_edge_blocks(_markdown(html_heading), kind="markdown")
    assert repeated_edge_blocks(_markdown(indented_hash), kind="markdown") == []


def test_a_short_block_further_in_than_the_limit_is_not_seen():
    def pages(after: int) -> list[str]:
        return [
            "".join(_long(n, k) for k in range(16))
            + "<p>Home / Manual</p>"
            + "".join(_long(n, k) for k in range(16, 16 + after))
            for n in range(10)
        ]

    assert ("Home / Manual", 10, 10) in repeated_edge_blocks(_html(pages(4)), kind="html")
    assert repeated_edge_blocks(_html(pages(24)), kind="html") == []


def test_a_heading_left_unclosed_can_hide_a_stamp():
    def pages(close: str) -> list[str]:
        return [
            f"<h2>Topic {n}{close}<p>Body {n} one.</p><p>Body {n} two.</p>"
            f"<p>Product 4.0.0</p><h3>See also</h3>"
            for n in range(10)
        ]

    assert ("Product 4.0.0", 10, 10) in repeated_edge_blocks(_html(pages("</h2>")), kind="html")
    assert repeated_edge_blocks(_html(pages("")), kind="html") == []


def _cut(text: str, start: int, end: int) -> bool:
    """Whether the long-page limit falls inside text[start:end]; the limit is measured on the
    reading, so this holds only for pages with no code, scripts, styles or iframes, as here."""
    if len(text) <= 2 * _WINDOW:
        return False
    return any(start < edge < end for edge in (_WINDOW, len(text) - _WINDOW))


def _paged(kind: str, pad: int, post: int, after: int, heading: str) -> str:
    """Ten pages: a ``pad``-character filler, the heading, a ``post``-character filler, then
    ``after`` long paragraphs."""
    if kind == "html":
        bodies = [
            f"<p>{'w' * pad}</p>{heading}<p>{'v' * post}</p>"
            + "".join(_long(n, k) for k in range(after))
            for n in range(10)
        ]
        return _html(bodies)
    line = "Line {k} of page {n}, long enough to be a paragraph and not a short block. " * 3
    bodies = [
        f"{'w' * pad}\n\n{heading}\n\n{'v' * post}\n\n"
        + "\n\n".join(line.format(k=k, n=n) for k in range(after))
        for n in range(10)
    ]
    return _markdown(bodies)


def _first_page(doc: str) -> str:
    start = doc.index("<!-- source: ")
    return doc[start : doc.index("<!-- source: ", start + 1)]


def test_a_heading_is_left_out_unless_the_long_page_limit_cuts_through_it():
    """Truth from construction: where the heading sits against each page's read limits."""
    rng = random.Random(11)
    title, cuts = "Release notes 4.0", 0
    read_in_part = {"html": 0, "markdown": 0}
    for _ in range(400):
        kind = rng.choice(["html", "markdown"])
        heading = f"<h3>{title}</h3>" if kind == "html" else f"#{title}"
        aim, inside = rng.choice(["head", "tail", "none"]), rng.randint(1, len(heading) - 1)
        if aim == "head":  # the head limit falls inside the heading
            page = _first_page(_paged(kind, 0, 0, rng.randint(0, 40), heading))
            pad, post, after = _WINDOW - page.index(heading) - inside, 0, rng.randint(0, 40)
        elif aim == "tail":  # the tail limit falls inside it
            page = _first_page(_paged(kind, 5000, 0, 0, heading))
            trailing = len(page) - page.index(heading) - len(heading)
            pad, post, after = 5000, _WINDOW - inside - trailing, 0
        else:
            pad, post, after = rng.randint(201, 6000), rng.randint(201, 3000), rng.randint(0, 40)
        doc = _paged(kind, pad, post, after, heading)
        starts = [i for i in range(len(doc)) if doc.startswith("<!-- source: ", i)]
        pages = [doc[a:b] for a, b in zip(starts, [*starts[1:], len(doc)], strict=True)]
        cut = any(
            _cut(page, page.index(heading), page.index(heading) + len(heading)) for page in pages
        )
        cuts += cut
        leaked = [
            block
            for block, _, _ in repeated_edge_blocks(doc, kind=kind)
            if "Release" in block or "notes 4" in block or (len(block) >= 4 and block in title)
        ]
        if not cut:
            assert leaked == [], (kind, pad, post, after)
        read_in_part[kind] += bool(leaked)
    assert cuts > 50
    assert all(read_in_part.values()), read_in_part


def test_the_limit_counts_what_is_left_once_code_is_taken_out():
    """Long in the file but short once its code is out, the page is read whole."""
    html_pages = [
        f"<pre>{'x' * 10000}</pre><p>Home / Manual</p>" + "".join(_long(n, k) for k in range(16))
        for n in range(10)
    ]
    line = "Line {k} of page {n}, long enough to be a paragraph and not a short block. " * 3
    md_pages = [
        f"```\n{'x' * 10100}\n```\n\nHome / Manual\n\n"
        + "\n\n".join(line.format(k=k, n=n) for k in range(24))
        for n in range(10)
    ]

    assert ("Home / Manual", 10, 10) in repeated_edge_blocks(_html(html_pages), kind="html")
    assert ("Home / Manual", 10, 10) in repeated_edge_blocks(_markdown(md_pages), kind="markdown")


def test_a_heading_closed_in_a_form_it_does_not_recognize_is_a_block():
    pages = [
        f"<h2>Topic {n}</h2><p>Body {n} one.</p><p>Body {n} two.</p><h2>See also</h2 >"
        for n in range(10)
    ]

    assert ("See also", 10, 10) in repeated_edge_blocks(_html(pages), kind="html")


def test_an_attribute_holding_a_tag_can_report_a_heading_in_part():
    pages = [_page(n, bottom='<h3 title="a</h3>">See also here</h3>') for n in range(10)]

    assert ('">See also here', 10, 10) in repeated_edge_blocks(_html(pages), kind="html")


def _md_pages_ending(line: str) -> str:
    return _markdown([f"# T{n}\n\nOne {n}.\n\nTwo {n}.\n\n{line}\n" for n in range(10)])


def test_markdown_lines_are_judged_once_their_code_is_taken_out():
    """A code span first on the line is taken out, leaving `#` first."""
    doc = _md_pages_ending("`v4` #Product 4.0.0 release")

    assert repeated_edge_blocks(doc, kind="markdown") == []


@pytest.mark.parametrize("line", ["- # Release notes 4.0", "> # Release notes 4.0"])
def test_a_hash_heading_in_a_list_item_or_quote_is_a_block(line):
    assert (line, 10, 10) in repeated_edge_blocks(_md_pages_ending(line), kind="markdown")


def test_a_tag_named_like_a_heading_can_hide_a_stamp():
    def doc(tag: str) -> str:
        return _html(
            [
                _page(n, bottom=f"<{tag}>Brand</{tag}><p>Product 4.0.0</p><h3>See</h3>")
                for n in range(10)
            ]
        )

    assert ("Product 4.0.0", 10, 10) in repeated_edge_blocks(doc("h2"), kind="html")
    assert repeated_edge_blocks(doc("h1-x"), kind="html") == []


def test_a_table_ending_every_page_trips_it_by_cells_in_html_and_rows_in_markdown():
    cells = "<table><tr><th>Version</th></tr><tr><td>Build r{n}</td></tr></table>"
    html_doc = _html([_page(n, bottom=cells.format(n=n)) for n in range(10)])
    md_doc = _md_pages_ending("| Version | Build |\n|---|---|")

    assert ("Version", 10, 10) in repeated_edge_blocks(html_doc, kind="html")
    assert ("| Version | Build |", 10, 10) in repeated_edge_blocks(md_doc, kind="markdown")


@pytest.mark.parametrize("separator", ["\x0c", "\u2028"])
def test_a_line_separator_ends_a_hash_line_so_what_follows_is_read(separator):
    doc = _md_pages_ending(f"#v4 heading{separator}Product 4.0.0")

    assert ("Product 4.0.0", 10, 10) in repeated_edge_blocks(doc, kind="markdown")


@pytest.mark.parametrize("end", ["\t", "\n", "\f", "\r", " ", "/", ">"])
def test_code_hides_a_stamp_when_its_name_ends_where_a_parser_ends_it(end):
    tag = "<pre>" if end == ">" else f"<pre{end}>"
    doc = _html([_page(n, bottom=f"{tag}Product 4.0.0</pre>") for n in range(10)])

    assert repeated_edge_blocks(doc, kind="html") == []


@pytest.mark.parametrize("end", ["\xa0", "\x0b", "\u2003"])
def test_a_name_ending_in_other_whitespace_is_no_code_element(end):
    doc = _html([_page(n, bottom=f"<pre{end}>Product 4.0.0</pre>") for n in range(10)])

    assert ("Product 4.0.0", 10, 10) in repeated_edge_blocks(doc, kind="html")


@pytest.mark.parametrize("tag", ["pre", "code"])
def test_a_name_one_letter_longer_is_no_code_element(tag):
    doc = _html([_page(n, bottom=f"<{tag}s>Product 4.0.0</{tag}>") for n in range(10)])

    assert ("Product 4.0.0", 10, 10) in repeated_edge_blocks(doc, kind="html")
