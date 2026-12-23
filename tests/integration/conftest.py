from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
import redis
from typer.testing import CliRunner

from redis_doctor.cli import app


def pytest_collection_modifyitems(items):
    for item in items:
        if Path(__file__).parent in item.path.parents:
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def doctor(tmp_path_factory):
    """Run a redis-doctor command and return its JSON output."""
    # Keeps the developer's own muted findings out of the tests.
    env = {"HOME": str(tmp_path_factory.mktemp("home"))}

    def run(*args: str, exit_code: int = 0) -> dict:
        result = CliRunner().invoke(app, [*args, "--format", "json"], env=env)
        assert result.exit_code == exit_code, result.output
        out = result.stdout
        return json.loads(out) if out.startswith("{") else {"error": result.output}

    return run


def finding_ids(report: dict) -> set[str]:
    return {f["id"] for f in report["findings"]}


def _snapshot(client: redis.Redis):
    keys = sorted(client.scan_iter())
    return client.config_get("*"), [(k, client.type(k), client.dump(k)) for k in keys]


def _is_write(client: redis.Redis, command: str) -> bool:
    [info] = client.execute_command("COMMAND", "INFO", command) or [None]
    return info is not None and any("write" in str(flag) for flag in info[2])


@contextmanager
def changes_nothing(url: str) -> Iterator[list[str]]:
    """Check that the block leaves the server as it was. Yields the commands it used."""
    # DUMP replies are binary, so this client must not decode.
    client = redis.Redis.from_url(url)
    # redis-py cannot parse the reply for a command the server does not know.
    client.set_response_callback("COMMAND", lambda reply, **_: reply)
    used: list[str] = []
    before = _snapshot(client)
    client.config_resetstat()
    yield used
    used += [name.removeprefix("cmdstat_") for name in client.info("commandstats")]
    assert _snapshot(client) == before
    assert _is_write(client, "set")
    assert [name for name in used if _is_write(client, name.split(" ")[0])] == []
    client.close()
