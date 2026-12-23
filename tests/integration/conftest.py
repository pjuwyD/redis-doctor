from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from redis_doctor.cli import app


def pytest_collection_modifyitems(items):
    for item in items:
        if Path(__file__).parent in item.path.parents:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def doctor():
    """Run a redis-doctor command and return its JSON report."""

    def run(*args: str, exit_code: int = 0) -> dict:
        result = CliRunner().invoke(app, [*args, "--format", "json"])
        assert result.exit_code == exit_code, result.output
        return json.loads(result.stdout) if exit_code < 3 else {"error": result.output}

    return run


def finding_ids(report: dict) -> set[str]:
    return {f["id"] for f in report["findings"]}
