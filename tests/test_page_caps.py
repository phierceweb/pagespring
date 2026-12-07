"""Every pattern's page cap is read through ``http.page_cap``, so ``PAGESPRING_MAX_PAGES`` lowers it,
and each module with a capped crawl reports ``crawl.progress``, itself or through a shared loop."""

import ast
import re
from pathlib import Path

import pytest

_PATTERNS = Path(__file__).resolve().parents[1] / "src" / "pagespring" / "patterns"
_CAP_NAME = re.compile(r"^_MAX(_PAGES|_TOPICS|_ARTICLES|_FILES)?$")


def _caps(tree: ast.Module) -> set[str]:
    return {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name) and _CAP_NAME.match(target.id)
    }


def _is_page_cap_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    return (isinstance(func, ast.Name) and func.id == "page_cap") or (
        isinstance(func, ast.Attribute) and func.attr == "page_cap"
    )


def _bare_reads(tree: ast.Module, caps: set[str]) -> list[int]:
    wrapped: set[int] = set()
    for node in ast.walk(tree):
        if _is_page_cap_call(node):
            wrapped.update(id(arg) for arg in node.args)
    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Name)
        and isinstance(node.ctx, ast.Load)
        and node.id in caps
        and id(node) not in wrapped
    ]


_MODULES = sorted(_PATTERNS.glob("*.py"))


def test_the_scan_finds_the_caps():
    found = sum(len(_caps(ast.parse(p.read_text(encoding="utf-8")))) for p in _MODULES)
    assert found >= 26


@pytest.mark.parametrize("path", _MODULES, ids=lambda p: p.name)
def test_each_cap_is_read_only_through_page_cap(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    caps = _caps(tree)
    assert not _bare_reads(tree, caps), f"{path.name}: a page cap read outside page_cap()"


_SHARED_LOOPS = {"_toc_stage.stage_toc": "_toc_stage.py", "_sitemap.crawl": "_sitemap.py"}


def _called(tree: ast.Module) -> set[str]:
    return {
        func.attr if isinstance(func, ast.Attribute) else func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for func in [node.func]
        if isinstance(func, ast.Attribute | ast.Name)
    }


def _qualified_calls(tree: ast.Module) -> set[str]:
    """Calls as ``module.name``: ``_sitemap.crawl(...)``, or ``stage_toc(...)`` imported from
    ``pagespring.patterns._toc_stage``."""
    origin = {
        alias.asname or alias.name: f"{node.module.rsplit('.', 1)[-1]}.{alias.name}"
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module
        for alias in node.names
    }
    return {
        origin.get(func.id, func.id)
        if isinstance(func, ast.Name)
        else f"{func.value.id}.{func.attr}"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for func in [node.func]
        if isinstance(func, ast.Name)
        or (isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name))
    }


@pytest.mark.parametrize("path", _MODULES, ids=lambda p: p.name)
def test_each_capped_crawl_reports_progress(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    called = _called(tree)
    if "page_cap" in called:
        assert "report" in called or _qualified_calls(tree) & _SHARED_LOOPS.keys(), (
            f"{path.name}: no progress report"
        )


@pytest.mark.parametrize("name", sorted(_SHARED_LOOPS.values()))
def test_each_shared_crawl_loop_reports_progress(name):
    assert "report" in _called(ast.parse((_PATTERNS / name).read_text(encoding="utf-8")))
