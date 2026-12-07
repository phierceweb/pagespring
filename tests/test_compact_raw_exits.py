"""compact-raw's exit codes and order, as docs/usage.md states them, over generated name lists."""

import json
import random
from pathlib import Path

import pytest
from typer.testing import CliRunner

from pagespring import orchestrate
from pagespring.cli import app

SENTENCES = (
    "`compact-raw` exits `2` when given neither a slug nor `--all`. Otherwise it works through the "
    "slugs given, in order, or under `--all` each directory in `incoming/`, in sorted order, "
    "ignoring any slugs given: a name that folds to nothing, a directory's name included, stops it "
    "with exit `2` and leaves the names after it as they were; any other name with no kept `raw/` "
    "under `incoming/`, a mistyped one too, prints as skipped. It exits `0` when every name is "
    "compacted or skipped."
)

FOLDS_TO_NOTHING = ("---", "!!!", "@@", "___", "~~~")
FOLDS_TO_NOTHING_ARGS = ("!!!", "@@", "..", "///")
WITH_RAW = ("alpha", "beta", "gamma", "9th")
NO_RAW = ("bare",)
ARCHIVE = ("arch",)
MISSING = ("nope",)
UNFOLDED = {"Alpha": "alpha", "A.B": None}
CASES = 300


def _build(incoming: Path, dirs: list[str]) -> None:
    for name in dirs:
        d = incoming / name
        d.mkdir(parents=True)
        if name in WITH_RAW + ARCHIVE + ("A.B",):
            (d / "raw").mkdir()
            (d / "raw" / "0000-p.html").write_text("<p>page</p>\n" * 40)
        if name in ARCHIVE:
            (d / "manifest.json").write_text(json.dumps({"pattern": "archive_download"}))


def _gzipped(incoming: Path) -> set[str]:
    return {p.parent.parent.name for p in incoming.glob("*/raw/*.gz")}


def _case(rng: random.Random) -> tuple[list[str], list[str]]:
    """``(directories under incoming/, argv after compact-raw)``."""
    pool = WITH_RAW + NO_RAW + ARCHIVE + FOLDS_TO_NOTHING + ("A.B",)
    dirs = [n for n in pool if rng.random() < (0.25 if n in FOLDS_TO_NOTHING else 0.6)]
    names = [n for n in pool if n not in FOLDS_TO_NOTHING]
    names += [*FOLDS_TO_NOTHING_ARGS, *MISSING, "Alpha"]
    slugs = [rng.choice(names) for _ in range(rng.randint(0, 5))]
    if rng.random() < 0.4:
        return dirs, [*slugs[: rng.randint(0, 2)], "--all"]
    return dirs, slugs


def _check(incoming: Path, dirs: list[str], argv: list[str], out) -> None:
    if not argv:
        assert out.exit_code == 2, out.output
        return
    names = sorted(dirs) if "--all" in argv else argv
    stop = next(
        (i for i, n in enumerate(names) if n in FOLDS_TO_NOTHING + FOLDS_TO_NOTHING_ARGS),
        len(names),
    )
    reached = names[:stop]
    pool = set(WITH_RAW + NO_RAW + ARCHIVE + MISSING + tuple(UNFOLDED))
    printed = [line for line in out.output.splitlines() if line.split(": ")[0] in pool]

    assert out.exit_code == (2 if stop < len(names) else 0), (argv, out.output)
    assert [line.split(": ")[0] for line in printed] == reached, (argv, out.output)
    with_raw = {d for d in dirs if d not in NO_RAW + FOLDS_TO_NOTHING}
    for name, line in zip(reached, printed, strict=True):
        if name not in with_raw and UNFOLDED.get(name, name) not in with_raw:
            assert line.startswith(f"{name}: skipped"), (argv, line)
    folded = {UNFOLDED.get(n, n) for n in reached}
    assert _gzipped(incoming) == {n for n in WITH_RAW if n in folded and n in dirs}, argv


def test_the_sentences_are_the_ones_in_usage():
    usage = (Path(__file__).parent.parent / "docs" / "usage.md").read_text(encoding="utf-8")
    assert SENTENCES in usage


def test_each_generated_name_list_exits_and_stops_as_usage_says(tmp_path, monkeypatch):
    rng = random.Random(25)
    for n in range(CASES):
        incoming = tmp_path / str(n) / "incoming"
        monkeypatch.setattr(orchestrate.cfg, "INCOMING_DIR", str(incoming))
        dirs, argv = _case(rng)
        _build(incoming, dirs)

        out = CliRunner().invoke(app, ["compact-raw", *argv])

        _check(incoming, dirs, argv, out)


@pytest.mark.parametrize(
    ("dirs", "argv", "code", "gzipped"),
    [
        (["alpha", "beta"], ["alpha", "!!!", "beta"], 2, {"alpha"}),
        (["---", "alpha"], ["--all"], 2, set()),
        (["9th", "___", "alpha"], ["--all"], 2, {"9th"}),
        (["alpha", "~~~", "beta"], ["--all"], 2, {"alpha", "beta"}),
        (["alpha"], ["nope", "alpha"], 0, {"alpha"}),
        (["alpha"], ["!!!", "nope", "--all"], 0, {"alpha"}),
        ([], ["--all"], 0, set()),
    ],
    ids=[
        "stops-at-a-slug",
        "stops-under-all",
        "stops-midway-under-all",
        "stops-last-under-all",
        "mistyped-is-skipped",
        "slugs-beside-all-ignored",
        "empty-incoming",
    ],
)
def test_the_named_cases(tmp_path, monkeypatch, dirs, argv, code, gzipped):
    incoming = tmp_path / "incoming"
    monkeypatch.setattr(orchestrate.cfg, "INCOMING_DIR", str(incoming))
    _build(incoming, dirs)

    out = CliRunner().invoke(app, ["compact-raw", *argv])

    assert out.exit_code == code, out.output
    assert _gzipped(incoming) == gzipped
