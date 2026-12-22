"""chapter_crawl: the pages one seed page links, one hop, crawled only when asked for by name
(mocked fetch)."""

from __future__ import annotations

import random
import re
from collections import Counter
from posixpath import dirname, normpath
from urllib.parse import urlsplit

import pytest
from pw_foundation.exceptions import InvalidInputError

from pagespring import http, orchestrate, raw_io, refresh, renormalize
from pagespring.base import Pattern
from pagespring.config import cfg
from pagespring.patterns import _sitemap, chapter_crawl
from pagespring.patterns._soup import parse_html
from pagespring.patterns.chapter_crawl import ChapterCrawlPattern, _extractor
from pagespring.patterns.chapter_crawl import _chapters as chapters
from pagespring.patterns.chapter_crawl import _scope as scope
from pagespring.registry import classify

_H = "https://vendor.example"
_SEED = f"{_H}/manual/"


@pytest.fixture(autouse=True)
def _incoming_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(orchestrate.cfg, "INCOMING_DIR", str(tmp_path / "incoming"))


def _page(title, *links, body=None):
    anchors = "".join(f'<li><a href="{href}">{href}</a></li>' for href in links)
    prose = body if body is not None else f"Body of {title}. " * 10
    return (
        f"<html><head><title>{title} | Vendor</title></head><body><nav>Global nav</nav>"
        f"<main><h1>{title}</h1><p>{prose}</p><ul>{anchors}</ul></main>"
        "<footer>Site footer</footer></body></html>"
    )


def _serve(monkeypatch, pages, *, redirects=None):
    asked = []

    def fetch(url, **kwargs):
        asked.append(url)
        url = (redirects or {}).get(url, url)
        if url not in pages:
            raise OSError(f"404 {url}")
        return url, pages[url]

    monkeypatch.setattr(http, "fetch_text", fetch)
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: asked.append("wait"))
    return asked


def _manual(*chapters, links=None):
    """A seed linking ``chapters`` (or ``links``) and a page for each."""
    pages = {_SEED: _page("Manual", *(links or [f"{c}/" for c in chapters]))}
    return pages | {f"{_SEED}{c}/": _page(c) for c in chapters}


def _staged(acq, tmp_path):
    text = ChapterCrawlPattern().normalize(acq, tmp_path).read_text(encoding="utf-8")
    return text, re.findall(r"<!-- source: (\S+) -->", text)


def test_it_is_opt_in_and_matches_nothing():
    pattern = ChapterCrawlPattern()

    assert isinstance(pattern, Pattern)
    assert (pattern.name, pattern.opt_in, pattern.single_fetch) == ("chapter_crawl", True, False)
    assert pattern.match(_SEED) is False


def test_the_seed_then_its_chapters_are_staged_in_link_order(tmp_path, monkeypatch):
    asked = _serve(monkeypatch, _manual("zeta", "alpha", "mid"))

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)
    text, sources = _staged(acq, tmp_path)

    assert sources == [_SEED, f"{_SEED}zeta/", f"{_SEED}alpha/", f"{_SEED}mid/"]
    assert (acq.pages, acq.lost, acq.truncated) == (4, 0, False)
    assert (acq.kind, acq.slug, acq.title) == ("html", "vendor-manual", "Manual | Vendor")
    assert asked == [_SEED, "wait", sources[1], "wait", sources[2], "wait", sources[3]]
    assert "Global nav" not in text and "Site footer" not in text
    assert "<title>Manual | Vendor</title>" in text


def test_a_chapters_own_links_are_not_followed(tmp_path, monkeypatch):
    pages = _manual("one") | {f"{_SEED}one/": _page("one", "/manual/deep/")}
    asked = _serve(monkeypatch, pages | {f"{_SEED}deep/": _page("deep")})

    ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert f"{_SEED}deep/" not in asked


@pytest.mark.parametrize(
    ("final", "expected"),
    [
        (f"{_H}/manual/", f"{_H}/manual/"),
        (f"{_H}/docs/manual", f"{_H}/docs/"),
        (f"{_H}/docs/index.html", f"{_H}/docs/"),
        (f"{_H}/manual", f"{_H}/"),
        (f"{_H}/", f"{_H}/"),
        (_H, f"{_H}/"),
        (f"{_H}/manual/?lang=en#top", f"{_H}/manual/"),
    ],
)
def test_a_trailing_slash_scopes_to_the_seeds_children_and_none_to_its_siblings(final, expected):
    assert scope(final) == expected


def test_a_title_written_over_lines_is_one_line(tmp_path, monkeypatch):
    pages = _manual("a")
    pages[_SEED] = pages[_SEED].replace("Manual | Vendor", "Manual\n  | Vendor")
    _serve(monkeypatch, pages)

    assert ChapterCrawlPattern().acquire(_SEED, tmp_path).title == "Manual | Vendor"


def test_the_scope_is_the_url_the_seed_lands_on(tmp_path, monkeypatch):
    pages = {
        f"{_H}/v2/manual/": _page("Manual", "a/", "/manual/b/"),
        f"{_H}/v2/manual/a/": _page("a"),
        f"{_H}/manual/b/": _page("b"),
    }
    _serve(monkeypatch, pages, redirects={f"{_H}/manual": f"{_H}/v2/manual/"})

    acq = ChapterCrawlPattern().acquire(f"{_H}/manual", tmp_path)

    assert _staged(acq, tmp_path)[1] == [f"{_H}/v2/manual/", f"{_H}/v2/manual/a/"]
    assert acq.slug == "vendor-v2-manual"


def test_repeats_of_a_page_collapse_to_its_first_link():
    links = ["a", "a/", "a#part", "a?x=1", "./a", " b/ ", "/manual/a", "../manual/b"]

    assert chapters(_page("M", *links), _SEED) == [f"{_SEED}a", f"{_SEED}b/"]


@pytest.mark.parametrize(
    "href",
    [
        "",
        "#top",
        "?print=1",
        "/manual",
        "/manual-old/a/",
        "/blog/a/",
        "..",
        "https://other.example/manual/a/",
        "mailto:help@vendor.example",
        "javascript:void(0)",
        "tel:+15550100",
        "ftp://vendor.example/manual/a/",
        "http://[broken/manual/a/",
        "guide.pdf",
        "shot.PNG",
        "files/all.tar.gz",
        "404.html",
        "404/",
    ],
)
def test_a_link_that_names_no_chapter_is_left_out(href):
    assert chapters(_page("M", href, "kept/"), _SEED) == [f"{_SEED}kept/"]


def test_a_page_named_like_a_file_is_a_chapter():
    links = ["intro.html", "setup.php", "v2.1", "Vue.js", "pdf/", "export.csv/"]

    assert chapters(_page("M", *links), _SEED) == [f"{_SEED}{x}" for x in links]


def test_links_outside_the_main_content_count(tmp_path, monkeypatch):
    """A manual's contents list often sits in the page's navigation."""
    seed = "<html><body><nav><a href='a/'>A</a></nav><main><p>Start here.</p></main></body></html>"
    _serve(monkeypatch, {_SEED: seed, f"{_SEED}a/": _page("a")})

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert _staged(acq, tmp_path)[1] == [_SEED, f"{_SEED}a/"]


def test_a_chapter_that_fails_or_is_empty_counts_as_lost(tmp_path, monkeypatch):
    pages = _manual("one", "empty", links=["one/", "gone/", "empty/"])
    pages[f"{_SEED}empty/"] = "<html><body><img src='x.png'></body></html>"
    _serve(monkeypatch, pages)

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert (acq.pages, acq.lost, acq.truncated) == (2, 2, False)


def test_identical_chapters_are_staged_once(tmp_path, monkeypatch):
    pages = _manual("one", "two") | {f"{_SEED}two/": _page("one")}
    _serve(monkeypatch, pages)

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert (acq.pages, acq.lost) == (2, 0)


@pytest.mark.parametrize(("seed", "other"), [("", "index.html"), ("index.html", "./")])
def test_the_opening_page_is_staged_once_under_both_its_addresses(
    tmp_path, monkeypatch, seed, other
):
    entries = [f'<a href="/manual/{h}">{h}</a>' for h in (other, "one/", "two/")]
    opening = _beside_contents("What is inside", entries, "<p>Start here</p>")
    _serve(
        monkeypatch,
        {
            _SEED: opening,
            f"{_SEED}index.html": opening,
            f"{_SEED}one/": _beside_contents("What is inside", entries, "<p>Press play.</p>"),
            f"{_SEED}two/": _beside_contents("What is inside", entries, "<p>Press stop.</p>"),
        },
    )

    acq = ChapterCrawlPattern().acquire(_SEED + seed, tmp_path)

    assert (acq.pages, acq.lost) == (3, 0)
    assert _staged(acq, tmp_path)[1] == [_SEED + seed, f"{_SEED}one/", f"{_SEED}two/"]


def test_a_chapter_redirecting_out_of_scope_is_skipped(tmp_path, monkeypatch):
    pages = _manual("one", "two") | {f"{_H}/login/": _page("login")}
    _serve(monkeypatch, pages, redirects={f"{_SEED}two/": f"{_H}/login/"})

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert _staged(acq, tmp_path)[1] == [_SEED, f"{_SEED}one/"]
    assert acq.lost == 0


@pytest.mark.parametrize(("cap", "pages", "truncated"), [("3", 3, True), ("4", 4, False)])
def test_the_page_cap_counts_the_seed_and_marks_the_crawl_truncated(
    tmp_path, monkeypatch, cap, pages, truncated
):
    monkeypatch.setenv("PAGESPRING_MAX_PAGES", cap)
    _serve(monkeypatch, _manual("one", "two", "three"))

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert (acq.pages, acq.truncated) == (pages, truncated)


@pytest.mark.parametrize(
    ("seed", "page", "said"),
    [
        (_SEED, _page("M", "/blog/"), _SEED),
        (f"{_H}/docs/m", _page("M", "#a", "/blog/"), f"{_H}/docs/"),
    ],
)
def test_a_seed_linking_no_chapter_is_refused_naming_the_scope(
    tmp_path, monkeypatch, seed, page, said
):
    _serve(monkeypatch, {seed: page})

    with pytest.raises(InvalidInputError, match=f"no page under {re.escape(said)} "):
        ChapterCrawlPattern().acquire(seed, tmp_path)


def test_pages_with_no_readable_content_are_refused(tmp_path, monkeypatch):
    empty = "<html><body><a href='a/'></a><img src='x.png'></body></html>"
    _serve(monkeypatch, {_SEED: empty, f"{_SEED}a/": empty})

    with pytest.raises(InvalidInputError, match="readable content"):
        ChapterCrawlPattern().acquire(_SEED, tmp_path)


def _bare(title, *links):
    anchors = "".join(f"<li><a href='{href}'>{href}</a>" for href in links)
    return (
        f"<html><head><title>{title}</title></head><body>"
        "<div class='top'><a href='/'>Home</a></div>"
        f"<div class='strip'><div class='heading'>{title}</div>{anchors}"
        f"<li><b>{title}</b><br>" + f"Body of {title}. " * 10 + "</div></body></html>"
    )


def test_a_manual_whose_text_hangs_under_bare_list_items_is_staged(tmp_path, monkeypatch):
    _serve(monkeypatch, {_SEED: _bare("Manual", "a/"), f"{_SEED}a/": _bare("Chapter A")})

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert (acq.pages, acq.lost) == (2, 0)
    seed, one = re.split(r"<!-- source: \S+ -->", _staged(acq, tmp_path)[0])[1:]
    assert seed.count("Body of Manual.") == 10 and one.count("Body of Chapter A.") == 10
    assert "Home" not in seed + one


@pytest.mark.parametrize("end", ["</li>", ""], ids=["closed", "unclosed"])
@pytest.mark.parametrize("number", ["", "{}. "], ids=["plain", "numbered"])
def test_a_short_chapter_beside_a_longer_contents_list_of_bare_items_is_staged(
    tmp_path, monkeypatch, number, end
):
    entries = "".join(
        f"<li>{number.format(1000 + i)}<a href='{_SEED}c{i % 3}/#s{i}'>"
        f"The contents list's own entry for part {i} of the whole printed manual</a>{end}"
        for i in range(90)
    )

    def page(title):
        items = f"<li><b>{title}</b><br>" + f"Body of {title}. " * 3 + end
        return f"<html><body><div>{entries}</div><div>{items}</div></body></html>"

    pages = {_SEED: page("Manual"), **{f"{_SEED}c{i}/": page(f"Chapter {i}") for i in range(3)}}
    _serve(monkeypatch, pages)

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert (acq.pages, acq.lost) == (4, 0)
    sections = re.split(r"<!-- source: \S+ -->", _staged(acq, tmp_path)[0])[1:]
    assert [s.count("own entry") for s in sections] == [90, 0, 0, 0]
    assert all(s.count(f"Body of Chapter {i}.") == 3 for i, s in enumerate(sections[1:]))


@pytest.mark.parametrize("url", ["./manual.html", "file:///tmp/manual.html", "manual"])
def test_a_seed_that_is_not_a_web_url_is_refused(tmp_path, url):
    with pytest.raises(InvalidInputError, match="http"):
        ChapterCrawlPattern().acquire(url, tmp_path)


def test_an_ingest_by_name_replays_and_refreshes_through_the_same_pattern(tmp_path, monkeypatch):
    pages = _manual("one", "two")
    _serve(monkeypatch, pages)
    assert classify(_SEED).name == "docs_probe"

    res = orchestrate.run_ingest(_SEED, pattern_name="chapter_crawl", keep_raw=True)
    assert (res["pattern"], res["slug"], res["pages"]) == ("chapter_crawl", "vendor-manual", 3)
    kept = raw_io.pages(tmp_path / "incoming/vendor-manual/raw", "*.html")
    assert [raw_io.read_page(p) for p in kept] == list(pages.values())
    assert renormalize.run_renormalize("vendor-manual")["changed"] is False

    assert refresh.refresh_slug("vendor-manual")["status"] == "unchanged"
    pages[f"{_SEED}two/"] = _page("two, revised")
    assert refresh.refresh_slug("vendor-manual")["status"] == "changed"
    staged = (tmp_path / "incoming/vendor-manual/vendor-manual.html").read_text(encoding="utf-8")
    assert "two, revised" in staged


_CONTENTS = ["one/", "one/#setup", "two/", "two/#tips"]
_PROSE = "Turn the dial until the light goes out, then wait for it to settle. " * 4


def _with_contents(title, prose, *, up="", extra=""):
    """A page beside the manual's whole contents list, its links written relative to the page."""
    entries = "".join(f'<li><a href="{up}{h}">Entry {h}</a></li>' for h in _CONTENTS)
    return (
        f"<html><head><title>{title}</title></head><body><main>"
        f"<aside><ul>{entries}</ul></aside><h1>{title}</h1><p>{prose}</p>{extra}</main></body></html>"
    )


def _sections(tmp_path, monkeypatch, *, opening="", one="", two=""):
    """The staged seed and first chapter, with a block added to each of the three pages."""
    _serve(
        monkeypatch,
        {
            _SEED: _with_contents("Manual", _PROSE, extra=opening),
            f"{_SEED}one/": _with_contents("One", _PROSE, up="../", extra=one),
            f"{_SEED}two/": _with_contents("Two", _PROSE, up="../", extra=two),
        },
    )
    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)
    assert (acq.pages, acq.lost) == (3, 0)
    return re.split(r"<!-- source: \S+ -->", _staged(acq, tmp_path)[0])[1:3]


def test_a_contents_list_repeated_on_every_chapter_is_staged_once(tmp_path, monkeypatch):
    seed, one = _sections(tmp_path, monkeypatch)

    assert [seed.count(f"Entry {h}<") for h in _CONTENTS] == [1, 1, 1, 1]
    assert "Entry" not in one
    assert "<h1>One</h1>" in one and "wait for it to settle" in one


def _said(block):
    """Each text of ``block``, for an opening page to have."""
    return "".join(f"<p>{text}</p>" for text in parse_html(block).stripped_strings)


def test_a_list_with_a_button_in_it_goes(tmp_path, monkeypatch):
    """Extraction drops buttons, so the staged seed lacks the button's label."""
    block = _LISTED.replace("</ul>", "<li><button>Send</button></li></ul>")
    seed, one = _sections(
        tmp_path, monkeypatch, opening=_said(_LISTED) + block, one=block, two=block
    )

    assert "Delay taps" in seed and "Delay" not in one


_LISTED = (
    '<ul><li><a href="../two/">Delay taps</a></li><li><a href="../two/#tips">Delay</a></li></ul>'
)


@pytest.mark.parametrize(
    "block",
    [
        '<aside><p>Heads up: read <a href="../two/">kept</a> and <a href="../two/#tips">it</a>'
        " before you open the case.</p></aside>",
        '<ul><li><a href="../two/">kept seventeen</a></li>'
        '<li><a href="../two/#tips">and twenty letters</a> Manual</li></ul>',
        '<ul><li><a href="../two/">kept</a></li><li><a href="../three/">Elsewhere</a></li></ul>',
        '<ul><li><a href="../two/">kept</a></li><li><a href="../two/#new">Unlisted</a></li></ul>',
        '<ul><li><a href="../two/">kept</a></li></ul>',
        '<ul><li><a href="../two/">kept</a></li><li><a href="http://[broken/">Broken</a></li></ul>',
        '<ul><li><a href="../two/">kept <a href="../two/#tips">and a link inside it</a></a>'
        " Manual</li></ul>",
        '<div><a href="../two/"><img src="/kept.png"></a><a href="../one/"><img src="/b.png"></a></div>',
    ],
    ids=[
        "callout",
        "82% links",
        "page the seed lacks",
        "anchor the seed lacks",
        "one link",
        "malformed link",
        "link in a link",
        "linked pictures",
    ],
)
def test_a_block_that_is_not_the_contents_stays_on_every_chapter(tmp_path, monkeypatch, block):
    _seed, one = _sections(tmp_path, monkeypatch, opening=_said(block), one=block, two=block)

    assert "kept" in one


def test_a_chapters_list_of_its_own_sections_stays(tmp_path, monkeypatch):
    """Written alike on every page, each of them links the page it is on."""
    sections = '<ul><li><a href="#setup">Setup</a></li><li><a href="#tips">Tips</a></li></ul>'
    _seed, one = _sections(tmp_path, monkeypatch, opening=sections, one=sections, two=sections)

    assert "Setup" in one and "Tips" in one


@pytest.mark.parametrize("wrap", ["<main>{}</main>", "<div>{}</div>"])
def test_a_section_pages_list_stays_though_every_sidebar_holds_it(tmp_path, monkeypatch, wrap):
    part = (
        f'<ul><li><a href="{_SEED}low/">Low</a></li><li><a href="{_SEED}high/">High</a></li></ul>'
    )
    entries = (
        f'<li><a href="{_SEED}osc/">Osc</a></li><li><a href="{_SEED}parts/">Parts</a>{part}</li>'
    )
    sidebar = f"<div><ul>{entries}</ul></div>"

    def page(title, *, inside=""):
        return f"<body>{sidebar}{wrap.format(f'<h1>{title}</h1><p>{_PROSE}</p>{inside}')}</body>"

    _serve(
        monkeypatch,
        {
            _SEED: page("Manual", inside=sidebar),
            f"{_SEED}osc/": page("Osc"),
            f"{_SEED}parts/": page("Parts", inside=f"<p>In this section:</p>{part}"),
            f"{_SEED}low/": page("Low pass"),
            f"{_SEED}high/": page("High pass"),
        },
    )

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    sections = re.split(r"<!-- source: \S+ -->", _staged(acq, tmp_path)[0])[1:]
    assert [s.count(">High</a>") for s in sections] == [1, 0, 1, 0, 0]


def test_a_list_the_opening_page_and_another_chapter_have_goes(tmp_path, monkeypatch):
    seed, one = _sections(tmp_path, monkeypatch, opening=_said(_LISTED), one=_LISTED, two=_LISTED)

    assert "Delay taps" in seed and "Delay" not in one


@pytest.mark.parametrize(
    ("opening", "two"),
    [
        ("<p>Delay</p>", _LISTED),
        (f"<nav>{_said(_LISTED)}</nav>", _LISTED),
        (_said(_LISTED), ""),
        (_said(_LISTED), _LISTED.replace("#tips", "#")),
    ],
    ids=[
        "words the seed lacks",
        "words the seed is staged without",
        "on no other chapter",
        "other links on the other chapter",
    ],
)
def test_a_chapters_own_list_of_listed_links_stays(tmp_path, monkeypatch, opening, two):
    _seed, one = _sections(tmp_path, monkeypatch, opening=opening, one=_LISTED, two=two)

    assert "Delay taps" in one


def _beside_contents(label, entries, chapter):
    """A page whose one block holds the labelled contents list and the chapter."""
    items = "".join(f"<li>{e}</li>" for e in entries)
    contents = f"<div><b>{label}</b><ul>{items}</ul></div>"
    return f"<html><body><main><div>{contents}<div>{chapter}</div></div></main></body></html>"


def test_a_chapter_far_shorter_than_the_contents_list_beside_it_stays(tmp_path, monkeypatch):
    """The list is laid out over more lines than on the opening page."""
    entries = [f'<a href="/manual/c{i}/">Chapter {i} of the manual</a>' for i in range(40)]
    spread = [f"\n{e}\n" for e in entries]
    _serve(
        monkeypatch,
        {
            _SEED: _beside_contents("What is inside", entries, "<p>Start here</p>"),
            f"{_SEED}c0/": _beside_contents(
                "What is\n  inside", spread, "<h1>Intro</h1><p>Press play.</p>"
            ),
            f"{_SEED}c1/": _beside_contents("What is inside", entries, "<p>Press stop.</p>"),
        },
    )
    monkeypatch.setenv("PAGESPRING_MAX_PAGES", "3")

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert (acq.pages, acq.lost) == (3, 0)
    chapter = re.split(r"<!-- source: \S+ -->", _staged(acq, tmp_path)[0])[2]
    assert parse_html(chapter).get_text(" ", strip=True) == "Intro Press play."


@pytest.mark.parametrize("beside", ["<p>Welcome.</p>", '<img src="/flow.png">'])
def test_a_short_chapter_the_opening_page_quotes_is_still_a_chapter(tmp_path, monkeypatch, beside):
    entries = [f'<a href="/manual/c{i}/">Chapter {i} of the manual</a>' for i in range(40)]
    quoted = f"<h1>Chapter 0 of the manual</h1>{beside}"
    _serve(
        monkeypatch,
        {
            _SEED: _beside_contents("What is inside", entries, f"{quoted}<p>Start here.</p>"),
            f"{_SEED}c0/": _beside_contents("What is inside", entries, quoted),
            f"{_SEED}c1/": _beside_contents("What is inside", entries, "<p>Press stop.</p>"),
        },
    )
    monkeypatch.setenv("PAGESPRING_MAX_PAGES", "3")

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert (acq.pages, acq.lost) == (3, 0)
    chapter = re.split(r"<!-- source: \S+ -->", _staged(acq, tmp_path)[0])[2]
    assert "Chapter 0 of the manual</h1>" in chapter and "Chapter 1 of" not in chapter
    assert "Welcome." in chapter or "flow.png" in chapter


def test_chapters_shorter_than_the_contents_list_are_progress(tmp_path, monkeypatch):
    """Judged with the list on them, they all extract to it and the crawl looks stalled."""
    contents = "".join(
        f'<li><a href="/manual/c{i}/">A chapter of the manual</a></li>' for i in range(6)
    )
    shell = f"<html><body><div><ul>{contents}</ul></div><div><p>%s</p></div></body></html>"
    _serve(
        monkeypatch,
        {_SEED: shell % "Contents"}
        | {
            f"{_SEED}c{i}/": shell % f"Chapter {i} is short, and this is all of it"
            for i in range(6)
        },
    )
    clock = {"t": 0.0}
    monkeypatch.setattr(_sitemap.time, "monotonic", lambda: clock["t"])
    minute = cfg.CRAWL_STALL_AFTER_S / 3
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: clock.update(t=clock["t"] + minute))

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert (acq.pages, acq.lost, acq.truncated) == (7, 0, False)
    assert "Chapter 5 is short" in _staged(acq, tmp_path)[0]


def test_a_long_list_of_unclosed_items_is_read_once_per_block(monkeypatch):
    """Each item nests in the one before, so a link is inside as many blocks as there are items."""
    items = "".join(f'<li><a href="/manual/c{i}/">Entry number {i}</a>\n' for i in range(200))
    paths = ["", "c0/", "c1/"]
    pages = [(_SEED + p, f"<main><ul>{items}</ul><p>{p} {_PROSE}</p></main>") for p in paths]
    measured: list[str] = []
    ink = chapter_crawl._ink
    monkeypatch.setattr(chapter_crawl, "_ink", lambda text: measured.append(text) or ink(text))

    extract = _extractor(pages)
    staged = [extract(html, url) or "" for url, html in pages]

    assert ["Entry number 199" in s for s in staged] == [True, False, False]
    assert all("Turn the dial" in s for s in staged)
    assert len(measured) < 200 * 50  # 200 * 100 for one reading of a page link by link


def test_a_contents_list_outside_the_main_content_is_not_searched(monkeypatch):
    items = "".join(f'<li><a href="/manual/c{i}/">Entry number {i}</a>\n' for i in range(200))
    paths = ["", "c0/", "c1/"]
    pages = [(_SEED + p, f"<div><ul>{items}</ul></div><main><p>{_PROSE}</p></main>") for p in paths]
    measured: list[str] = []
    ink = chapter_crawl._ink
    monkeypatch.setattr(chapter_crawl, "_ink", lambda text: measured.append(text) or ink(text))

    extract = _extractor(pages)

    assert all("Turn the dial" in (extract(html, url) or "") for url, html in pages)
    assert measured == []


def test_a_stalled_crawl_is_marked_truncated(tmp_path, monkeypatch):
    pages = {_SEED: _page("Manual", *(f"{i}/" for i in range(5)))}
    _serve(monkeypatch, pages | {f"{_SEED}{i}/": _page("One and the same") for i in range(5)})
    clock = {"t": 0.0}
    monkeypatch.setattr(_sitemap.time, "monotonic", lambda: clock["t"])
    wait = cfg.CRAWL_STALL_AFTER_S / 2
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: clock.update(t=clock["t"] + wait))

    acq = ChapterCrawlPattern().acquire(_SEED, tmp_path)

    assert (acq.pages, acq.truncated) == (2, True)


def test_manuals_beside_each_other_get_slugs_of_their_own(tmp_path, monkeypatch):
    _serve(monkeypatch, {f"{_H}/docs/{m}": _page(m, "a", "b", "shared") for m in "ab"})

    slugs = [ChapterCrawlPattern().acquire(f"{_H}/docs/{m}", tmp_path / m).slug for m in ("a", "b")]

    assert slugs == ["vendor-docs-a", "vendor-docs-b"]


def test_a_replay_drops_the_repeated_contents_too(tmp_path, monkeypatch):
    pages = {
        _SEED: _with_contents("Manual", _PROSE),
        f"{_SEED}one/": _with_contents("One", _PROSE, up="../"),
        f"{_SEED}two/": _with_contents("Two", _PROSE, up="../"),
    }
    _serve(monkeypatch, pages)
    orchestrate.run_ingest(_SEED, pattern_name="chapter_crawl", keep_raw=True)
    staged = tmp_path / "incoming/vendor-manual/vendor-manual.html"
    first = staged.read_bytes()

    assert first.count(b"Entry one/<") == 1
    assert renormalize.run_renormalize("vendor-manual")["changed"] is False
    assert staged.read_bytes() == first


_SEEDS = ["/", "/manual/", "/a/manual/", "/a/manual", "/manual", "/a/index.html", "/a/b/c.html"]
_PAGES = ["x", "x/", "y", "sub/x/", "x-y/", "z.html", "v1.2/", "X/"]


def _segments(path: str) -> list[str]:
    clean = normpath("/" + path.lstrip("/"))
    return [s for s in clean.split("/") if s]


def _expected(final: str, targets: list[str]) -> list[str]:
    """The scope rule over parsed paths, with none of the pattern's own helpers."""
    seed = urlsplit(final)
    folder = _segments(seed.path if seed.path.endswith("/") else dirname(seed.path))
    seen, out = {tuple(_segments(seed.path))}, []
    for target in targets:
        path = tuple(_segments(urlsplit(target).path))
        same_host = urlsplit(target).netloc.lower() == seed.netloc
        if same_host and list(path[: len(folder)]) == folder and path not in seen:
            seen.add(path)
            out.append(target)
    return out


def test_generated_seeds_yield_the_pages_under_their_folder_in_order():
    """Each link is written from the page it names, in one of the forms a page may use."""
    kinds: Counter[str] = Counter()
    for n in range(4000):
        r = random.Random(n)
        final = _H + r.choice(_SEEDS)
        folder = final if final.endswith("/") else final.rsplit("/", 1)[0] + "/"
        targets, hrefs = [], []
        for _ in range(r.randint(1, 8)):
            where = r.choice(["in", "in", "in", "site", "host"])
            page = r.choice(_PAGES)
            base = {"in": folder, "site": f"{_H}/{r.choice(['', 'a/', 'other/', 'man/'])}"}
            target = base.get(where, "https://other.example/a/manual/") + page
            path = urlsplit(target).path
            forms = [target, target.split(":", 1)[1], f"  {target}\n"]
            if where != "host":
                forms += [path, path.replace("/", "/./", 1), target.replace("vendor", "VENDOR")]
            if where == "in":
                forms += [page, f"./{page}", f"nowhere/../{page}"]
            targets.append(target)
            hrefs.append(r.choice(forms) + r.choice(["", "", "#part", "?q=1", "?q=1#part"]))
            kinds[where] += 1
        expected = _expected(final, targets)
        got = [
            u.replace("VENDOR", "vendor").replace("/./", "/")
            for u in chapters(_page("M", *hrefs), final)
        ]

        assert got == expected, (final, hrefs)
        kinds["none" if not expected else "some"] += 1
    assert min(kinds.values()) > 100, kinds
