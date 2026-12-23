"""Fleet runs, diffs and the terminal UI against real servers."""

from __future__ import annotations

import asyncio
import html
import json

import pytest
import redis

from redis_doctor.config import Config
from redis_doctor.connection import connect, parse_target
from redis_doctor.pipeline import run_pipeline
from redis_doctor.tui.app import PANELS, RedisDoctorTUI

from .conftest import finding_ids
from .servers import free_ports, server, wait_for


@pytest.fixture
def start():
    """Start Redis 8 servers with a few harmless keys each."""
    running = []

    def run() -> tuple[str, redis.Redis]:
        context = server("redis-8")
        port = context.__enter__()
        running.append(context)
        client = redis.Redis(port=port, decode_responses=True)
        wait_for(client.ping, "redis-8")
        client.mset({name: 1 for name in ("ann", "bob", "eve", "joe", "kim")})
        return f"redis://localhost:{port}", client

    yield run
    for context in running:
        context.__exit__(None, None, None)


def _add_locks(client: redis.Redis) -> None:
    client.mset({f"lock:{i}": 1 for i in range(20)})


def test_fleet(start, doctor, tmp_path):
    (healthy, _), (broken, client) = start(), start()
    _add_locks(client)
    down = f"redis://localhost:{free_ports(1)[0]}"

    def run(exit_code: int, **targets: str) -> dict:
        path = tmp_path / "fleet.yml"
        entries = [{"name": name, "url": url} for name, url in targets.items()]
        path.write_text(json.dumps({"targets": entries}))  # JSON is valid YAML
        args = ["--fleet", str(path), "--only", "ttl", "--fail-on", "critical"]
        instances = doctor("analyze", *args, exit_code=exit_code)["instances"]
        return {i["name"]: i for i in instances}

    result = run(3, healthy=healthy, broken=broken, down=down)
    assert finding_ids(result["healthy"]["report"]) == set()
    assert "ttl.locks_without_ttl" in finding_ids(result["broken"]["report"])
    assert "Could not connect" in result["down"]["error"]

    run(2, healthy=healthy, broken=broken)
    run(0, healthy=healthy)


def test_diff_shows_the_new_problem(start, doctor, tmp_path):
    url, client = start()
    paths = [tmp_path / "before.json", tmp_path / "after.json"]
    for path in paths:
        path.write_text(json.dumps(doctor("analyze", url, "--only", "ttl")))
        _add_locks(client)

    diff = doctor("diff", *map(str, paths))
    assert [f["id"] for f in diff["added"]] == ["ttl.locks_without_ttl"]
    assert diff["removed"] == []
    assert diff["score_delta"] < 0


def test_terminal_ui_fills_every_panel(start):
    url, client = start()
    _add_locks(client)
    client.xadd("events", {"n": 1})
    expected = {
        "Health": "Redis 8.",
        "Keys": "lock",
        "Streams": "events",
    }

    def analyze():
        safe = connect(parse_target(url))
        try:
            return run_pipeline(safe, Config())
        finally:
            safe.close()

    async def scenario():
        app = RedisDoctorTUI(analyze, target=url)
        async with app.run_test(size=(140, 60)) as pilot:
            for _ in range(200):
                if app.report:
                    break
                await pilot.pause(0.05)
            assert app.report is not None and app.report.skipped == []
            for index, (name, _render) in enumerate(PANELS):
                assert app.panel_index == index
                await pilot.pause()
                screen = html.unescape(app.export_screenshot()).replace("\xa0", " ")
                assert "render error" not in screen, name
                assert "Running analysis" not in screen, name
                assert expected.get(name, "") in screen, name
                await pilot.press("down")

    asyncio.run(scenario())
