"""_paligo: a topic page names the generator, the portal shell names nothing; ``js/fuzzydata.js``
holds one entry per anchor, deduped to the pages (mocked fetch)."""

import random
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from pw_foundation.exceptions import InvalidInputError

from pagespring import http, raw_io
from pagespring.patterns import _paligo

ROOT = "https://docs.vendor.example/widget5"

_PORTAL = """<html><head><title>Widget 5</title>
<script src="js/html5.fuse.search.js"></script></head>
<body><div class="content-wrapper"><div class="portal-single-publication">
<a href="en/getting-started.html">Getting Started</a>
<a href="en/equalizer.html">Equalizer</a>
</div></div></body></html>"""

_FUZZY = """
indexDict['en'] = [
 {"title":"Getting Started","url":"getting-started.html","body":"..."},
 {"title":"Setup","url":"getting-started.html#setup","body":"..."},
 {"title":"Equalizer","url":"equalizer.html","body":"..."}
];
"""

_TOPIC = """<html><head><meta name="generator" content="Paligo"><title>T</title></head>
<body>
<nav class="site-nav">chrome nav</nav>
<main>
  <article id="search-result-wrapper" class="search-results"></article>
  <article class="topic content-container" id="content-wrapper">
    <h1>Getting Started</h1>
    <p>Insert Widget on a track.</p>
    <img src="../images/ui.png">
  </article>
</main>
<a id="header-navigation-next" href="equalizer.html">Next</a>
</body></html>"""

_TOPIC_NO_CONTENT = """<html><head><meta name="generator" content="Paligo"><title>T</title></head>
<body><main><article id="search-result-wrapper" class="search-results"></article></main>
</body></html>"""


def _fetch(seen=None, *, fuzzy=_FUZZY, fuzzy_ok=True):
    def fetch(url, **kwargs):
        if seen is not None:
            seen.append(url)
        if url.endswith("fuzzydata.js"):
            if not fuzzy_ok:
                raise OSError("404")
            return url, fuzzy
        if url.endswith("/index.html"):
            return url, _PORTAL
        return url, _TOPIC

    return fetch


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)


def test_portal_shell_is_recognised_even_without_a_generator_meta():
    assert _paligo.is_paligo(_PORTAL) is True
    assert _paligo.is_paligo(_TOPIC) is True  # via the generator meta
    assert _paligo.is_paligo("<html><body>plain</body></html>") is False


def test_publication_base_resolves_from_the_portal_link_locale():
    """The locale dir is whatever the portal links into — not hardcoded 'en'."""
    assert _paligo.publication_base(f"{ROOT}/index.html", _PORTAL) == f"{ROOT}/en"


def test_publication_base_from_a_topic_url_is_its_own_directory():
    assert _paligo.publication_base(f"{ROOT}/de/einrichtung.html", _TOPIC) == f"{ROOT}/de"


def test_dedupes_anchor_entries_to_real_pages(tmp_path, monkeypatch):
    """fuzzydata carries one entry per anchor; #setup is the same page as its parent."""
    seen: list[str] = []
    monkeypatch.setattr(http, "fetch_text", _fetch(seen))

    acq = _paligo.acquire(f"{ROOT}/index.html", tmp_path, slug="widget5", title=None)

    assert acq.pages == 2, "3 index entries collapse to 2 pages"
    assert f"{ROOT}/en/getting-started.html" in seen
    assert f"{ROOT}/en/equalizer.html" in seen
    assert seen[1].endswith("/en/js/fuzzydata.js")


def test_takes_the_content_article_not_the_empty_search_shell(tmp_path, monkeypatch):
    """article#search-result-wrapper sits beside the real one and holds no content —
    selecting it silently yields an empty corpus."""
    monkeypatch.setattr(http, "fetch_text", _fetch())

    acq = _paligo.acquire(f"{ROOT}/index.html", tmp_path, slug="widget5", title=None)
    files = raw_io.pages(acq.raw_dir, "*.html")
    assert all(p.suffix == ".gz" for p in files)
    joined = "\n".join(raw_io.read_page(p) for p in files)

    assert "Insert Widget on a track." in joined
    assert "search-result-wrapper" not in joined
    assert "chrome nav" not in joined


def test_absolutizes_asset_refs(tmp_path, monkeypatch):
    monkeypatch.setattr(http, "fetch_text", _fetch())

    acq = _paligo.acquire(f"{ROOT}/index.html", tmp_path, slug="widget5", title=None)
    joined = "\n".join(raw_io.read_page(p) for p in raw_io.pages(acq.raw_dir, "*.html"))

    assert f"{ROOT}/images/ui.png" in joined
    assert "../images" not in joined


def test_an_unfetchable_page_counts_as_lost(tmp_path, monkeypatch):
    """A page listed in fuzzydata whose fetch raises is counted, not silently skipped."""
    ok = _fetch()

    def fetch(url, **kwargs):
        if url.endswith("/equalizer.html"):
            raise OSError("503")
        return ok(url, **kwargs)

    monkeypatch.setattr(http, "fetch_text", fetch)

    acq = _paligo.acquire(f"{ROOT}/index.html", tmp_path, slug="widget5", title=None)

    assert acq.lost == 1
    assert acq.pages == 1
    assert not any(
        "equalizer" in raw_io.logical_name(p) for p in raw_io.pages(acq.raw_dir, "*.html")
    )


def test_a_page_without_the_content_article_counts_as_lost(tmp_path, monkeypatch):
    """A 200 page carrying only the search shell is counted lost, not dropped silently."""
    ok = _fetch()

    def fetch(url, **kwargs):
        if url.endswith("/equalizer.html"):
            return url, _TOPIC_NO_CONTENT
        return ok(url, **kwargs)

    monkeypatch.setattr(http, "fetch_text", fetch)

    acq = _paligo.acquire(f"{ROOT}/index.html", tmp_path, slug="widget5", title=None)

    assert acq.lost == 1
    assert acq.pages == 1
    assert not any(
        "equalizer" in raw_io.logical_name(p) for p in raw_io.pages(acq.raw_dir, "*.html")
    )


def test_missing_index_is_an_input_error(tmp_path, monkeypatch):
    monkeypatch.setattr(http, "fetch_text", _fetch(fuzzy_ok=False))
    with pytest.raises(InvalidInputError, match="fuzzydata"):
        _paligo.acquire(f"{ROOT}/index.html", tmp_path, slug="widget5", title=None)


def test_index_without_urls_is_an_input_error(tmp_path, monkeypatch):
    monkeypatch.setattr(http, "fetch_text", _fetch(fuzzy="indexDict['en'] = [];"))
    with pytest.raises(InvalidInputError, match="no pages"):
        _paligo.acquire(f"{ROOT}/index.html", tmp_path, slug="widget5", title=None)


def test_publication_base_keeps_a_directory_form_portal_url():
    """A portal URL's last segment is a real directory; popping it unconditionally puts
    the locale dir on the host root, 404ing every asset and topic."""
    html = '<a href="en/index.html">English</a>'
    assert (
        _paligo.publication_base("https://docs.vendor.example/widget5", html)
        == "https://docs.vendor.example/widget5/en"
    )
    # an entry FILE still has its filename stripped
    assert (
        _paligo.publication_base("https://docs.vendor.example/widget5/index.html", html)
        == "https://docs.vendor.example/widget5/en"
    )


def test_the_topic_breadcrumb_is_chrome(tmp_path, monkeypatch):
    topic = _TOPIC.replace(
        "<h1>Getting Started</h1>",
        '<div class="breadcrumb-container"><ul class="breadcrumb"><li>Manual</li>'
        "<li>Getting Started</li></ul></div><h1>Getting Started</h1>",
    )
    assert "breadcrumb" not in _paligo._extract(topic, f"{ROOT}/en/getting-started.html")


_BOXED = """<html><head><meta name="generator" content="Paligo"><title>T</title></head><body>
<article class="topic content-container" id="content-wrapper">
<section class="section"><div class="titlepage"><h2 class="title">Export</h2></div>
<p>Export options.</p>
<div class="note" dir="ltr"><h3 class="title">Note</h3><p>Not in <span class="phrase">Widget 5</span> Lite.</p></div>
<div class="caution note"><h3 class="title">Adaptive mode <em>Performance</em> Note</h3><p>Use offline.</p></div>
<div class="tip"><h3 class="title">Tip:</h3><p>Hold Shift.</p></div>
<section class="section"><div class="titlepage"><h3 class="title">Export Selection</h3></div>
<p>Exports the selection.</p></section>
</section></article></body></html>"""


def test_an_admonition_title_is_a_label_not_a_heading():
    """A box's own <h3> title would otherwise outrank the section's real subheadings."""
    out = _paligo._extract(_BOXED, f"{ROOT}/en/export.html")
    soup = BeautifulSoup(out, "html.parser")
    assert [h.get_text(strip=True) for h in soup.find_all(["h2", "h3"])] == [
        "Export",
        "Export Selection",
    ]
    labels = [b.find("p").get_text() for b in soup.select("div.note, div.tip")]
    assert labels == ["Note:", "Adaptive mode Performance Note:", "Tip:"]
    assert soup.select_one("div.note p strong").get_text() == "Note:"
    text = soup.get_text()
    assert "Not in Widget 5 Lite." in text and "Use offline." in text


_FIGURES = """<html><head><meta name="generator" content="Paligo"><title>T</title></head><body>
<article class="topic content-container" id="content-wrapper">
<div class="mediaobject"><table class="image-viewport" style="border:0; width:100%;">
<tr><td style="padding:0;"><img alt="Tabs.jpg" src="../image/tabs.jpg"/></td></tr></table></div>
<div class="informaltable"><table class="informaltable"><tr><th>Format</th><th>Name</th></tr>
<tr><td><img alt="Samples" src="../image/samples.png"/></td><td>Samples: the sample counter.</td></tr>
</table></div>
</article></body></html>"""


def test_a_lone_picture_leaves_its_layout_table():
    """A viewport table around a lone picture is layout; a table of content keeps its cells."""
    out = _paligo._extract(_FIGURES, f"{ROOT}/en/tabs.html")
    soup = BeautifulSoup(out, "html.parser")
    assert soup.select("table.image-viewport") == []
    figure = soup.select_one("div.mediaobject > img")
    assert figure is not None and figure["src"] == f"{ROOT}/image/tabs.jpg"
    data = soup.select_one("table.informaltable")
    assert data is not None and data.select_one("td img")["alt"] == "Samples"


_VIEWPORTS = """<html><head><meta name="generator" content="Paligo"><title>T</title></head><body>
<article class="topic content-container" id="content-wrapper">
<div class="mediaobject"><table class="image-viewport"><tr>
<td><img alt="Before" src="../image/before.png"/></td><td><img alt="After" src="../image/after.png"/></td>
</tr></table></div>
<div class="mediaobject"><table class="image-viewport"><tr>
<td><img alt="Meter" src="../image/meter.png"/><p>Input | Output</p></td></tr></table></div>
</article></body></html>"""


def test_a_viewport_holding_more_than_one_picture_or_any_text_keeps_its_table():
    out = _paligo._extract(_VIEWPORTS, f"{ROOT}/en/meters.html")
    tables = BeautifulSoup(out, "html.parser").select("table.image-viewport")
    assert [[i["alt"] for i in t.find_all("img")] for t in tables] == [
        ["Before", "After"],
        ["Meter"],
    ]
    assert "Input | Output" in tables[1].get_text()


_BOX_CLASSES = ("note", "tip", "caution", "warning", "important", "caution note", "sidebar")
# Near-miss boxes: a class that only contains a box's name, or a box class on another element.
_NOT_BOX_CLASSES = ("tooltip", "footnote", "notes")
_WRAPS = ("{}", '<a href="https://x.example/{n}">{}</a>', "<span>{}</span>", "<p>{}</p>")
_FILLERS = (
    "<br/>",
    '<a id="UUID-c{n}-{c}"></a>',
    '<iframe src="https://x.example/e{n}-{c}"></iframe>',
    '<table class="grid"><tbody><tr><th></th><td></td></tr></tbody></table>',
)
_TABLE_PARTS = ("caption", "colgroup", "col", "thead", "tbody", "tfoot", "tr", "td", "th")
# (title, its label's text, the ids inside it)
_TITLES = (
    ("Note", "Note:", ()),
    ("Tip:", "Tip:", ()),
    ("Mode <em>Live</em> warning", "Mode Live warning:", ()),
    ("Run <code>--fast</code> first", "Run --fast first:", ()),
    ("<b>Pre</b>set warning", "Preset warning:", ()),
    ("Signal\n   flow", "Signal flow:", ()),
    ('<a href="https://x.example/t{n}">Note</a>', "Note:", ()),
    ('<img alt="" src="https://x.example/ic{n}.png"/>Caution', "Caution:", ()),
    ('\n<a id="UUID-{n}"></a>Note\n', "Note:", ("UUID-{n}",)),
    (' <a id="UUID-s{n}"></a> Note ', "Note:", ("UUID-s{n}",)),
    ('<a id="o{n}" href="https://x.example/o{n}">See <b>Setup</b></a>', "See Setup:", ("o{n}",)),
    ('<span id="p{n}"><a id="q{n}"></a>Important</span>', "Important:", ("p{n}", "q{n}")),
    ('<span id="z{n}"><a id="b{n}"></a>Note</span>', "Note:", ("z{n}", "b{n}")),
    ("Note <!-- internal -->", "Note:", ()),
    ("<!--TODO-->Warning", "Warning:", ()),
    ("<p>Note</p>", "Note:", ()),
    ("<div>Warning</div>", "Warning:", ()),
    ("<h4>Note</h4>", "Note:", ()),
    ("Important!", "Important!", ()),
    ("Learn more: Widget {n}", "Learn more: Widget {n}", ()),
    ("\u6ce8\u8a18\uff1a", "\u6ce8\u8a18\uff1a", ()),
    ("\u6ce8\u8a18\uff1a\u6982\u8981", "\u6ce8\u8a18\uff1a\u6982\u8981", ()),
    ("Mode (beta)", "Mode (beta):", ()),
    ("Step {n}", "Step {n}:", ()),
    ("", None, ()),
    ("&#160;", None, ()),
    ('<a id="e{n}"></a> ', None, ("e{n}",)),
    ('<a id=""></a>Note', "Note:", ()),
    ('<span id="">Tip</span>', "Tip:", ()),
    ('<a id=""></a>', None, ()),
)
# CHANGELOG.md's sentences about these shapes, pinned word for word.
_STATED = (
    "becomes a bold label of its text",
    "An id on the heading or inside it is kept as a link target.",
    'They act only on a box\'s `class="title"` heading and a `table.image-viewport`.',
    "**A Paligo box label gains a colon** only when its text ends in a letter, digit or closing "
    "bracket and holds no ASCII or full-width colon; a title with no text leaves only its anchors.",
)


def _viewport(rng, n):
    """A viewport table and its truth: kept unless it holds exactly one picture and no text."""
    cells, imgs, text = [], 0, False
    for c in range(rng.randint(1, 3)):
        parts = []
        for _ in range(rng.randint(0, 2)):
            if rng.random() < 0.6:
                imgs += 1
                img = f'<img alt="a{n}-{c}-{imgs}" src="https://x.example/i{n}-{imgs}.png"/>'
                parts.append(rng.choice(_WRAPS).format(img, n=n))
            elif rng.random() < 0.4:
                text = True
                parts.append(f"<p>caption {n}-{c}</p>")
            else:
                parts.append(rng.choice(_FILLERS).format(n=n, c=c))
        cell = rng.choice(("td", "td", "th"))
        cells.append(f"<{cell}>{''.join(parts)}</{cell}>")
    rows = [cells] if rng.random() < 0.6 else [[x] for x in cells]
    body = "".join(f"<tr>{''.join(r)}</tr>" for r in rows)
    if rng.random() < 0.3:
        group = rng.choice(("tbody", "thead", "tfoot"))
        body = f"<{group}>\n{body}\n</{group}>"
    if rng.random() < 0.2:
        body = f'<colgroup><col style="width:50%"/></colgroup>{body}'
    if rng.random() < 0.2:
        body = f"<caption></caption>{body}"
    return f'<table class="image-viewport">\n{body}\n</table>', not (imgs == 1 and not text)


def _box(rng, n):
    """A box and what it becomes: a ``div`` box's first direct title heading turns into a ``<p>``, with
    its ``lang``, ``dir`` and ids' anchors, of a bold label; near misses stay as they are."""
    cls = rng.choice(_BOX_CLASSES + _NOT_BOX_CLASSES)
    tag = "section" if rng.random() < 0.15 else "div"
    title, label, inner = rng.choice(_TITLES)
    title = title.format(n=n)
    level = rng.randint(1, 6)
    ident = rng.choice((f' id="h{n}"', ' id=""', "", ""))
    extra = rng.choice(
        ("", "", f' data-ref="r{n}"', ' lang="he"', ' dir="rtl"', ' lang="" dir="ltr"')
    )
    kind = rng.choice(("title", "big title", "", "subtitle"))
    hclass = f' class="{kind}"' if kind else ""
    name = "p" if rng.random() < 0.15 else f"h{level}"
    head = f"<{name}{ident}{extra}{hclass}>{title}</{name}>"
    box = f'<{tag} class="{{}}">{{}}<p>body {{}}</p></{tag}>'
    if rng.random() < 0.3:
        kept = box.format(cls, f"<div>{head}</div>", n)
        return kept, kept
    is_box = tag == "div" and cls in _BOX_CLASSES and cls != "sidebar"
    if not is_box or name == "p" or kind not in ("title", "big title"):
        return box.format(cls, head, n), box.format(cls, head, n)
    second = f'<h{level} class="title">Second {n}</h{level}>' if rng.random() < 0.2 else ""
    anchors = "".join(f'<a id="{i.format(n=n)}"></a>' for i in inner)
    ident = "" if ident == ' id=""' else ident
    if label is None:
        own = f'<a id="h{n}"></a>' if ident else ""
        return box.format(cls, head + second, n), box.format(cls, own + anchors + second, n)
    label = label.format(n=n)
    kept = "" if "data-ref" in extra else extra
    para = f"<p{ident}{kept}>{anchors}<strong>{label}</strong></p>"
    return box.format(cls, head + second, n), box.format(cls, para + second, n)


def _kept(soup):
    """Every picture, link and embed, and every id, as multisets."""
    refs = [(e.name, e.get("src") or e.get("href")) for e in soup.find_all(["img", "a", "iframe"])]
    ids = [e["id"] for e in soup.find_all(id=True)]
    return sorted(refs, key=str), sorted(ids)


@pytest.mark.parametrize("seed", range(4))
def test_tidy_markup_on_generated_viewports_and_boxes(seed):
    """Each box comes out exactly as constructed, each viewport is kept or dissolved as constructed,
    and outside the boxes no picture, link, embed, id or text is lost (no table part has an id)."""
    rng = random.Random(seed)
    for case in range(1000):
        n = f"{seed}-{case}"
        parts, kept, boxes = [], 0, []
        for _ in range(rng.randint(1, 3)):
            if rng.random() < 0.5:
                html, keep = _viewport(rng, n)
                kept += keep
            else:
                html, out = _box(rng, n)
                boxes.append(str(BeautifulSoup(out, "html.parser")))
            parts.append(html)
        before = BeautifulSoup("".join(parts), "html.parser")
        soup = BeautifulSoup("".join(parts), "html.parser")
        _paligo.tidy_markup(soup, soup)

        assert [str(b) for b in soup.find_all(["div", "section"], recursive=False)] == boxes, n
        for doc in (before, soup):
            for b in doc.find_all(["div", "section"], recursive=False):
                b.decompose()
        assert len(soup.select("table.image-viewport")) == kept, n
        strays = [e for e in soup.find_all(_TABLE_PARTS) if not e.find_parent("table")]
        assert strays == [], n
        assert [str(t) for t in soup.select("table.grid")] == [
            str(t) for t in before.select("table.grid")
        ], n
        assert _kept(soup) == _kept(before), n
        assert soup.get_text().count("caption ") == before.get_text().count("caption "), n


def test_the_changelog_states_what_the_generated_test_checks():
    changelog = (Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text(encoding="utf-8")
    text = " ".join(changelog.split())
    assert [s for s in _STATED if s not in text] == []


def test_the_max_pages_setting_caps_the_crawl(tmp_path, monkeypatch):
    monkeypatch.setattr(http, "fetch_text", _fetch())
    monkeypatch.setenv("PAGESPRING_MAX_PAGES", "1")

    acq = _paligo.acquire(f"{ROOT}/index.html", tmp_path, slug="widget5", title=None)

    assert (acq.pages, acq.truncated) == (1, True)
    assert len(list(raw_io.pages(acq.raw_dir, "*.html"))) == 1


def _label(title_html: str) -> str:
    soup = BeautifulSoup(f'<div class="note">{title_html}<p>body</p></div>', "html.parser")
    _paligo.tidy_markup(soup, soup)
    return str(soup.div).removeprefix('<div class="note">').removesuffix("<p>body</p></div>")


@pytest.mark.parametrize(
    ("title", "label"),
    [
        ("Note", "Note:"),
        ("Important!", "Important!"),
        ("Learn more: Neutron 5 Assistant", "Learn more: Neutron 5 Assistant"),
        ("注記：", "注記："),
        ("注記", "注記:"),
        ("注記：概要", "注記：概要"),
        ("Step 2", "Step 2:"),
        ("Mode (beta)", "Mode (beta):"),
        ("Note.", "Note."),
        ("Note:", "Note:"),
    ],
)
def test_a_label_gains_a_colon_only_after_a_letter_digit_or_bracket_and_without_one(title, label):
    assert _label(f'<h3 class="title">{title}</h3>') == f"<p><strong>{label}</strong></p>"


@pytest.mark.parametrize(
    ("title", "label"),
    [
        (
            "\u091f\u093f\u092a\u094d\u092a\u0923\u0940",
            "\u091f\u093f\u092a\u094d\u092a\u0923\u0940:",
        ),
        (
            "\u0e04\u0e33\u0e40\u0e15\u0e37\u0e2d\u0e19\u0e23\u0e39\u0e49",
            "\u0e04\u0e33\u0e40\u0e15\u0e37\u0e2d\u0e19\u0e23\u0e39\u0e49:",
        ),
        ("Cafe\u0301", "Cafe\u0301:"),
        ("Tre\u0302\u0301", "Tre\u0302\u0301:"),
        ("Mode (beta)\u0301", "Mode (beta)\u0301:"),
        ("Note!\u0301", "Note!\u0301"),
        ("Note: cafe\u0301", "Note: cafe\u0301"),
        ("\u0301", "\u0301"),
    ],
)
def test_a_label_ending_in_combining_marks_is_read_by_the_character_they_sit_on(title, label):
    assert _label(f'<h3 class="title">{title}</h3>') == f"<p><strong>{label}</strong></p>"


_ENDS_GAIN = "aZ\u00e9\u6ce8\u05d4\u0416" + "07\u0663" + ")]}\uff09\u300d"
_ENDS_KEEP = ".!?-([\u2026\ufe55\u2236\ua789"
_COLONS = ":\uff1a"
_MARKS = "\u0301\u093f\u0e49\u20e3"


def test_each_generated_label_gains_a_colon_as_the_changelog_says():
    rng = random.Random(38)
    for _ in range(1000):
        body = "".join(rng.choice(_ENDS_GAIN + _ENDS_KEEP + " ") for _ in range(rng.randint(0, 6)))
        if rng.random() < 0.3:
            at = rng.randint(0, len(body))
            body = body[:at] + rng.choice(_COLONS) + body[at:]
        text = (body + rng.choice(_ENDS_GAIN + _ENDS_KEEP + _COLONS)).strip() or "x"
        gains = text[-1] in _ENDS_GAIN and not any(c in text for c in _COLONS)
        text += "".join(rng.choice(_MARKS) for _ in range(rng.choice([0, 0, 1, 2])))
        want = f"{' '.join(text.split())}{':' if gains else ''}"

        assert _label(f'<h3 class="title">{text}</h3>') == f"<p><strong>{want}</strong></p>", text


@pytest.mark.parametrize("empty", ["", "&nbsp;", "  ", "<span></span>"])
def test_an_empty_title_is_replaced_by_its_anchors_alone(empty):
    assert _label(f'<h3 class="title">{empty}</h3>') == ""
    assert (
        _label(f'<h3 class="title" id="t1"><a id="u2"></a>{empty}</h3>')
        == '<a id="t1"></a><a id="u2"></a>'
    )


def test_a_label_keeps_the_headings_language_and_direction():
    assert (
        _label(
            '<h3 class="title" id="t1" dir="rtl" lang="he" data-x="y">\u05d4\u05e2\u05e8\u05d4</h3>'
        )
        == '<p dir="rtl" id="t1" lang="he"><strong>\u05d4\u05e2\u05e8\u05d4:</strong></p>'
    )


def test_an_empty_id_gives_no_anchor():
    assert (
        _label('<h3 class="title" id=""><a id=""></a>Note</h3>') == "<p><strong>Note:</strong></p>"
    )
    assert _label('<h3 class="title" id=""><span id=""></span></h3>') == ""
