"""The remote refs pw-core 1.1's image matcher stops taking: alone in a document, localize leaves
one remote and audit reports it as declined. Each bound is tried on both sides."""

import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

from pagespring.audit import _declined_refs
from pagespring.images import remote_image_refs

URL = "https://x.com/i.png"


def _img(between: int) -> str:
    """An ``<img>`` tag with ``between`` characters between ``<img`` and ``src=``."""
    return f'<img alt="{"a" * (between - len(' alt="') - 2)}" src="{URL}">'


def _md_url(past_scheme: int, scheme: str = "https") -> str:
    """A markdown image whose URL runs ``past_scheme`` characters after ``<scheme>://``."""
    host = "x.com/"
    return f"![a]({scheme}://{host}{'a' * (past_scheme - len(host) - 4)}.png)"


@pytest.mark.parametrize(
    ("doc", "taken"),
    [
        (_img(2048), True),
        (_img(2049), False),
        (_md_url(2048), True),
        (_md_url(2049), False),
        (_md_url(2048, "http"), True),
        (_md_url(2049, "http"), False),
        (f"![a [b]({URL})", False),
        (f"![a \\[b]({URL})", False),
        (f"![[a]({URL})", False),
        (f"![a]({URL})", True),
    ],
)
def test_localize_takes_a_ref_or_audit_reports_it_declined(doc, taken):
    assert bool(remote_image_refs(doc)) is taken
    assert _declined_refs(doc) == (0 if taken else 1)


def test_the_pin_excludes_pw_core_1_0_whose_matcher_takes_these():
    pyproject = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    pins = [Requirement(r) for r in pyproject["project"]["dependencies"]]
    (core,) = [r for r in pins if r.name == "pw-core"]
    floors = [
        Version(s.version.removesuffix(".*"))
        for s in core.specifier
        if s.operator in (">=", ">", "~=", "==", "===")
    ]
    assert floors and max(floors) >= Version("1.1")
