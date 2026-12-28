"""_page_split: what opens a page, what a page is called, and the words read from its markup."""

import pytest

from pagespring._page_split import Page, read_copy


def _copy(tmp_path, text, kind="html"):
    path = tmp_path / f"m.{kind}"
    path.write_text(text, encoding="utf-8")
    return read_copy(path, kind)


def _text(raw, kind="html"):
    return Page("k", raw, kind, "").text


def test_source_lines_open_pages_and_what_comes_first_is_not_one(tmp_path):
    copy = _copy(
        tmp_path,
        "<h1>Manual</h1>\n<!-- source: https://x/a -->\n<h2>A</h2><p>one</p>\n"
        "<!-- source: https://x/b/ -->\n<p>two</p>\n<h1>Chapter</h1>\n",
    )

    assert copy.pages_by == "source"
    assert copy.lead.text == "Manual"
    assert [(p.key, p.title, p.text) for p in copy.pages] == [
        ("https://x/a", "A", "A one"),
        ("https://x/b/", "Chapter", "two Chapter"),
    ]


def test_apple_sections_are_told_apart_by_the_id_that_ends_their_slug(tmp_path):
    copy = _copy(
        tmp_path,
        '<h1>Guide</h1>\n<section data-slug="set-the-tempo-mchlgtd_bright01">\n<h2>Tempo</h2>\n'
        '</section>\n<h2>Group</h2>\n<section data-slug="no-heading-mov5ec96da08">\n<p>x</p>\n',
    )

    assert copy.pages_by == "apple-id"
    assert [(p.key, p.title, p.text) for p in copy.pages] == [
        ("mchlgtd_bright01", "Tempo", "Tempo Group"),
        ("mov5ec96da08", "no-heading-mov5ec96da08", "x"),
    ]


@pytest.mark.parametrize(
    "text",
    [
        "<h1>A</h1><p>b</p>",
        "<!-- source: https://x/a -->\n<h1>A</h1><p>b</p>",
        "<h1>A</h1><p>b</p>\n<p>see <!-- source: https://x/a --> and <!-- source: https://x/b -->",
        '<section data-slug="a-1">\n<h1>A</h1><p>b</p></section>',
    ],
    ids=["unmarked", "one-mark", "marks-in-a-line", "one-section"],
)
def test_a_manual_with_at_most_one_mark_is_one_page(tmp_path, text):
    copy = _copy(tmp_path, text)

    assert copy.pages_by == "whole"
    [page] = copy.pages
    assert page.title == "A"


@pytest.mark.parametrize(
    "raw, text",
    [
        ("<p>a</p><p>b</p>", "a b"),
        ("caf&eacute;&nbsp;&lt;b&gt; &amp;amp;", "café <b> &amp;"),
        ("a<script>var x = '<p>';</script>b<style>p{}</style>c", "a b c"),
        ("a<!-- <p>gone</p> -->b", "a b"),
        ('<img alt="x > y" src="https://x/1.png">a', "a"),
        ("<a title='it\"s > that'>a</a>", "a"),
        ('<a title="odd>a</a>', "a"),
        ('<a title = "x > y">a</a>', "a"),
        (
            '<p>a <a "="" class="x" href="https://x/1">b</a> c <a "="" href="https://x/2">d</a></p>',
            "a b c d",
        ),
        ("""<div id='class="Task' no-header"="">a</div><p title="t">b</p>""", "a b"),
        ("ﬁle　name  \n\t x", "file name x"),
        ("a < b and c > d", "a < b and c > d"),
    ],
)
def test_html_reads_as_the_words_a_reader_sees(raw, text):
    assert _text(raw) == text


def test_html_is_cut_into_blocks_where_a_block_tag_stands_and_not_an_inline_one():
    raw = '<p>a <b>b</b> <a href="x">c</a></p><UL><LI>d</LI></UL>e<h2>f</h2>g'

    assert Page("k", raw, "html", "").blocks == ["a b c", "d", "e", "f", "g"]


@pytest.mark.parametrize(
    "raw, text",
    [
        ("See [the guide](https://x/a_(b).html) now", "See the guide now"),
        ('![A knob](https://x/1.png "Knob") here', "A knob here"),
        ("[![Alt](https://x/1.png)](https://x/)", "Alt"),
        ("[a](<https://x/a b>)", "a"),
        ('text <img src="https://x/1.png" alt="a"> more', "text more"),
        ("<https://x/page> stays", "<https://x/page> stays"),
        ("if (a < b) [ok] (maybe)", "if (a < b) [ok] (maybe)"),
        ("&amp; as written", "&amp; as written"),
        ("<script>\nlet a\n</script>", "let a"),
    ],
)
def test_markdown_drops_targets_and_tags(raw, text):
    assert _text(raw, "markdown") == text


@pytest.mark.parametrize("kind", ["html", "markdown"])
def test_an_image_pass_changes_no_word(kind):
    remote = {
        "html": '<p>a <img alt="k" src="https://x/1.png"> b</p>',
        "markdown": 'a ![k](https://x/1.png) b <img src="https://x/1.png">',
    }[kind]
    local = remote.replace("https://x/1.png", "images/1.png")

    assert _text(remote, kind) == _text(local, kind)


@pytest.mark.parametrize(
    "raw, kind, title",
    [
        ("<h2><img src='x'></h2><h3>Real <b>one</b></h3>", "html", "Real one"),
        ("```sh\n# not this\n```\n## Set up [it](https://x) ##\n# Later", "markdown", "Set up it"),
        ("<h1>In html</h1>\n\n# Later", "markdown", "In html"),
        ("#hashtag\ntext", "markdown", "fallback"),
        ("text", "pdf", "fallback"),
    ],
)
def test_a_page_is_called_by_its_first_heading_with_words(raw, kind, title):
    assert Page("k", raw, kind, "fallback").title == title


def test_a_page_with_no_heading_is_called_by_the_end_of_its_address(tmp_path):
    copy = _copy(
        tmp_path,
        "<!-- source: https://x/docs/set%20up/ -->\ntext\n<!-- source: https://x/b.html -->\nmore\n",
        "markdown",
    )

    assert [p.title for p in copy.pages] == ["set up", "b.html"]


def test_a_pdf_is_read_page_by_page(tmp_path, text_pdf):
    path = tmp_path / "m.pdf"
    path.write_bytes(text_pdf("first page", "", "third  page"))

    copy = read_copy(path, "pdf")

    assert copy.pages_by == "pdf-page"
    assert [(p.key, p.title, p.text) for p in copy.pages] == [
        ("1", "p. 1", "first page"),
        ("2", "p. 2", ""),
        ("3", "p. 3", "third page"),
    ]
