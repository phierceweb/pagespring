"""Generated manuals with known edits: the change record names each page's fate and size as made, and a
change in markup alone is none."""

from __future__ import annotations

import html
import random
from collections import Counter

import pytest

from pagespring._page_diff import EXCERPT_CHARS, diff_copies
from pagespring._page_split import Copy, Page, read_copy

CASES = 400
_KINDS = ["source-html", "apple", "source-markdown", "pdf"]
_ODD = ["R&D", "a<b", "ﬁt", "café", "x_y", "3.5mm", "«on»", "日本", "it's", '6"']


class _Words:
    """Words that never repeat, so which were added and removed is known; some need escaping."""

    def __init__(self, r: random.Random) -> None:
        self.r, self.n = r, 0

    def __call__(self) -> str:
        self.n += 1
        return (self.r.choice(_ODD) if self.r.random() < 0.1 else "w") + str(self.n)

    def block(self) -> list[str]:
        return [self() for _ in range(self.r.randint(1, 12))]


def _html_block(words: list[str], r: random.Random) -> str:
    """One block's words in markup drawn anew at each call."""
    said = []
    for word in words:
        w = html.escape(word, quote=r.random() < 0.5)
        said.append(
            r.choice(
                [
                    w,
                    w,
                    w,
                    f"<b>{w}</b>",
                    f'<a href="https://x/{r.random()}" title="a > b">{w}</a>',
                    f'<a "="" class="x" href="https://x/{r.random()}">{w}</a>',
                ]
            )
        )
        if r.random() < 0.1:
            said.append(
                r.choice(
                    [
                        f'<img alt="k > {r.random()}" src="https://x/{r.random()}.png">',
                        f"<script>var a = '<p>{r.random()}</p>'</script>",
                        f"<style>p{{top:{r.random()}px}}</style>",
                        f"<!-- <p>{r.random()}</p> -->",
                        "&nbsp;",
                    ]
                )
            )
    text = r.choice([" ", "\n", "  \t"]).join(said)
    return r.choice(
        ["<p>{}</p>", '<div class="c"><p>{}</p></div>', "<ul><li>{}</li></ul>", "<h3>{}</h3>"]
    ).format(text)


def _markdown_block(words: list[str], r: random.Random) -> str:
    said = [
        r.choice(
            [w, w, w, f"[{w}](https://x/{r.random()})", f'[{w}](https://x/a_(b) "{r.random()}")']
        )
        for w in words
    ]
    if r.random() < 0.2:
        said.append(f'<img src="https://x/{r.random()}.png" alt="{r.random()}">')
    return " ".join(said)


def _render(
    pages: list[tuple[str, list[list[str]]]], lead: str, kind: str, r: random.Random
) -> str:
    out = [lead]
    for key, blocks in pages:
        if kind == "apple":
            out.append(f'<section data-slug="{r.choice(["a-title", "b"])}-{key}">')
        else:
            out.append(f"<!-- source: https://docs.example.com/{key} -->")
        out += [
            (_markdown_block if kind == "source-markdown" else _html_block)(b, r) for b in blocks
        ]
        if kind == "apple":
            out.append("</section>")
    return ("\n\n" if kind == "source-markdown" else "\n").join(out) + "\n"


def _edited(blocks: list[list[str]], words: _Words, r: random.Random) -> list[list[str]]:
    """``blocks`` with words or whole blocks put in, taken out or replaced, at least one of them."""
    new = [list(b) for b in blocks]
    for _ in range(r.randint(1, 4)):
        block = r.choice(new)
        at = r.randrange(len(block) + 1)
        match r.randrange(4):
            case 0:
                block[at:at] = words.block()
            case 1 if len(block) > 1:
                del block[r.randrange(len(block))]
            case 2:
                block[at : at + r.randint(1, 3)] = [words()]
            case _:
                new.insert(r.randrange(len(new) + 1), words.block())
    return new


def _pages(copy_pages: list[tuple[str, list[list[str]]]]) -> Copy:
    texts = ["\r\n".join(" ".join(b) for b in blocks) for _key, blocks in copy_pages]
    return Copy(
        "pdf-page",
        Page("", "", "pdf", ""),
        [Page(str(n), t, "pdf", f"p. {n}") for n, t in enumerate(texts, 1)],
    )


def _flat(blocks: list[list[str]]) -> list[str]:
    return [w for b in blocks for w in b]


def _norm(word: str) -> str:
    return word.replace("ﬁ", "fi")


@pytest.mark.parametrize("kind", _KINDS)
def test_every_page_is_reported_as_it_was_made(kind, tmp_path):
    """Pages kept, edited, removed, added, moved and reordered in any mix; PDF pages keep their order
    and at most one of each run between kept pages changes, since they carry no key."""
    seen: Counter[str] = Counter()
    for case in range(CASES // len(_KINDS)):
        r = random.Random(f"{kind}-{case}")
        words = _Words(r)
        pdf = kind == "pdf"
        old = [
            (f"p{n}", [words.block() for _ in range(r.randint(1, 5))])
            for n in range(r.randint(2, 9))
        ]
        new, want = [], {}
        settled = True  # for a PDF: the page before was kept, so the next change stands alone
        for key, blocks in old:
            fate = r.choice(["same", "same", "edited", "gone", "moved", "new"])
            if pdf and (fate == "moved" or not settled):
                fate = "same"
            settled = fate == "same"
            seen[fate] += 1
            if fate == "same":
                new.append((key, blocks))
            elif fate == "edited":
                changed = _edited(blocks, words, r)
                if _flat(changed) == _flat(blocks):
                    changed = [*blocks, words.block()]
                new.append((key, changed))
                want[key] = (blocks, changed)
            elif fate == "moved":
                new.append((f"m{key}", blocks))
            elif fate == "new":
                new += [(key, blocks), (f"n{key}", [words.block()])]
                settled = False
        kept_order = [k for k, _b in new]
        if not pdf and r.random() < 0.3:
            r.shuffle(new)
        if not pdf and len(new) < 2:
            continue
        old_keys, new_keys = {k for k, _b in old}, {k for k, _b in new}
        moved = {k for k in new_keys if k.startswith("m")}
        gone = [k for k, _b in old if k not in new_keys and f"m{k}" not in moved]

        if pdf:
            copies = _pages(old), _pages(new)
        else:
            paths = tmp_path / "old", tmp_path / "new"
            for path, pages in zip(paths, (old, new), strict=True):
                path.write_text(_render(pages, "title", kind, r), encoding="utf-8")
            file_kind = "markdown" if kind == "source-markdown" else "html"
            copies = read_copy(paths[0], file_kind), read_copy(paths[1], file_kind)
            assert [p.key.rsplit("/", 1)[-1] for p in copies[1].pages] == [k for k, _b in new]
        diff = diff_copies(*copies)

        def name(ref, pages, pdf=pdf):
            return pages[int(ref["page"]) - 1][0] if pdf else ref["page"].rsplit("/", 1)[-1]

        where = f"{kind} case {case}"
        assert [name(p, new) for p in diff.new] == [k for k, _b in new if k.startswith("n")], where
        assert [name(p, old) for p in diff.gone] == gone, where
        assert diff.moved == len(moved), where
        assert {name(e, new) for e in diff.edited} == want.keys(), where
        assert len(diff.new) + len(diff.edited) + diff.same == len(new), where
        both = old_keys & new_keys
        assert diff.reordered == (
            [k for k, _b in new if k in both] != [k for k in kept_order if k in both]
        ), where
        sizes = [e["added"] + e["removed"] for e in diff.edited]
        assert sizes == sorted(sizes, reverse=True), where
        for e in diff.edited:
            was, now = (list(map(_norm, _flat(b))) for b in want[name(e, new)])
            put_in, taken = [w for w in now if w not in was], [w for w in was if w not in now]
            assert (e["added"], e["removed"]) == (len(put_in), len(taken)), where
            assert len(e["was"]) <= EXCERPT_CHARS and len(e["now"]) <= EXCERPT_CHARS, where
            first = " ".join(put_in)[:EXCERPT_CHARS]
            assert first.startswith(e["now"]) or not e["now"], where
            assert " ".join(taken)[:EXCERPT_CHARS].startswith(e["was"]) or not e["was"], where
            assert e["was"] or e["now"], where
    assert min(seen[f] for f in ("same", "edited", "gone", "new")) >= CASES // 40
    assert kind == "pdf" or seen["moved"] >= CASES // 40


@pytest.mark.parametrize("kind", ["source-html", "apple", "source-markdown"])
def test_markup_drawn_anew_is_no_change(kind, tmp_path):
    file_kind = "markdown" if kind == "source-markdown" else "html"
    for case in range(CASES // 4):
        r = random.Random(f"markup-{kind}-{case}")
        words = _Words(r)
        pages = [(f"p{n}", [words.block() for _ in range(3)]) for n in range(r.randint(2, 5))]
        for name in ("old", "new"):
            (tmp_path / name).write_text(_render(pages, "title", kind, r), encoding="utf-8")

        old, new = (read_copy(tmp_path / n, file_kind) for n in ("old", "new"))

        assert any(a.raw != b.raw for a, b in zip(old.pages, new.pages, strict=True))
        assert diff_copies(old, new) == ([], [], [], len(pages), 0, False), f"{kind} case {case}"


def test_repeated_words_never_miscount_a_page(tmp_path):
    """With words that repeat the exact edit is a tie, but the counts must still turn the old words
    into the new ones."""
    for case in range(CASES):
        r = random.Random(f"repeat-{case}")

        def blocks(r=r):
            return [
                [r.choice("abc") for _ in range(r.randint(1, 8))] for _ in range(r.randint(1, 5))
            ]

        was, now = blocks(), blocks()
        old, new = (
            Page("k", "".join(f"<p>{' '.join(b)}</p>" for b in bs), "html", "") for bs in (was, now)
        )
        lead = Page("", "", "html", "")
        diff = diff_copies(Copy("source", lead, [old]), Copy("source", lead, [new]))

        a, b = Counter(_flat(was)), Counter(_flat(now))
        if _flat(was) == _flat(now):
            assert diff.same == 1
            continue
        [e] = diff.edited
        assert e["added"] - e["removed"] == b.total() - a.total()
        assert (b - a).total() <= e["added"] <= b.total()
        assert (a - b).total() <= e["removed"] <= a.total()
