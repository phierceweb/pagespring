"""_page_diff: which pages are new, gone, edited, moved or the same, and the size of an edit."""

import pytest

from pagespring import _page_diff
from pagespring._page_diff import diff_copies
from pagespring._page_split import Copy, Page


def _html(**pages):
    return Copy(
        "source",
        Page("", "", "html", ""),
        [Page(key, raw, "html", f"title {key}") for key, raw in pages.items()],
    )


def _pdf(*texts):
    pages = [Page(str(n), text, "pdf", f"p. {n}") for n, text in enumerate(texts, 1)]
    return Copy("pdf-page", Page("", "", "pdf", ""), pages)


def _titles(refs):
    return [ref["title"] for ref in refs]


def test_each_page_is_new_gone_edited_or_the_same():
    old = _html(a="<p>one</p>", b="<p>two words</p>", c="<p>three</p>")
    new = _html(a="<p>one</p>", b="<p>two other words</p>", d="<p>four</p>")

    diff = diff_copies(old, new)

    assert diff.new == [{"page": "d", "title": "title d"}]
    assert diff.gone == [{"page": "c", "title": "title c"}]
    assert diff.edited == [
        {"page": "b", "title": "title b", "added": 1, "removed": 0, "was": "", "now": "other"}
    ]
    assert (diff.same, diff.moved, diff.reordered) == (1, 0, False)


def test_a_page_whose_markup_alone_changed_is_the_same():
    old = _html(a='<p>one <a href="https://x/1">two</a></p>')
    new = _html(a='<div>one</div><p class="n"><a href="https://x/2">two</a></p>')

    diff = diff_copies(old, new)

    assert (diff.edited, diff.same) == ([], 1)


def test_a_page_at_a_new_address_moved_one_to_one():
    """Two old pages with the same words take the first two of three new ones."""
    old = _html(a="<p>same</p>", b="<p>same</p>", c="<p>kept</p>")
    new = _html(x="<p>same</p>", c="<p>kept</p>", y="<div>same</div>", z="<p>same</p>")

    diff = diff_copies(old, new)

    assert (_titles(diff.new), diff.gone) == (["title z"], [])
    assert (diff.same, diff.moved) == (3, 2)


def test_pages_with_no_words_are_never_a_move():
    diff = diff_copies(_html(a="<img src='1'>"), _html(b="<img src='1'>"))

    assert (len(diff.new), len(diff.gone), diff.moved) == (1, 1, 0)


def test_kept_pages_in_another_order_are_reported():
    old = _html(a="<p>1</p>", b="<p>2</p>")

    assert diff_copies(old, _html(b="<p>2</p>", x="<p>9</p>", a="<p>1</p>")).reordered
    assert not diff_copies(old, _html(x="<p>9</p>", a="<p>1</p>", b="<p>2</p>")).reordered


def test_edits_come_largest_first_by_words_added_and_removed():
    old = _html(a="<p>1 2</p>", b="<p>1 2 3 4</p>", c="<p>x</p>")
    new = _html(a="<p>1 2 9</p>", b="<p>7 8 9 4</p>", c="<p>x y z</p>")

    edited = diff_copies(old, new).edited

    assert [(e["page"], e["added"], e["removed"]) for e in edited] == [
        ("b", 3, 3),
        ("c", 2, 0),
        ("a", 1, 0),
    ]


def test_an_edit_keeps_its_first_change_cut_short():
    long = " ".join(["word"] * 40)
    old = _html(a=f"<p>same</p><p>{long}</p><p>end</p>")
    new = _html(a="<p>same</p><p>9</p><p>end</p>")

    [edit] = diff_copies(old, new).edited

    assert (edit["added"], edit["removed"]) == (1, 40)
    assert (edit["was"], edit["now"]) == (long[:60], "9")


def test_a_common_word_is_still_matched_in_a_long_page():
    """difflib's autojunk would drop a word that fills the page and call every one of them changed."""
    old = _html(a=f"<p>{'the knob ' * 300}</p>")
    new = _html(a=f"<p>{'the knob ' * 150}turns {'the knob ' * 150}</p>")

    [edit] = diff_copies(old, new).edited

    assert (edit["added"], edit["removed"]) == (1, 0)


def test_a_very_long_run_counts_every_word_of_both_sides(monkeypatch):
    monkeypatch.setattr(_page_diff, "_MAX_RUN_WORDS", 7)
    old, new = _html(a="<p>1 2 3 4</p>"), _html(a="<p>1 2 3 9</p>")

    [edit] = diff_copies(old, new).edited
    assert (edit["added"], edit["removed"], edit["was"], edit["now"]) == (
        4,
        4,
        "1 2 3 4",
        "1 2 3 9",
    )

    monkeypatch.setattr(_page_diff, "_MAX_RUN_WORDS", 8)
    [edit] = diff_copies(old, new).edited
    assert (edit["added"], edit["removed"]) == (1, 1)


def test_pdf_pages_align_past_an_inserted_and_a_removed_page():
    old = _pdf("one", "two", "three", "four")
    new = _pdf("one", "extra", "two", "three!")

    diff = diff_copies(old, new)

    assert _titles(diff.new) == ["p. 2"]
    assert _titles(diff.gone) == ["p. 4"]
    [edit] = diff.edited
    assert (edit["page"], edit["title"]) == ("4", "p. 4 (was p. 3)")
    assert diff.same == 2


def test_pdf_pages_with_no_text_compare_as_equal():
    diff = diff_copies(_pdf("", "a", ""), _pdf("", "b", ""))

    assert (len(diff.edited), diff.same) == (1, 2)


@pytest.mark.parametrize("copy", [_html(a="<p>1</p>", b="<p>2</p>"), _pdf("1", "2", "2")])
def test_a_copy_against_itself_has_no_change(copy):
    diff = diff_copies(copy, copy)

    assert diff == ([], [], [], len(copy.pages), 0, False)


def test_an_edited_page_is_called_by_its_new_title():
    old = Copy("source", Page("", "", "html", ""), [Page("a", "<h1>Was</h1>", "html", "")])
    new = Copy("source", Page("", "", "html", ""), [Page("a", "<h1>Is</h1>", "html", "")])

    assert _titles(diff_copies(old, new).edited) == ["Is"]
