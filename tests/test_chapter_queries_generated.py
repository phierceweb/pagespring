"""Which pages an opening page's links name by query, and which links refuse the manual, on
generated pages whose answer is known from how they were made."""

from __future__ import annotations

import random
import re
from collections import Counter
from dataclasses import dataclass, field, replace
from urllib.parse import quote, quote_plus, urlsplit

from pw_core.fetch import Body
from pw_foundation.exceptions import InvalidInputError

from pagespring.patterns.chapter_crawl import _chapters

_H = "https://vendor.example"
_ENCODINGS = {
    "utf-8": ["é", "あ", "Α", "🎛"],
    "latin-1": ["é", "ü", "ÿ"],
    "shift_jis": ["あ", "序章", "表"],
    "iso-2022-jp": ["ィ", "う", "Α", "あい"],
}
_TRIMMED = list(" \t\n\r\x0b\x0c\x1c\x1d\x1e\x1f")
_ODD = {
    "a letter": [],  # from ``_ENCODINGS``
    "a control": list("\x01\x08\x0e\x1b\x7f"),
    "unicode whitespace": list("\xa0\x85\u2003\u3000"),
    "a replacement character": ["\ufffd"],
}
_FINALS: list[tuple[str, bytes | None]] = [
    ("/man/", None),
    ("/man/", None),
    ("/man/?page=intro", b"intro"),
    ("/man/?page=pr%E9face", b"pr\xe9face"),
    ("/man/?page=a+b", b"a b"),
    ("/man/?v=2", None),
    ("/man/m.php", None),
    ("/man/m.php?page=intro", b"intro"),
]
# Each row holds names that some wrong reading takes for one, or for none.
_NAMES: list[list[bytes]] = [
    [b"intro", b"setup", b"Setup", b"a b", b"", b"x&y", b"1"],
    [b"pr\xe9face", b"pr\xe8face", "pr\xe9face".encode(), "pr\ufffdface".encode()],
    [b"\xe9", b"\xe9\xe8", b"\\xe9", b"intro"],
    [b"intro", b" intro", b"intro ", b"x;y", b"x;z", b"x", b"10", b"12"],
    ["あ".encode("shift_jis"), "あ".encode(), "表".encode("shift_jis")],
]
_VIEWS = ["do=edit", "do=index", "lang=en", "lang=de", "print=true", "ch=1", "Page=2", ""]


@dataclass
class Piece:
    """Some text of a link, written by its characters or as an entity."""

    text: str
    entity: bool = False


@dataclass
class Link:
    """A link as made: what it says, where it leads, and what it is there."""

    pieces: list[Piece]
    what: str
    address: str = ""  # without its query; "" for a link the crawl leaves out
    query: str = ""
    name: bytes | None = None
    odd: str | None = None  # what keeps a link that writes a query from being plain
    trimmed: str | None = None
    raw_letter: bool = False


@dataclass
class Opening:
    """A generated opening page, its links in order, and what they come to."""

    body: Body
    own: bytes | None
    links: list[Link]
    declared: bool
    encoding: str
    kinds: list[str] = field(default_factory=list)

    @property
    def beside(self) -> list[Link]:
        return [link for link in self.links if link.what == "another page"]

    @property
    def unread(self) -> list[Link]:
        return [link for link in self.links if link.odd and link.address]

    def shown(self, link: Link) -> str:
        """The attribute's text, as a reader of this page's bytes has it."""
        if self.declared or self.encoding == "utf-8":
            return "".join(p.text for p in link.pieces)
        return "".join(
            p.text if p.entity else p.text.encode(self.encoding).decode("utf-8", "replace")
            for p in link.pieces
        )


def _spelled(name: bytes, r: random.Random) -> str:
    """``name`` in printable ASCII, in one of the ways a link may write it."""
    text = r.choice([quote, quote_plus])(name, safe=r.choice(["", ";\\[]'"]))
    if r.random() < 0.3:
        text = re.sub("%..", lambda m: m[0].lower(), text)
    if text[:1].isalpha() and r.random() < 0.15:
        text = f"%{ord(text[0]):02X}{text[1:]}"
    return text


def _named(name: bytes, r: random.Random) -> str:
    value = _spelled(name, r)
    if not value and r.random() < 0.3:
        return "page"
    key = "p%61ge" if r.random() < 0.05 else "page"
    return f"{key}={value}{'&' if r.random() < 0.05 else ''}"


def _forms(path: str, r: random.Random) -> tuple[str, str]:
    """``path``, a page or folder under ``/man/``, as a link may write it, and the address it is."""
    if r.random() < 0.2:
        path = path.rstrip("/") if path.endswith("/") else f"{path}/"
    host = "https://VENDOR.example"
    forms = [
        (path, f"{_H}{path}"),
        (f"{_H}{path}", f"{_H}{path}"),
        (f"//vendor.example{path}", f"{_H}{path}"),
        (f"{host}{path}", f"{host}{path}"),
    ]
    if path.startswith("/man/"):
        rel = path.removeprefix("/man/")
        forms += [(f"{dots}{rel}", f"{_H}{path}") for dots in ("./", "../man/", "/man/./")]
    return r.choice(forms)


def _by_query(seed: str, what: str, query: str, r: random.Random) -> Link:
    written, address = ("", _H + seed) if r.random() < 0.5 and query else _forms(seed, r)
    mark = "?" if query else ""
    return Link([Piece(f"{written}{mark}{query}")], what, address, query)


def _odd_piece(kind: str, encoding: str, r: random.Random) -> Piece:
    text = r.choice(_ENCODINGS[encoding] if kind == "a letter" else _ODD[kind])
    if text == "\x1b" and encoding == "iso-2022-jp":  # there it starts a letter
        text = "\x01"
    try:
        text.encode(encoding)
        entity = min(text) >= "\xa0" and r.random() < 0.3
    except UnicodeEncodeError:
        entity = True
    return Piece("\xa0" if entity and text == "\x85" else text, entity)


def _put_in(link: Link, r: random.Random, encoding: str, declared: bool) -> None:
    """Something not plain into ``link``, which writes a query, leaving what it gives as it was."""
    text = link.pieces[0].text
    value = text.index("=", text.index("?")) + 1 if "=" in link.query else len(text)
    places = ["start", "fragment"]
    places += ["inside"] * (value < len(text)) + ["end"] * ("=" in text and text[-1] != "&")
    place = r.choice(places)
    if place == "start":  # any other character before the ``?`` is part of a path
        kind = r.choice(["a control", "unicode whitespace"])
    else:
        kind = r.choice([*_ODD, *["ascii whitespace"] * (place == "inside")])
    if kind == "ascii whitespace":
        piece = Piece(r.choice(" \t\n\r"), r.random() < 0.3)
    elif place == "start" and kind == "a control":
        piece = Piece(r.choice("\x01\x08\x0e"))
    else:
        piece = _odd_piece(kind, encoding, r)
    if place == "start":
        if kind == "unicode whitespace" and not declared:  # a byte no reader knows is a letter
            piece = Piece("\xa0", True)
        link.pieces.insert(0, piece)
    elif place == "inside":
        at = r.randrange(value, len(text))
        link.pieces = [Piece(text[:at]), piece, Piece(text[at:])]
    elif place == "end":
        link.pieces.append(piece)
    else:
        link.pieces += [Piece("#"), piece, Piece("x")]
    link.odd = f"{kind} {place}"
    link.raw_letter = kind == "a letter" and not piece.entity


def _plain_ends(link: Link, r: random.Random) -> None:
    """A fragment and ASCII whitespace at the ends, neither of which is the address."""
    if not link.odd or "fragment" not in link.odd:
        link.pieces.append(Piece(r.choice(["", "", "", "#part", "#a?b"])))
    for at in (len(link.pieces), 0):
        if r.random() < 0.15:
            link.pieces.insert(at, Piece(r.choice(_TRIMMED)))
            link.trimmed = "ascii"


def _others(seed: str, encoding: str, declared: bool, r: random.Random) -> list[Link]:
    """Links that name no chapter by query: some lead to another page, most are left out."""
    made: list[Link] = []
    letter = r.choice(_ENCODINGS[encoding])
    kept_as_letters = declared or encoding != "iso-2022-jp"
    if r.random() < 0.25:
        for path in r.sample(["/man/a", "/man/b.php", "/man/sub/c/", "/man/é/"], r.choice([1, 2])):
            if path == "/man/é/":
                piece = Piece(letter, not kept_as_letters)
                link = Link([Piece("/man/"), piece, Piece("/")], "another page", f"{_H}/man/")
            else:
                written, address = _forms(path, r)
                link = Link([Piece(written)], "another page", address)
            if r.random() < 0.3:
                link.pieces += [Piece("?page="), Piece(letter)]
            elif r.random() < 0.3:
                link.pieces.append(Piece(r.choice("\xa0\u3000"), True))
                link.trimmed = "unicode"
            made.append(link)
    out = [
        [Piece("guide.pdf"), Piece("\xa0", True)],
        [Piece("guide.pdf?v="), Piece(letter)],
        [Piece("/man/all.ZIP?page=1 2")],
        [Piece("404.html?page="), Piece(letter)],
        [Piece("/other/?page="), Piece(letter)],
        [Piece("https://other.example/man/?page="), Piece(letter)],
        [Piece("//[x/?page="), Piece(letter)],
        [Piece("mailto:a@vendor.example?page="), Piece(letter)],
    ]
    made += [Link(pieces, "left out") for pieces in r.sample(out, r.choice([0, 0, 1, 2]))]
    anchors = [
        [Piece("#"), Piece(letter)],
        [Piece("#Getting Started")],
        [Piece("#what?"), Piece(letter)],
        [Piece("")],
        [Piece(" "), Piece("\xa0", True)],
    ]
    made += [
        Link(pieces, "an anchor", _H + seed) for pieces in r.sample(anchors, r.choice([0, 0, 1, 2]))
    ]
    return made


def opening_page(r: random.Random) -> Opening:
    path, own = r.choice(_FINALS)
    seed = path.partition("?")[0]
    encoding, declared = r.choice([*_ENCODINGS]), r.random() < 0.5
    names = r.sample(row := r.choice(_NAMES), min(len(row), r.choice([0, 1, 2, 3, 4])))
    names += [own] * (own is not None and own not in names and r.random() < 0.3)
    names += [name for name in names if r.random() < 0.3]
    links = [replace(_by_query(seed, "a chapter", _named(name, r), r), name=name) for name in names]
    views = r.sample(_VIEWS, r.choice([0, 0, 1, 2]))
    views += [f"{_named(n, r)}&action=edit" for n in names[:1] if r.random() < 0.2]
    views += [f"page=1&page={_spelled(n, r)}" for n in names[:1] if r.random() < 0.2]
    links += [_by_query(seed, "a view" if view else "bare", view, r) for view in views]
    written = [link for link in links if link.query]
    for link in r.sample(written, min(len(written), r.choice([0, 0, 0, 1, 1, 2]))):
        _put_in(link, r, encoding, declared)
    for link in links:
        _plain_ends(link, r)
    if r.random() < 0.05:
        odd = Link([Piece("?l"), Piece("é", True), Piece("=1")], "a view", _H + seed, "l=1")
        links.append(replace(odd, odd="a letter in a key"))
    links += _others(seed, encoding, declared, r)
    r.shuffle(links)

    data = b"<main>"
    for link in links:
        href = b"".join(
            "".join(f"&#x{ord(c):x};" for c in p.text).encode()
            if p.entity
            else p.text.replace("&", r.choice(["&", "&amp;"])).encode(encoding)
            for p in link.pieces
        )
        data += b'<a href="' + href + b'">x</a>'
    charset = encoding if declared else None
    body = Body(f"{_H}{path}", data, charset, {"etag": None, "last_modified": None})
    page = Opening(body, own, links, declared, encoding)
    page.kinds = _kinds(page, urlsplit(path).query)
    return page


def by_path(page: Opening) -> list[str]:
    """The other pages of the folder that ``page`` links, each once, without queries."""
    found: dict[str, str] = {}
    for link in page.beside:
        address = link.address
        if address == f"{_H}/man/":  # its name is the letter between the slashes
            letters = replace(link, pieces=link.pieces[1:2])
            address += f"{page.shown(letters)}/"
        found.setdefault(address.rstrip("/").lower(), address)
    return list(found.values())


def by_name(page: Opening) -> list[str]:
    """The first address of each name the links give, the opening page's own left out, and the bare
    address once where the opening page is named by query; nothing where they give one name."""
    names = {link.name for link in page.links if link.name is not None}
    if len(names | ({page.own} - {None})) < 2:
        return []
    found: dict[bytes | None, str] = {}
    for link in page.links:
        if link.what == "a chapter" and link.name != page.own:
            found.setdefault(link.name, f"{link.address}?{link.query}")
        elif link.what in ("a view", "bare") and page.own is not None:
            found.setdefault(None, link.address)
    return list(found.values())


def _kinds(page: Opening, seed_query: str) -> list[str]:
    seed = f"seed by {seed_query.partition('=')[0] or 'path'}"
    encoding = f"{page.encoding}, {'declared' if page.declared else 'undeclared'}"
    whats = {link.what for link in page.links}
    if page.beside:
        kinds = ["by path", f"by path, {seed}"]
        kinds += ["by path, an odd query"] * bool(page.unread)
        kinds += [f"by path, a letter in it, {encoding}"] * any(
            link.address == f"{_H}/man/" for link in page.beside
        )
        kinds += ["by path, whitespace last"] * any(x.trimmed == "unicode" for x in page.beside)
        return kinds
    if page.unread:
        kinds = [f"refused, {link.odd}" for link in page.unread]
        kinds += [f"refused, {seed}", f"refused, {encoding}"]
        return kinds + [f"refused, for {page.unread[0].what}"]
    found = by_name(page)
    kinds = [f"read, {min(len(found), 2)} found, {seed}"]
    if found:
        spellings: dict[bytes, set[str]] = {}
        for link in page.links:
            if link.name is not None:
                spellings.setdefault(link.name, set()).add(link.query)
        kinds += [f"read beside {what}" for what in whats - {"a chapter"}]
        kinds += ["read, one name in two spellings"] * (max(map(len, spellings.values())) > 1)
        kinds += ["read, whitespace at the ends"] * any(link.trimmed for link in page.links)
        kinds += ["read, the opening page's own name"] * (page.own in spellings)
        kinds += [f"read, {encoding}"]
    return kinds


def expected(page: Opening) -> list[str] | None:
    """What ``_chapters`` gives, or None where the ingest is to be refused."""
    if page.beside:
        return by_path(page)
    return None if page.unread else by_name(page)


def is_refused_as_written(page: Opening, said: str | None) -> bool:
    """Whether a page to be refused was: by its first link that is not plain, or, where no link
    gives ``page`` alone, as a page that links none."""
    blind = page.encoding == "iso-2022-jp" and not page.declared  # its letters can hold & and "
    named = [link for link in page.links if link.name is not None]
    anchored = page.own is not None and any(link.what == "an anchor" for link in page.links)
    if said is None:
        return not anchored and all(blind and link.raw_letter for link in named)
    first = page.unread[0]
    shown = ascii(page.shown(first)) + ","
    if blind and first.raw_letter:
        shown = shown.partition(r"\x1b")[0]
    return (anchored or bool(named)) and said.startswith(f"{page.body.final_url} links {shown}")


def test_generated_links_give_every_chapter_they_name_or_refuse_the_manual():
    kinds: Counter[str] = Counter()
    for n in range(10_000):
        page = opening_page(random.Random(n))
        kinds.update(page.kinds)
        said = None
        try:
            found = _chapters(page.body.text(), page.body.final_url)
        except InvalidInputError as exc:
            found, said = [], str(exc)

        want = expected(page)

        if want is None:
            assert found == [] and is_refused_as_written(page, said), (n, page, found, said)
        else:
            assert (found, said) == (want, None), (n, page)
    assert min(kinds.values()) > 40, kinds
    assert len(kinds) == 65, sorted(kinds)
