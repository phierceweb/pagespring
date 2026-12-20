"""``strip_hidden_blocks``: which script and style blocks leave a markdown page, and each shape
that keeps one, named by the reason it reports."""

from __future__ import annotations

import pytest

from pagespring.patterns._md_hidden import strip_hidden_blocks

_BLOCK = "<script>\nrun();\n</script>"


def _kept(md: str, *reasons: str) -> None:
    result = strip_hidden_blocks(md)
    assert (result.text, result.removed, result.refused) == (md, 0, list(reasons))


@pytest.mark.parametrize(
    "block",
    [
        _BLOCK,
        "<style>\n.a { color: red }\n\n.b { color: blue }\n</style>",
        '<script src="https://cdn.example/jquery.min.js"></script>',
        "<SCRIPT>\nrun();\n</SCRIPT>",
        "   <script>\n   run();\n   </script>",
        '<script type="">run();</script>',
        "<script type>run();</script>",
        '<script type="Text/JavaScript">run();</script>',
        "<script type='application/javascript' async>run();</script>",
        "<script type=module>run();</script>",
        "<style type='text/css'>a { color: red }</style>",
        '<script\n  src="x.js"\n  defer\n></script>',
        "<script>run();</script>  ",
        "<style><!-- a { color: red } --></style>",
    ],
)
def test_an_isolated_block_leaves_one_blank_line(block):
    result = strip_hidden_blocks(f"# Title\n\nBefore.\n\n{block}\n\nAfter.\n")

    assert result.text == "# Title\n\nBefore.\n\n\n\nAfter.\n"
    assert (result.removed, result.refused) == (1, [])


def test_blocks_against_each_other_and_against_prose_all_go():
    md = f'Before.\n<script src="a.js"></script>\n<style>\na {{}}\n</style>\n{_BLOCK}\nAfter.\n'

    result = strip_hidden_blocks(md)

    assert (result.text, result.removed) == ("Before.\n\n\n\nAfter.\n", 3)


def test_a_block_ending_a_page_without_a_newline_goes():
    assert strip_hidden_blocks(f"Before.\n\n{_BLOCK}").text == "Before.\n\n"


def test_a_second_pass_changes_nothing():
    once = strip_hidden_blocks(f"# T\n\n{_BLOCK}\n\n- a\n{_BLOCK}\n\npara\n{_BLOCK}\nmore\n")
    assert once.removed == 3

    again = strip_hidden_blocks(once.text)

    assert (again.text, again.removed) == (once.text, 0)


def test_a_self_closing_script_does_not_pair_with_a_later_closer():
    _kept('<script src="x.js" />\nShown text.\n</script>\n', "self-closing")
    _kept("<script src=x.js/>\nShown text.\n</script>\n", "self-closing")
    _kept(
        '<script src="x.js" />\n\n# Shown\n\n```html\n<script>\nrun();\n</script>\n```\n',
        "self-closing",
    )
    _kept("<script/>\n\nShown text.\n", "self-closing")


@pytest.mark.parametrize(
    "opener", ["<script foo='a' \"b\">", "<script src={`x`}>", "<script\nsrc='x' <b>"]
)
def test_a_start_tag_that_is_not_plain_keeps_its_block(opener):
    _kept(f"{opener}\nrun();\n</script>\n", "start-tag")


@pytest.mark.parametrize(
    "page",
    [
        "{% highlight html %}\n<script>\nrun();\n</script>\n{% endhighlight %}\n",
        f"Sample: {{% raw %}}\n\n{_BLOCK}\n\n{{% endraw %}}\n",
        f"{{{{< highlight html >}}}}\n{_BLOCK}\n{{{{< /highlight >}}}}\n",
        f"Sample: {{{{< highlight html >}}}}\n\n{_BLOCK}\n\n{{{{< /highlight >}}}}\n",
        f"{{{{% tab %}}}}\n\n{_BLOCK}\n\n{{{{% /tab %}}}}\n",
    ],
)
def test_a_page_holding_a_template_tag_is_left_whole(page):
    _kept(page, "template-page")


@pytest.mark.parametrize(
    "opener,closer",
    [
        ("<xmp>", "</xmp>"),
        ("<XMP>", "</XMP>"),
        ("<plaintext>", ""),
        ("Paste here: <textarea>", "</textarea>"),
    ],
)
def test_a_page_holding_a_text_element_is_left_whole(opener, closer):
    """What such an element holds is text a browser shows, across blank lines."""
    _kept(f"{opener}\n\n{_BLOCK}\n\n{closer}\n", "text-element-page")


@pytest.mark.parametrize("page", [f"# T\r\n\r\n{_BLOCK}\r\n", f"one\rtwo\n\n{_BLOCK}\n"])
def test_a_page_holding_a_carriage_return_is_left_whole(page):
    _kept(page, "cr-line-ending")


def test_every_page_level_reason_is_reported():
    _kept(
        f"{{% x %}} <textarea>\r\n\n{_BLOCK}\n",
        "template-page",
        "text-element-page",
        "cr-line-ending",
    )


def test_a_page_with_neither_element_reports_nothing():
    _kept("# T\n\n{% note %} <textarea></textarea>\r\n")


@pytest.mark.parametrize(
    "block",
    [
        '<script type="math/tex; mode=display">x^2</script>',
        '<script type="text/template">\n<p>Shown</p>\n</script>',
        '<script type="text/css">x</script>',
        '<style type="module">x</style>',
        '<script type="module" type="math/tex">x</script>',
    ],
)
def test_a_block_of_another_type_stays(block):
    _kept(f"Before.\n\n{block}\n\nAfter.\n", "type")


def test_a_block_with_text_after_its_closing_tag_stays():
    _kept("<script>run();</script> Shown text.\n", "text-after-close")
    _kept("<script>run();</script> \n", "text-after-close")
    _kept('<script>write("</script>"); Shown\n\nMore.\n', "text-after-close")
    _kept("<script>a</script x>Shown\n</script>\n", "text-after-close")
    # CommonMark reads on past a closing tag with a space; a browser does not.
    _kept("<script>a</script >\n\nShown text.\n", "text-after-close")


def test_a_block_its_own_tag_never_closes_stays():
    _kept("<script>\nrun();\n\nShown text.\n", "unclosed")


@pytest.mark.parametrize("other", ["</style>", "</pre>", "</TEXTAREA>"])
def test_a_script_another_closing_tag_cuts_short_stays(other):
    _kept(f"<script>\nrun('{other}');\n</script>\n\nShown text.\n", "cut-short")


@pytest.mark.parametrize(
    "opener,reason",
    [
        ('<script src="x.js" />\n', "self-closing"),
        ("<script>\nrun('</style>');\n</script>\n", "cut-short"),
    ],
)
def test_a_block_with_no_clear_end_keeps_the_whole_page(opener, reason):
    """Past it a fenced sample can read as blocks of the page."""
    sample = f"~~~html\n{_BLOCK}\n\n<style>\na {{ color: red }}\n</style>\n~~~\n"
    _kept(f"{_BLOCK}\n\n{opener}\nShown text.\n\n{sample}", reason, "unclear-end")


def test_a_script_open_to_the_end_of_the_page_keeps_itself_alone():
    """Nothing follows it, so the blocks before it are read as usual."""
    result = strip_hidden_blocks(f"{_BLOCK}\n\nShown.\n\n<script>\nrun();\n")

    assert result.text == "\n\nShown.\n\n<script>\nrun();\n"
    assert (result.removed, result.refused) == (1, ["unclosed"])


def test_a_script_body_holding_a_comment_opener_stays():
    """A browser can read past the first closing tag there."""
    _kept("<script>\n<!--\nrun('<script>');\n</script>\n\nShown text.\n", "comment-in-script")


@pytest.mark.parametrize("fence", ["```", "~~~", "> ```", "    ```", "1. ~~~~", "```a`b```"])
def test_a_block_holding_a_line_like_a_fence_stays(fence):
    _kept(f"<script>\n{fence}\n</script>\n", "fence-line")


def test_a_block_inside_a_list_item_or_a_quote_stays():
    _kept("- item\n\n  <script>run();</script>\n", "nested")
    _kept("> <script>run();</script>\n", "nested")


def test_a_block_the_parser_rewrote_stays():
    _kept("<script>\0</script>\n", "source-differs")


@pytest.mark.parametrize(
    "md",
    [
        f"- a\n{_BLOCK}\n- b\n",
        f"- a\n{_BLOCK}\n    indented\n",
        f"    one\n{_BLOCK}\n    two\n",
    ],
)
def test_a_removal_that_would_join_its_neighbours_is_undone(md):
    _kept(md, "reparse-differs")


def test_one_joining_removal_keeps_every_block_on_the_page():
    _kept(f"{_BLOCK}\n\n- a\n{_BLOCK}\n- b\n", "reparse-differs")


def test_a_refused_block_leaves_the_others_to_go():
    result = strip_hidden_blocks(f"{_BLOCK}\n\n<script>a</script> Shown.\n")

    assert (result.text, result.removed) == ("\n\n<script>a</script> Shown.\n", 1)
    assert result.refused == ["text-after-close"]


def test_a_fenced_sample_with_lines_that_only_look_like_closers_is_not_read():
    _kept(f"````html\n> ````\n    ````\n```\n{_BLOCK}\n````\n")


def test_samples_in_code_are_not_read():
    _kept("`<script>run();</script>` and\n\n    <script>\n    run();\n    </script>\n")


def test_a_unicode_line_separator_does_not_move_the_cut_onto_a_sample():
    """Two of them shift a ``splitlines`` reading two lines up, onto the identical fenced line."""
    fenced = "a b c\n\n```\n<script>run();</script>\n```\n"

    result = strip_hidden_blocks(f"{fenced}<script>run();</script>\n")

    assert (result.text, result.removed) == (f"{fenced}\n", 1)


# A page of the manual the rule was written for, its scripts shortened.
_HEAD = """<!-- source: https://raw.githubusercontent.com/o/r/master/docs/control/time/README.md -->

# Precision Date and Time (Local Time + 0.1%)

"""
_SCRIPTS = """<script src="../../jquery.min.js"></script>
<script src="../../qrcodeborder.js"></script>
"""
_STYLE = """<style>
        #qrcode{
            width: 100%;
        }
        div{
            width: 100%;
            display: inline-block;
        }
</style>
"""
_PROSE = """
Simply point your camera at this animated QR Code, to set your date and time.\x20

<center>
<div id="qrcode"></div>
<br>
</center>
QR Command: <b id="qrtext"></b>

## ver 1.0
[BACK](..)

"""
_CODE = """<script>
var once = true;
var cmd = "";

function makeQR() {\t
  if(once === true)
  {
    qrcode = new QRCode(document.getElementById("qrcode"),\x20
    {
      text : "oT0",
    });
    once = false;
  }
}
function padTime(i) {
  if (i < 10) {i = "0" + i;}  // add zero in front of numbers < 10
  return i;
}

makeQR();

</script>
"""


def test_a_real_page_keeps_every_other_line():
    result = strip_hidden_blocks(_HEAD + _SCRIPTS + _STYLE + _PROSE + _CODE + "\n\n\n")

    assert result.text == _HEAD + "\n\n\n" + _PROSE + "\n" + "\n\n\n"
    assert (result.removed, result.refused) == (4, [])


def test_the_parser_adds_nothing_to_the_log(caplog):
    """It logs each rule it tries at DEBUG, which a configured ``LOG_FILE`` records."""
    with caplog.at_level("DEBUG"):
        strip_hidden_blocks(f"# T\n\n{_BLOCK}\n")

    assert [r for r in caplog.records if r.name.startswith("markdown_it")] == []
