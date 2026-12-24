"""The options a manual was made with, from its manifest: what ``refresh`` passes again, and what a
message that says to re-ingest names."""

from __future__ import annotations

import shlex

from pagespring import manifest
from pagespring.registry import OPT_IN_OPTIONS


def opt_in_pattern(m: manifest.Manifest) -> str | None:
    """The recorded pattern where only an option selects it, else None."""
    name = m.get("pattern")
    return name if isinstance(name, str) and name in OPT_IN_OPTIONS else None


def given_title(m: manifest.Manifest) -> str | None:
    """The title the operator gave at ingest, or None when the source's own stands."""
    title = m.get("title")
    given = m.get("title_given") is True and isinstance(title, str) and bool(title.strip())
    return title if given else None


def options(pattern: str | None, title: str | None, *flags: str) -> str:
    """`` with <options>`` to follow "re-ingest", or nothing: what selects an opt-in ``pattern``,
    ``title`` quoted for a shell, then ``flags``."""
    given = [OPT_IN_OPTIONS[pattern]] if pattern else []
    if title:
        given.append(f"--title {shlex.quote(' '.join(title.split()))}")
    given += flags
    return f" with {' '.join(given)}" if given else ""


def with_options(m: manifest.Manifest, *flags: str) -> str:
    """``options`` for the manual ``m`` records, as it was made."""
    return options(opt_in_pattern(m), given_title(m), *flags)
