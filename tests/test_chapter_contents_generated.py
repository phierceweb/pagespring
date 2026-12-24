"""The repeated contents list on generated manuals whose blocks are known by construction: every word
taken from a chapter is in the staged seed, and every other word is staged in order."""

from __future__ import annotations

import random
import re
from collections import Counter

from pagespring.patterns.chapter_crawl import _extractor

_SEED = "https://vendor.example/manual/"
_WORD_RE = re.compile(r"w\d+x*")


class _Words:
    """Words no other block uses, padded to a given length so a block's link share is exact."""

    def __init__(self) -> None:
        self.n = 0

    def __call__(self, ink: int = 6) -> str:
        self.n += 1
        return f"w{self.n}".ljust(ink, "x")


def _href(target: str, r: random.Random) -> str:
    """``target``, a path under the manual, as a chapter page may write it."""
    return r.choice([f"../{target}", f"/manual/{target}", f"{_SEED}{target}", f" ../{target} "])


def _item(link: str, text: str, beside: str = "") -> str:
    return f'<li><a href="{link}">{text}</a>{beside}</li>'


class _Seed:
    """What the opening page says beyond its list, and what its chapters repeat of it."""

    def __init__(self, listed: list[str], word: _Words) -> None:
        self.entries = {t: word(30) for t in listed}
        self.notes = {t: word(10) for t in listed}
        self.label = word(5)
        self.texts: list[str] = []

    def says(self, text: str) -> str:
        self.texts.append(text)
        return text

    def page(self) -> str:
        items = "".join(_item(t, e) for t, e in self.entries.items())
        said = [self.label, *self.notes.values(), *self.texts]
        return f"<main><ul>{items}</ul>{''.join(f'<p>{chr(10)}{s} </p>' for s in said)}</main>"


def _served(url: str, body: str) -> str:
    """``body`` as the site serves it at ``url``, which the head names."""
    return f'<html><head><meta property="og:url" content="{url}"></head><body>{body}</body></html>'


def _kept_block(kind: str, word: _Words, seed: _Seed, r: random.Random) -> str:
    """A block of the chapter's own, or one the seed or the other chapters lack."""
    listed = list(seed.entries)
    links = [_href(t, r) for t in r.choices(listed, k=r.randint(2, 6))]
    if kind == "prose":
        return "<p>" + " ".join(word() for _ in range(r.randint(60, 120))) + "</p>"
    if kind == "callout":
        anchors = " ".join(f'<a href="{x}">{word()}</a> {word(9)}' for x in links)
        return f"<aside><p>{anchors}</p></aside>"
    if kind == "one link":
        return f"<ul>{_item(links[0], seed.says(word()))}</ul>"
    if kind == "just short":  # 89 parts link text in 100
        items = [_item(x, seed.says(word(89)), " " + seed.says(word(11))) for x in links]
        return f"<ul>{''.join(items)}</ul>"
    if kind == "own notes":  # 90 parts in 100, beside text the seed lacks
        items = [_item(x, seed.says(word(90)), " " + word(10)) for x in links]
        return f"<ul>{''.join(items)}</ul>"
    if kind == "own words":  # the seed's links under names the seed lacks
        return "<ul>" + "".join(_item(x, word()) for x in links) + "</ul>"
    if kind == "short chapter":
        text = [word() for _ in range(r.randint(1, 6))]
        if r.random() < 0.3:  # the seed has the words, but only inside a longer text
            seed.says(f"{' '.join(text)} and more")
        return f"<div><h1>{text[0]}</h1><p>{' '.join(text[1:])}</p></div>"
    stray = "../elsewhere/" if kind == "stray page" else f"../{listed[0].split('#')[0]}#unlisted"
    items = [_item(x, seed.says(word())) for x in links]
    items.insert(r.randrange(len(items) + 1), _item(stray, seed.says(word())))
    # Each entry in a list of its own would leave the listed ones to be judged alone.
    return f"<ul>{''.join(items)}</ul>"


def _contents(targets: list[str], seed: _Seed, r: random.Random, layout: int) -> str:
    """A list the seed has, at 90% link text or more: flat, nested, or under a label. One ``layout``
    is one block; its links are written as ``r`` has it."""
    shape = random.Random(layout)
    noted = shape.random() < 0.3 and len(targets) > 2
    items = [_item(_href(t, r), seed.entries[t]) for t in targets]
    if noted:
        items[0] = _item(
            _href(targets[0], r), seed.entries[targets[0]], " " + seed.notes[targets[0]]
        )
    half = shape.randrange(1, len(items))
    flat = f"<ul>{''.join(items)}</ul>"
    nested = f"<ul>{''.join(items[:half])}<li><ul>{''.join(items[half:])}</ul></li></ul>"
    labelled = f"<div><b>{seed.label}</b>{flat}</div>"
    return shape.choice([flat, nested] if noted else [flat, nested, labelled])


_KEPT = [
    "prose",
    "callout",
    "one link",
    "just short",
    "own notes",
    "own words",
    "short chapter",
    "stray page",
    "stray anchor",
]


def test_generated_chapters_lose_the_contents_list_and_nothing_else():
    seen: Counter[str] = Counter()
    for n in range(600):
        r = random.Random(n)
        word = _Words()
        listed = [f"c{i}/{a}" for i in range(r.randint(3, 5)) for a in ("", "#a", "#b")]
        seed = _Seed(listed, word)
        shared = r.sample(listed, r.randint(2, len(listed)))
        # On one chapter alone, a list of the seed's own entries is that chapter's.
        alone = r.sample(listed, r.randint(2, len(listed)))
        own_list = r.random() < 0.5 and set(alone) != set(shared)
        carried = r.random() < 0.8
        kinds = [r.choices(_KEPT, k=r.randint(0, 4)) for _ in range(3)]
        near = r.choice(_KEPT)  # on every chapter, so that being there is not what keeps it
        common = _kept_block(near, word, seed, r)
        pages, expected = [], []
        for c, chosen in enumerate(kinds):
            blocks = [(True, common), *((True, _kept_block(k, word, seed, r)) for k in chosen)]
            if c == 0 and own_list:
                blocks.append((True, _contents(alone, seed, r, -n)))
            if carried:
                blocks.append((False, _contents(shared, seed, r, n)))
            r.shuffle(blocks)
            # In the list's own wrapper, or after it; far shorter than the list, or far longer.
            length = r.choice([1, 4, 400])
            blocks.append((True, f"<p>{' '.join(word() for _ in range(length))}</p>"))
            pages.append(f"<html><body><main>{''.join(b for _, b in blocks)}</main></body></html>")
            expected.append([w for kept, b in blocks if kept for w in _WORD_RE.findall(b)])

        opening = _served(_SEED, seed.page())
        manual = [(_SEED, opening), *((f"{_SEED}c{c}/", p) for c, p in enumerate(pages))]
        second = r.choice([f"{_SEED}?page=intro", f"{_SEED}index.html"])
        crawled = list(manual)
        if again := r.random() < 0.5:
            crawled.insert(r.randint(1, 4), (second, _served(second, seed.page())))
        extract = _extractor(crawled)

        staged = _WORD_RE.findall(extract(opening, _SEED) or "")
        for (url, page), words in zip(manual[1:], expected, strict=True):
            out = _WORD_RE.findall(extract(page, url) or "")
            assert out == words, (n, url, page)
            assert Counter(_WORD_RE.findall(page)) - Counter(out) <= Counter(staged), (n, url)
        assert extract(_served(second, seed.page()), second) == extract(opening, _SEED), n
        more = word()
        longer = _served(second, f"{seed.page()}<p>{more}</p>".replace("</main><p>", "<p>"))
        assert more in (extract(longer, second) or ""), n
        seen["the opening page twice"] += again
        seen.update(k for chosen in kinds for k in chosen)
        seen[f"{near} on every chapter"] += 1
        seen["own list"] += own_list
        seen["carried"] += carried
        seen["none"] += not carried
    assert min(seen.values()) > 40, seen


_ROWS = {
    "list": ("<ul>", "<li>{} {}</li>", "</ul>"),
    "unclosed list": ("<ul>", "<li>{} {}", "</ul>"),
    "definitions": ("<dl>", "<dt>{}</dt><dd>{}</dd>", "</dl>"),
    "table": ("<table>", "<tr><td>{}</td><td>{}</td></tr>", "</table>"),
    "divs": ("<div>", "<div>{} {}</div>", "</div>"),
    "paragraphs": ("<div>", "<p>{} {}</p>", "</div>"),
    "lines": ("<p>", "{} {}<br>", "</p>"),
}


def test_generated_chapters_outlast_a_longer_contents_list_beside_them():
    """With no ``<main>``, the list and its section numbers can outweigh the chapter's text."""
    seen: Counter[str] = Counter()
    for n in range(350):
        r = random.Random(n)
        word = _Words()
        layout = r.choice(list(_ROWS))
        opener, row, closer = _ROWS[layout]
        number = r.choice(["", "3.", "3.2"])
        entries = [word(30) for _ in range(r.randint(3, 150))]
        links = [f'<a href="/manual/c{i}/">{e}</a>' for i, e in enumerate(entries)]
        around = r.random() < 0.3 and len(links) > 5  # some above the chapter, the rest below
        cut = 3 if around else len(links)
        wrap = "<div>{}</div>" if r.random() < 0.5 else "{}"
        contents, rest = (
            wrap.format(opener + "".join(row.format(number, a) for a in part) + closer)
            for part in (links[:cut], links[cut:])
        )
        manual, expected = [], []
        for path in ("", "c0/", "c1/", "c2/"):
            text = " ".join(word() for _ in range(r.choice([1, 4, 20, 400])))
            chapter = f"<h1>{word()}</h1><p>{text}</p>"
            expected.append(_WORD_RE.findall(chapter))
            if r.random() < 0.7:  # else in the list's own wrapper
                chapter = f"<div>{chapter}</div>"
            if around:
                body = contents + chapter + rest
            else:
                body = contents + chapter if r.random() < 0.7 else chapter + contents
            manual.append((_SEED + path, f"<html><body><div>{body}</div></body></html>"))

        extract = _extractor(manual)

        opening = "with" if entries[0] in (extract(manual[0][1], _SEED) or "") else "without"
        listing = 0
        for (url, page), words in list(zip(manual, expected, strict=True))[1:]:
            out = _WORD_RE.findall(extract(page, url) or "")
            assert [w for w in out if w not in entries] == words, (n, layout, url)
            listing += entries[0] in out
        # Two chapters staged with the list would both have lost it to the opening page.
        assert listing <= 1 or opening == "without", (n, layout)
        seen[layout] += 1
        seen[f"number {number!r}"] += 1
        seen["a list on each side"] += around
        seen[f"opening page {opening} its list"] += 1
    assert min(seen.values()) > 25, seen


def test_the_seed_page_keeps_its_own_list():
    page = "<main>\n<ul><li><a href='a/'>A</a></li><li><a href='b/'>B</a></li></ul>\n</main>"
    chapters = [(f"{_SEED}{c}/", page.replace("href='", "href='../")) for c in "ab"]
    extract = _extractor([(_SEED, page), *chapters])

    assert "A</a>" in (extract(page, _SEED) or "")
    assert extract(chapters[0][1], chapters[0][0]) is None
