"""Generated pages with no ``<main>`` or ``<article>``: the node taken holds most of the page's own
text."""

from __future__ import annotations

import random
import re
from collections import Counter

from pagespring.patterns._readable import clean, main_content
from pagespring.patterns._soup import parse_html


def _block(r: random.Random, n: int) -> str:
    """``n`` four-letter words of a chapter in one block, or in a section of several."""
    if n < 12 or r.random() < 0.5:
        tag = r.choice(["p", "pre", "blockquote"])
        return f"<{tag}>{'text' * n}</{tag}>"
    cut = r.randint(4, n - 4)
    tag = r.choice(["div", "section"])
    return f"<{tag}>{_block(r, cut)}{_block(r, n - cut)}</{tag}>"


def test_generated_pages_keep_their_text_and_leave_what_is_beside_it():
    split = beside = 0
    for n in range(2000):
        r = random.Random(n)
        sizes = [r.randint(5, 80) for _ in range(r.randint(1, 8))]
        chapter = "".join(_block(r, k) for k in sizes)
        quiet = r.random() < 0.5  # else the menu or the aside can be the densest block
        menu = f"<li><a href='/'>{'menu' * 3}</a></li>" * (1 if quiet else 60)
        small = r.randint(1, 3 if quiet else 60)
        sidebar = f"<div><ul>{menu}</ul></div><div><p>{'side' * small}</p></div>"
        wrapped = r.random() < 0.7
        page = f"{sidebar}<div>{chapter}</div>" if wrapped else f"{chapter}{sidebar}"

        node = main_content(parse_html(f"<html><body>{page}</body></html>"))

        assert node is not None, n
        taken = {w: node.get_text().count(w) for w in ("text", "side", "menu")}
        assert 5 * (taken["text"] + taken["side"]) >= 4 * (sum(sizes) + small), (n, page)
        if quiet and wrapped and sum(sizes) >= 4 * small:
            assert (taken["side"], taken["menu"]) == (0, 0), (n, page)
            beside += 1
        split += len(sizes) > 1
    assert min(split, beside) > 600


def test_leaving_a_list_out_of_the_count_never_takes_less_of_the_page():
    """``aside`` text is counted too, so the node is the one taken without it or one around it."""
    larger = split = 0
    for n in range(1000):
        r = random.Random(n)
        rows = "".join(f"<li>{i}.1 <a href='/{i}'>entry</a></li>" for i in range(r.randint(2, 90)))
        sizes = [r.choice([2, 10, 60]) for _ in range(r.randint(1, 5))]
        chapter = "".join(f"<div>{_block(r, k)}</div>" for k in sizes)
        body = f"<div id='list'><ul>{rows}</ul></div><div>{chapter}</div>"
        soup = parse_html(f"<html><body><div>{body}</div></body></html>")

        plain = main_content(soup)
        node = main_content(soup, soup.select("#list"))

        assert plain is not None and node is not None, n
        assert any(el is node for el in (plain, *plain.parents)), (n, body)
        assert 5 * node.get_text().count("text") >= 4 * sum(sizes), (n, body)
        larger += node is not plain
        split += len(sizes) > 1 and node is plain
    assert min(larger, split) > 100


def _bare_page(r: random.Random, tag: str) -> str:
    """Items in ``tag`` with no list around them, under ``body`` or a wrapper, beside plain divs."""
    items = "".join(
        f"<{tag}><b>name</b><br>{'text' * r.randint(1, 80)}"
        f"{'<pre>text</pre>' * r.choice([0, 0, 1])}</{tag}>"
        for _ in range(r.randint(1, 12))
    )
    wrap = r.choice(["", "div", "section"])
    chapter = f"<{wrap} id='page'>title{items}</{wrap}>" if wrap else items
    menu = f"<{tag}><a href='/'>menu</a></{tag}>" * r.choice([0, 3, 60])
    beside = f"<div id='menu'>{menu}</div><div id='foot'>{'side' * r.choice([0, 1, 90])}</div>"
    return beside + chapter if r.random() < 0.5 else chapter + beside


def _taken(body: str) -> str | None:
    node = main_content(parse_html(f"<html><body>{body}</body></html>"))
    return None if node is None else str(node.get("id") or node.name)


def _own(page: str) -> int:
    """The characters of ``page`` outside its links; none of its words is split by a space."""
    return len(re.sub(r"<a .*?</a>|<[^>]+>", "", page))


def test_bare_list_items_are_weighed_as_paragraphs_are_when_no_block_is_on_the_page():
    taken = Counter(
        (_taken(_bare_page(random.Random(n), "li")), _taken(_bare_page(random.Random(n), "p")))
        for n in range(600)
        if _own(_bare_page(random.Random(n), "li")) >= 200
    )
    assert all(bare == paragraphs for bare, paragraphs in taken)
    assert min(taken["page", "page"], taken["body", "body"]) > 100


def test_bare_list_items_stand_alone_on_a_short_page_with_half_its_text():
    """And on a longer one with four fifths."""
    taken = Counter()
    for n in range(1200):
        r = random.Random(n)
        sizes = [r.randint(4, 20) for _ in range(r.randint(1, 4))]
        chapter = "".join(f"<li>{'text' * k}</li>" for k in sizes)
        menu = "<li><a href='/'>menu</a></li>" * r.choice([0, 3])
        side = r.randint(0, 40)
        beside = f"<div>{menu}</div><div><a href='/'>{'menu' * 90}</a>{'side' * side}</div>"
        tag = r.choice(["div", "section"])
        chapter = f"<{tag} id='page'>title{chapter}</{tag}>"
        held = len("title") + 4 * sum(sizes)
        own = held + 4 * side
        alone = 2 * held >= own if own < 200 else 5 * held >= 4 * own

        node = _taken(beside + chapter if r.random() < 0.5 else chapter + beside)

        assert node == ("page" if alone else "body"), n
        taken[own < 200, alone] += 1
    assert len(taken) == 4 and min(taken.values()) > 50


def test_a_short_page_beside_a_list_of_bare_items_keeps_half_its_text():
    """The list set aside, or few enough of its words outside its links to matter."""
    split = plain = 0
    for n in range(1000):
        r = random.Random(n)
        entries = "".join(f"<li><a href='/{i}'>entry</a></li>" for i in range(r.randint(2, 90)))
        sizes = [r.randint(1, 12) for _ in range(r.randint(1, 4))]
        bare = r.random() < 0.5
        said = "".join(f"<div>{'<li>' if bare else ''}{'text' * k}</div>" for k in sizes)
        blocks = [f"<div id='list'>{entries}</div>", f"<div>{said}</div>"]
        if r.random() < 0.5:
            blocks.reverse()
        soup = parse_html(f"<html><body><div>{''.join(blocks)}</div></body></html>")

        for node in (main_content(soup), main_content(soup, soup.select("#list"))):
            assert node is not None, n
            assert 2 * node.get_text().count("text") >= sum(sizes), n
        split += bare and len(sizes) > 1
        plain += not bare
    assert min(split, plain) > 300


def test_a_short_page_keeps_half_its_text_beside_a_numbered_list_set_aside():
    outweighed = 0
    for n in range(1000):
        r = random.Random(n)
        numbers = range(1, r.randint(2, 30) + 1)
        entries = "".join(f"<li>{i}. <a href='/{i}'>entry</a></li>" for i in numbers)
        sizes = [r.randint(1, 12) for _ in range(r.randint(1, 4))]
        said = "".join(f"<div><li>{'text' * k}</div>" for k in sizes)
        blocks = [f"<div id='list'>{entries}</div>", f"<div>{said}</div>"]
        if r.random() < 0.5:
            blocks.reverse()
        soup = parse_html(f"<html><body><div>{''.join(blocks)}</div></body></html>")

        node = main_content(soup, soup.select("#list"))

        assert node is not None and 2 * node.get_text().count("text") >= sum(sizes), n
        listed = sum(len(f"{i}.") for i in numbers)
        outweighed += listed > 4 * sum(sizes) and listed + 4 * sum(sizes) < 200
    assert outweighed > 100


def test_bare_list_items_beside_a_block_of_text_are_not_weighed():
    """A ``<span>`` is never weighed, so a page of them says what the block alone would be."""
    taken = Counter()
    for n in range(600):
        r = random.Random(n)
        entries = [
            f"<a href='/{i}'>{'menu' * 9}</a>{r.choice(['', '', 'side'])}" for i in range(60)
        ]
        block = f"<div id='block'>{_block(r, r.randint(4, 200))}</div>"
        bare, spans = (
            _taken(f"<div id='menu'>{''.join(f'<{t}>{e}</{t}>' for e in entries)}</div>{block}")
            for t in ("li", "span")
        )
        assert bare == spans, n
        taken[bare] += 1
    assert min(taken["block"], taken["body"]) > 100


def test_the_text_of_every_unclosed_item_is_taken():
    for n in range(300):
        r = random.Random(n)
        items = "".join(
            f"<li><b>{i}</b><br>item{i}. {'text ' * r.randint(1, 80)}" for i in range(9)
        )
        wrap = r.choice(["div", "section"])
        page = f"<div><a href='/'>menu</a></div><{wrap}>{items}</{wrap}><div>foot</div>"
        node = main_content(parse_html(f"<html><body>{page}</body></html>"))
        assert node is not None, n
        said = node.get_text()
        assert all(f"item{i}." in said for i in range(9)), n
        assert "menu" not in said and "foot" not in said, n


_HIDDEN = [
    '<input type="hidden" name="csrf" value="{}">',
    "<INPUT VALUE={} TYPE=HIDDEN>",
    "<input value='{}' type='Hidden' />",
]
_SHOWN = [
    '<input type="text" value="{}">',
    "<input value='{}'>",
    '<input type="checkbox" name="hidden{}">',
    "<p>text {}</p>",
    "text {} ",
    "<select><option>{}</option></select>",
]


def test_hidden_fields_leave_a_page_as_it_would_be_without_them():
    fields: Counter[str] = Counter()
    for n in range(500):
        r = random.Random(n)
        with_them = without = ""
        for i in range(r.randint(1, 12)):
            hides = r.random() < 0.5
            piece = r.choice(_HIDDEN if hides else _SHOWN)
            fields[piece] += 1
            with_them += piece.format(i)
            without += "" if hides else piece.format(i)
            if r.random() < 0.2:
                tag = r.choice(["form", "div"])
                with_them, without = (f"<{tag}>{s}</{tag}>" for s in (with_them, without))

        cleaned = []
        for markup in (with_them, without):
            main = parse_html(f"<main>{markup}</main>").find("main")
            clean(main, "https://vendor.example/")
            cleaned.append(str(main))

        assert cleaned[0] == cleaned[1], (n, with_them)
        assert cleaned[0].count("<input") == without.lower().count("<input"), (n, with_them)
    assert min(fields.values()) > 100, fields
