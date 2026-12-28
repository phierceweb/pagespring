"""CLI commands on manuals named by slug: changes, freeze, unfreeze.

Registered on the app in ``cli.py``.
"""

import typer
from pw_foundation.exceptions import InvalidInputError, PreconditionError

from pagespring.changes import Compared, read_changes
from pagespring.freeze import freeze_slugs, unfreeze_slugs


def changes(
    slug: str = typer.Argument(..., help="Slug under incoming/ whose last change to show."),
) -> None:
    """Show what changed the last time a refresh or an ingest replaced a manual: pages new, gone
    and edited (largest edit first), with how many words each edit added and removed."""
    try:
        folded, record = read_changes(slug)
    except (InvalidInputError, PreconditionError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from None
    replaced = f"{folded}: replaced {record['compared_at'][:10]}."
    if "reason" in record:
        typer.echo(f"{replaced} Not compared: {record['reason']}")
        return
    for line in _change_lines(replaced, record):
        typer.echo(line)


def _number(n: int | None) -> str:
    return "an unknown number of" if n is None else str(n)


def _pages(n: int | None) -> str:
    return f"{_number(n)} page{'' if n == 1 else 's'}"


def _change_lines(replaced: str, record: Compared) -> list[str]:
    was, now = record["was"], record["now"]
    staged = f"staged {(was['ingested_at'] or '')[:10] or 'on an unknown date'} by {was['normalized_by']}"
    lines = [f"{replaced} Was {_pages(was['pages'])} ({staged}), now {_number(now['pages'])}."]
    lines += [*record["notes"], ""]
    for name, refs in (("new", record["new"]), ("gone", record["gone"])):
        lines += [f"{name} ({len(refs)})", *(f"  {ref['title']}" for ref in refs)]
    edited = record["edited"]
    lines.append(f"edited ({len(edited)}){', largest first:' if len(edited) > 1 else ''}")
    sizes = [(f"+{e['added']}", f"\N{MINUS SIGN}{e['removed']}") for e in edited]
    wide = [max((len(size[side]) for size in sizes), default=0) for side in (0, 1)]
    for (added, removed), e in zip(sizes, edited, strict=True):
        size = f"{added:>{wide[0]}}  {removed:>{wide[1]}}"
        lines.append(f'  {size}  {e["title"]} — "{e["was"]}" → "{e["now"]}"')
    moved = f" ({record['moved']} at a new address)" if record["moved"] else ""
    lines.append(f"{_pages(record['same'])} the same{moved}")
    return lines


def freeze(
    slugs: list[str] = typer.Argument(..., help="Slugs under incoming/ to freeze."),
    reason: str = typer.Option(
        ..., "--reason", help="Why, such as '404 since 2026-12-01'; refresh repeats it."
    ),
) -> None:
    """Mark manuals that refresh must leave alone, such as one whose source is gone. The mark
    stays through a re-ingest from the same source; unfreeze removes it."""
    try:
        frozen = freeze_slugs(slugs, reason=reason)
    except (InvalidInputError, PreconditionError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from None
    for slug in frozen:
        typer.echo(f"{slug}: frozen")


def unfreeze(
    slugs: list[str] = typer.Argument(..., help="Slugs under incoming/ to unfreeze."),
) -> None:
    """Remove the freeze mark, so refresh checks the manuals again."""
    try:
        outcomes = unfreeze_slugs(slugs)
    except (InvalidInputError, PreconditionError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from None
    for slug, was_frozen in outcomes:
        typer.echo(f"{slug}: {'no longer frozen' if was_frozen else 'not frozen'}")
