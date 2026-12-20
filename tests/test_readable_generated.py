"""Generated pages with no ``<main>`` or ``<article>``: the node taken holds four fifths of the page's
own text, and nothing beside a wrapper that already does."""

from __future__ import annotations

import random

from pagespring.patterns._readable import main_content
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
