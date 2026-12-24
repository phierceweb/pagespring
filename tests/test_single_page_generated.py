"""Generated answers to ``ingest --page``: a page of text is staged whole and every command reads it;
anything else is refused with nothing staged."""

from __future__ import annotations

import html
import json
import random
import re
from collections import Counter
from collections.abc import Callable
from itertools import pairwise
from urllib.parse import urljoin

import pytest
from pw_core.fetch import Body
from pw_foundation.exceptions import InvalidInputError

from pagespring import audit, http, manifest, orchestrate, refresh, renormalize

_WORD_RE = re.compile(r"w\d+w")
_SITE = 10**6  # the site's own words are numbered from here
_HOME = f"w{_SITE}w"  # in the one line of the site's that nothing marks as such
# The path served, and what it adds to the slug: a file name and a query say nothing.
_PATHS = {
    "/": "",
    "/manuals/synth/": "-manuals-synth",
    "/manuals/synth": "-manuals-synth",
    "/manuals/synth/index.html": "-manuals-synth",
    "/manuals/synth/?v=2": "-manuals-synth",
    "/Synth_2/manual.php?page=intro": "-synth-2",
}
_HOSTS = {"vendor.example": "vendor", "www.vendor.example": "vendor", "docs.synth.example": "synth"}
_TITLES = {
    None: None,
    "<title> </title>": None,
    "<title>Synth\n  Manual</title>": "Synth Manual",
    "<title>Tips &amp; Tricks</title>": "Tips & Tricks",
}
_CHROME = [
    "<nav><a href='/'>{}</a></nav>",
    "<footer><p>{}</p></footer>",
    "<script>var a = '{}'</script>",
    "<style>.{} {{ color: red }}</style>",
    "<form role='search'>{}<input type='hidden' name='token' value='{}'></form>",
    "<template><p>{}</p></template>",
]


class _Words:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"w{self.n}w"


def _block(word: _Words, r: random.Random) -> str:
    said = " ".join(word() for _ in range(r.randint(1, 30)))
    row = f"<tr><td>{word()}</td><td>{word()}</td></tr>"
    return r.choice(
        [
            f"<p>{said}</p>",
            f"<h2>{word()}</h2>\r\n<p>{said} na\u00efve</p>",
            f"<ul><li>{word()}</li><li>{said}</li></ul>",
            f"<table>{row}{row}</table>",
            f"<pre>{word()}\r\n  {word()}</pre>",
            f"<p>{said} <a href='part2.html'>{word()}</a></p>",
            f"<p>{said}</p><img src='img/{r.randint(1, 9)}.png' alt=''>",
        ]
    )


def _laid_out(blocks: list[str], r: random.Random) -> tuple[str, int]:
    """``blocks`` shared among one to four elements at any depth, or none, and how many."""
    parts = r.randint(1, 4)
    cuts = [0, *sorted(r.choices(range(len(blocks) + 1), k=parts - 1)), len(blocks)]
    text = ""
    for start, end in pairwise(cuts):
        tag, depth = r.choice(["div", "section"]), r.randint(0, 3)
        text += f"<{tag}>" * depth + "".join(blocks[start:end]) + f"</{tag}>" * depth
    return text, parts


def _page(r: random.Random, head: str) -> tuple[str, list[str], str, int]:
    """A page of text among the site's own, the text's words in order, the tag that marks the text and
    how many parts it is in."""
    word, site = _Words(), iter(range(_SITE + 1, 10 * _SITE))
    text, parts = _laid_out([_block(word, r) for _ in range(r.randint(1, 12))], r)
    said = _WORD_RE.findall(text)
    around = ["", ""]
    for _ in range(r.randint(0, 5)):
        around[r.randrange(2)] += r.choice(_CHROME).replace("{}", f"w{next(site)}w")
    if r.random() < 0.3:
        around[r.randrange(2)] += f"<div><a href='/'>Home</a> {_HOME}</div>"
    opener, closer = r.choice(
        [
            ("<main>", "</main>"),
            ("<div role='main'>", "</div>"),
            ("<article>", "</article>"),
            ("<div>", "</div>"),
            ("", ""),
        ]
    )
    body = f"{around[0]}{opener}{text}{closer}{around[1]}"
    page = f"<!DOCTYPE html><html><head>{head}</head><body>{body}</body></html>"
    return page, said, opener, parts


_WORDS = "Two oscillators feed the mixer. " * 30
_NOT_A_PAGE: dict[str, bytes] = {
    "pdf": b"%PDF-1.7\n1 0 obj <</Type /Catalog>> endobj\n" + _WORDS.encode() + b"\n%%EOF",
    "png": b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 20,
    "json": json.dumps({"info": {"title": "API"}, "paths": {"/a": {"summary": _WORDS}}}).encode(),
    "text": _WORDS.encode(),
    "markdown": f"# Synth\n\n{_WORDS}\n".encode(),
    "script": f"var a = '{_WORDS}'; function b() {{ return a }}".encode(),
    "nothing": b"",
    "spaces": b" \n" * 40,
    "script shell": b"<html><body><div id='app'></div><script>render()</script></body></html>",
    "noscript": b"<html><body><noscript>Turn on JavaScript.</noscript></body></html>",
    "menus alone": f"<html><body><nav><p>{_WORDS}</p></nav></body></html>".encode(),
    "empty main": b"<html><body><main> <p></p>\n</main></body></html>",
}


@pytest.fixture
def _serve(tmp_path, monkeypatch) -> Callable[[str, str, bytes, str | None], None]:
    monkeypatch.setattr(orchestrate.cfg, "INCOMING_DIR", str(tmp_path / "incoming"))
    monkeypatch.setattr(http, "fetch_text", lambda *a, **k: pytest.fail("a second fetch"))

    def serve(asked: str, final: str, data: bytes, charset: str | None) -> None:
        def fetch_body(url: str, **_: object) -> Body:
            assert url == asked
            return Body(final, data, charset, {"etag": None, "last_modified": None})

        monkeypatch.setattr(http, "fetch_body", fetch_body)

    return serve


@pytest.mark.real_fetch_body
def test_generated_pages_are_staged_whole_and_read_by_every_command(tmp_path, _serve):
    seen: Counter[str] = Counter()
    for n in range(400):
        r = random.Random(n)
        head = r.choice(list(_TITLES))
        page, words, mark, parts = _page(r, head or "")
        host, path = r.choice(list(_HOSTS)), r.choice(list(_PATHS))
        final = f"https://{host}{path}"
        asked = r.choice([final, "https://old.example/manual/"])
        charset, encoding = r.choice([("utf-8", "utf-8"), (None, "utf-8"), ("latin-1", "latin-1")])
        _serve(asked, final, page.encode(encoding), charset)

        res = orchestrate.run_ingest(asked, pattern_name="single_page", keep_raw=True, replace=True)

        slug = _HOSTS[host] + _PATHS[path]
        assert (res["slug"], res["pages"], res["changed"]) == (slug, 1, True), (n, final)
        folder = tmp_path / "incoming" / slug
        staged = (folder / f"{slug}.html").read_text(encoding="utf-8")
        got = _WORD_RE.findall(staged)
        if mark in ("<div>", ""):  # nothing tells that line from the page's own text
            got = [w for w in got if w != _HOME]
        assert got == words, (n, page)
        assert staged.count("na\u00efve") == page.count("na\u00efve"), n
        assert f"<!-- source: {final} -->" in staged and "\r" not in staged, n
        for ref in re.findall(r'(?:href|src)="([^"]*)"', staged):
            own = (urljoin(final, "part2.html"), urljoin(final, f"img/{ref[-5]}.png"))
            assert ref in own or (mark in ("<div>", "") and ref == f"https://{host}/"), n
        m, title = manifest.read_manifest(folder), _TITLES[head]
        assert (m["title"], m["source_url"], m["single_document"]) == (title, asked, True), n
        assert f"<title>{html.escape(title or slug)}</title>" in staged, n
        assert (m["pages"], m["lost"], m["truncated"]) == (1, 0, False), n

        assert refresh.refresh_slug(slug)["status"] == "unchanged", n
        assert renormalize.run_renormalize(slug)["changed"] is False, n
        assert [f for f in audit.audit_slug(slug) if f["severity"] == "error"] == [], n
        seen.update(
            [
                *(f"path {path}", f"title {head}", f"charset {charset}", f"moved {asked != final}"),
                *(f"mark {mark}", f"parts {parts}"),
            ]
        )
    assert min(seen.values()) > 40, seen


@pytest.mark.real_fetch_body
@pytest.mark.parametrize("kind", _NOT_A_PAGE)
@pytest.mark.parametrize("charset", [None, "utf-8", "latin-1"])
def test_an_answer_that_is_no_page_of_text_is_refused_with_nothing_staged(
    tmp_path, _serve, kind, charset
):
    url = "https://vendor.example/manuals/synth/"
    _serve(url, url, _NOT_A_PAGE[kind], charset)

    with pytest.raises(InvalidInputError, match="--page"):
        orchestrate.run_ingest(url, pattern_name="single_page")

    assert not (tmp_path / "incoming").exists()
