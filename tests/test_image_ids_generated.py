"""Generated OpenStax books: a picture ref is settled exactly when one whole held file carries its id,
nothing is asked for it, and nothing else in the book changes."""

from __future__ import annotations

import hashlib
import random
from collections import Counter

import pytest

from pagespring import _image_cache, http, images
from pagespring.patterns.openstax import OpenStaxPattern

CASES = 400
_BODIES = {
    ".webp": b"RIFF\x10\x00\x00\x00WEBPVP8 ",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff\xe0",
}
_BASE = "https://openstax.org/apps/image-cdn/v1/f=webp/apps/archive/{}/resources/{}"


def _held(r, slug_dir, ident, records):
    """Files for one id, drawn from every state a folder can hold; whether the id rule may use one."""
    ext = r.choice(list(_BODIES))
    body = _BODIES[ext] + ident.encode()
    name = f"{ident}{r.choice(['', '', '-2', '-13'])}{ext}"
    state = r.choice(
        ["whole", "whole", "whole", "recorded", "stale", "none", "two", "torn", "other"]
    )
    if state == "none":
        return state, None
    data = {"torn": b"<html>sign in</html>", "other": _BODIES[".png" if ext != ".png" else ".jpg"]}
    (slug_dir / "images" / name).write_bytes(data.get(state, body))
    if state == "two":
        (slug_dir / "images" / f"{ident}-7.webp").write_bytes(_BODIES[".webp"])
    if state in ("recorded", "stale"):
        records.append(
            {
                "local": name,
                "source_url": _BASE.format("20250101.000000", ident),
                "etag": '"e"',
                "last_modified": None,
                "sha256": hashlib.sha256(body if state == "recorded" else b"x").hexdigest(),
                "bytes": len(body),
            }
        )
    return state, name if state in ("whole", "recorded") else None


def _ref(r, ident):
    """An address with ``ident`` in it, and whether it is one that names the picture."""
    url = _BASE.format(r.choice(["20260407.195030", "20260604.144757"]), ident)
    odd = r.choice(["", "", "", "", "upper", "query", "http", "host", "longer", "folder", "part"])
    spelled = {
        "upper": url.replace(ident, ident.upper()),
        "query": f"{url}?w={r.randint(1, 9)}",
        "http": url.replace("https:", "http:"),
        "host": url.replace("openstax.org", "cdn.example.com"),
        "longer": f"{url}0",
        "folder": url.replace("/resources/", "/pages/"),
        "part": f"{url}/thumb",
    }.get(odd, url)
    return spelled, odd in ("", "upper")


@pytest.mark.parametrize("part", range(4))
def test_a_ref_settles_exactly_when_one_whole_file_has_its_id(part, tmp_path, monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr(http, "not_modified", lambda url, **k: asked.append(url))
    monkeypatch.setattr(http, "fetch_bytes_meta", lambda url, **k: asked.append(url))
    monkeypatch.setattr(http, "polite_sleep", lambda *a, **k: None)
    seen: Counter[str] = Counter()
    for case in range(CASES // 4):
        r = random.Random(f"{part}-{case}")
        slug_dir = tmp_path / str(case)
        (slug_dir / "images").mkdir(parents=True)
        records: list[images.ImageRecord] = []
        before, after, settled = [], [], set()
        for _ in range(r.randint(1, 6)):
            ident = f"{r.getrandbits(160):040x}"
            state, usable = _held(r, slug_dir, ident, records)
            for _again in range(r.randint(1, 3)):
                url, names = _ref(r, ident)
                quote = r.choice("\"'")
                alt = "a word " * r.choice([0, 1, 500])
                tag = r.choice(
                    [
                        f"<img alt={quote}{alt}{quote} src={quote}{{}}{quote}>",
                        f"<img src={quote}{{}}{quote} alt={quote}{alt}{quote}>",
                        f"<img data-id={quote}{ident}{quote}\n src={quote}{{}}{quote}/>",
                    ]
                )
                text = r.choice(["", f"<p>{ident}</p>", f'<a href="{url}">full size</a>'])
                before.append(tag.format(url) + text)
                local = usable if names else None
                after.append(tag.format(f"images/{local}" if local else url) + text)
                if local:
                    settled.add(url)
                seen["settled" if local else state if names else "not an id"] += 1
        doc = slug_dir / "book.html"
        doc.write_text("\n".join(before), encoding="utf-8")
        if records:
            images.write_sidecar(slug_dir, records)
        files = {p.name: p.read_bytes() for p in (slug_dir / "images").iterdir()}
        kept = images.read_sidecar(slug_dir)

        n = _image_cache.reuse_unchanged(doc, slug_dir, image_id=OpenStaxPattern().image_id)

        assert doc.read_text(encoding="utf-8") == "\n".join(after), f"case {part}-{case}"
        assert n == len(settled)
        assert asked == []
        assert {p.name: p.read_bytes() for p in (slug_dir / "images").iterdir()} == files
        assert (slug_dir / images.SIDECAR_NAME).exists() == bool(records)
        assert sorted(images.read_sidecar(slug_dir), key=str) == sorted(kept, key=str)
    for state in ("settled", "stale", "none", "two", "torn", "other", "not an id"):
        assert seen[state] >= CASES // 80, state
