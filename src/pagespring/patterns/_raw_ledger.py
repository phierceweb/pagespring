"""``raw/fetched.json``: the pages a crawl kept as fetched, in fetch order, so ``normalize`` can
re-extract them. A raw without one holds cleaned fragments, which ``normalize`` joins as they are."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pw_foundation.exceptions import PreconditionError
from pw_foundation.utils.io import atomic_write_json

LEDGER_NAME = "fetched.json"
FORMAT = 1


class UnreadableLedgerError(PreconditionError):
    """The kept pages cannot be replayed."""


@dataclass(frozen=True)
class Fetched:
    file: str  # the page's logical name in raw/
    url: str  # as requested
    final: str  # after redirects; the page's source URL


@dataclass
class Ledger:
    strategy: str  # the crawler whose extractor reads these pages
    fetch_lost: int = 0  # requests that failed, so no page was kept
    pages: list[Fetched] = field(default_factory=list)


def write_ledger(raw_dir: Path, ledger: Ledger) -> None:
    atomic_write_json(raw_dir / LEDGER_NAME, {"format": FORMAT, **asdict(ledger)})


def read_ledger(raw_dir: Path) -> Ledger | None:
    """The ledger, or None for a raw without one.

    Raises:
        UnreadableLedgerError: the ledger exists but cannot be read, so the pages cannot be replayed.
    """
    path = raw_dir / LEDGER_NAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fmt = data["format"]
        pages = [Fetched(str(p["file"]), str(p["url"]), str(p["final"])) for p in data["pages"]]
        ledger = Ledger(str(data["strategy"]), int(data["fetch_lost"]), pages)
    except (ValueError, KeyError, TypeError) as exc:
        raise UnreadableLedgerError(f"{path} is unreadable ({exc})") from None
    if fmt != FORMAT:
        raise UnreadableLedgerError(f"{path} is ledger format {fmt!r}, not {FORMAT}")
    return ledger
