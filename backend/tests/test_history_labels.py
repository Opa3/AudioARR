"""Every kind of history event has a name in the web UI, not just its dotted key."""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import audioarr
from audioarr.db.models import M4bStatus

LABELS = Path(__file__).parents[2] / "frontend" / "src" / "lib" / "wishes" / "labels.ts"

# Where the kind sits among the arguments of the functions that write an event.
RECORDERS = {"record": 1, "_record": 2, "note": 2, "_event": 1, "ebook_event": 1}


def _kinds(argument: ast.expr) -> Iterator[str]:
    match argument:
        case ast.Constant(value=str(value)) if "." in value:
            yield value
        case ast.IfExp(body=body, orelse=orelse):
            yield from _kinds(body)
            yield from _kinds(orelse)
        case ast.JoinedStr(values=[ast.Constant(value="m4b."), *_]):
            # ``finish`` writes no event for a skipped conversion.
            yield from (f"m4b.{status.value}" for status in M4bStatus if status.value in _FINISHED)


_FINISHED = {"completed", "failed", "cancelled"}


def _recorded() -> set[str]:
    kinds: set[str] = set()
    for path in Path(audioarr.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            position = RECORDERS.get(name or "")
            if position is not None and len(node.args) > position:
                kinds.update(_kinds(node.args[position]))
    return kinds


def test_every_recorded_event_has_a_label() -> None:
    labelled = set(re.findall(r"'([a-z0-9_]+\.[a-z0-9_]+)': 'history\.event\.", LABELS.read_text()))
    recorded = _recorded()

    assert len(recorded) > 60, "the scan no longer finds the record() calls"
    assert sorted(recorded - labelled) == []
