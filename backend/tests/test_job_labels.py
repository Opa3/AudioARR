"""Every background job has a name in the web UI, not just its dotted key."""

import re
from pathlib import Path

from fastapi import FastAPI

LABELS = Path(__file__).parents[2] / "frontend" / "src" / "lib" / "system" / "labels.ts"


async def test_every_job_has_a_label(app: FastAPI) -> None:
    labelled = set(re.findall(r"'([a-z0-9_.]+)': 'system\.job\.", LABELS.read_text("utf-8")))
    registry = app.state.job_registry
    jobs = set(registry.kinds) | {recurring.name for recurring in registry.recurring}

    assert len(jobs) > 30, "the registry is no longer filled at startup"
    assert sorted(jobs - labelled) == []
