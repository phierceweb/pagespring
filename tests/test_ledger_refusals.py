"""renormalize's exit 2 for a kept ``raw/fetched.json`` it refuses, on each crawler that keeps one, as
docs/usage.md states it."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pagespring import manifest
from pagespring.cli import app
from pagespring.config import cfg

SENTENCE = (
    "For `renormalize`: the slug was never ingested, has no kept `raw/`, its manifest is missing "
    "required fields, its recorded pattern is no longer registered, or it refuses the slug's kept "
    "`raw/fetched.json`, such as one that is not valid JSON or names another crawler."
)

CRAWLERS = [("sitemap_crawl", None), ("docs_probe", "starlight"), ("openstax", None)]

_PAGE = {"file": "0000-a.html", "url": "https://d.test/a/", "final": "https://d.test/a/"}


def _ledger(strategy: str, **change) -> dict:
    return {"format": 1, "strategy": strategy, "fetch_lost": 0, "pages": [], **change}


def _without(d: dict, key: str) -> dict:
    return {k: v for k, v in d.items() if k != key}


def _bad_ledgers(strategy: str) -> dict[str, bytes]:
    good = _ledger(strategy)
    cases: dict[str, bytes] = {
        "empty file": b"",
        "truncated": json.dumps(good).encode()[:-5],
        "not utf-8": b'{"format": 1, "strategy": "\xff"}',
    }
    for key in good:
        cases[f"lacks {key}"] = json.dumps(_without(good, key)).encode()
    for key in _PAGE:
        cases[f"page lacks {key}"] = json.dumps(
            _ledger(strategy, pages=[_without(_PAGE, key)])
        ).encode()
    for fmt in (0, 2, -1, 1.5, "1"):
        cases[f"format {fmt!r}"] = json.dumps(_ledger(strategy, format=fmt)).encode()
    for key, value in (("pages", None), ("pages", "ab"), ("fetch_lost", "x")):
        cases[f"{key} {value!r}"] = json.dumps(_ledger(strategy, **{key: value})).encode()
    cases["a list"] = b"[]"
    other = "openstax" if strategy != "openstax" else "sitemap_crawl"
    cases["another crawler"] = json.dumps(_ledger(other)).encode()
    return cases


def _slug(root: Path, pattern: str, route: str | None, ledger: bytes) -> None:
    slug = root / "s"
    (slug / "raw").mkdir(parents=True)
    (slug / "raw" / "fetched.json").write_bytes(ledger)
    deliverable = slug / "s.html"
    deliverable.write_text("<p>kept</p>\n", encoding="utf-8")
    record = manifest.build_manifest(
        source_url="https://d.test/",
        pattern=pattern,
        slug="s",
        kind="html",
        deliverable="s.html",
        pages=1,
        size_bytes=deliverable.stat().st_size,
        sha256=manifest.sha256_file(deliverable),
        images=0,
        ingested_at="2026-12-06T00:00:00Z",
        kept_raw=True,
        route=route,
    )
    manifest.write_manifest(slug, record)


def test_the_sentence_is_the_one_in_usage():
    usage = (Path(__file__).parent.parent / "docs" / "usage.md").read_text(encoding="utf-8")
    assert SENTENCE in usage


@pytest.mark.parametrize(("pattern", "route"), CRAWLERS)
def test_each_refused_ledger_exits_2(tmp_path, monkeypatch, pattern, route):
    monkeypatch.setattr(cfg, "INCOMING_DIR", str(tmp_path / "incoming"))
    strategy = route or pattern
    for case, ledger in _bad_ledgers(strategy).items():
        root = tmp_path / "incoming"
        if root.exists():
            for p in sorted(root.rglob("*"), reverse=True):
                p.rmdir() if p.is_dir() else p.unlink()
        _slug(root, pattern, route, ledger)

        out = CliRunner().invoke(app, ["renormalize", "s"])

        assert out.exit_code == 2, f"{pattern}: {case}: {out.output}"
        if case != "another crawler":
            assert "fetched.json" in out.output, f"{pattern}: {case}: {out.output}"


@pytest.mark.parametrize(("pattern", "route"), CRAWLERS)
def test_a_good_ledger_is_not_refused(tmp_path, monkeypatch, pattern, route):
    monkeypatch.setattr(cfg, "INCOMING_DIR", str(tmp_path / "incoming"))
    _slug(tmp_path / "incoming", pattern, route, json.dumps(_ledger(route or pattern)).encode())

    out = CliRunner().invoke(app, ["renormalize", "s"])

    assert out.exit_code != 2, out.output
    assert "fetched.json" not in out.output
