"""The dashboard: its API on every server, and one click-through in a real browser."""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager

import pytest
import redis
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import expect, sync_playwright

from redis_doctor.config import Config
from redis_doctor.gui.server import create_app

from .conftest import changes_nothing, finding_ids
from .servers import IMAGES, free_ports, server, wait_for

BINARY = r"bin:\xff"  # how b"bin:\xff" is shown


def _seed(client: redis.Redis) -> None:
    pipe = client.pipeline()
    pipe.set("text", "hello", ex=3600)
    pipe.set(b"bin:\xff", b"\xfe")
    pipe.hset("hash", mapping={"name": "ann"})
    pipe.rpush("list", "first", "second", "last")
    pipe.sadd("set", "a", "b")
    pipe.zadd("zset", {"ann": 1.5})
    pipe.xadd("stream", {"n": 1}, id="1-1")
    pipe.set("big:text", "y" * 5000)
    pipe.set("huge:text", "z" * 1_000_001)
    pipe.hset("big:hash", mapping={f"field{i}": i for i in range(1500)})
    pipe.rpush("big:list", *range(1500))
    pipe.sadd("big:set", *range(1500))
    pipe.zadd("big:zset", {f"member{i}": i for i in range(1500)})
    for i in range(20):
        pipe.set(f"lock:{i}", 1)
    pipe.execute()


@contextmanager
def _seeded(kind: str):
    with server(kind) as port:
        client = redis.Redis(port=port)
        wait_for(client.ping, kind)
        _seed(client)
        client.close()
        yield f"redis://localhost:{port}"


@pytest.fixture(scope="module", params=IMAGES)
def url(request):
    with _seeded(request.param) as url:
        yield url


def _config(tmp_path) -> Config:
    config = Config()
    config.history.path = str(tmp_path / "history.db")
    config.suppress.path = str(tmp_path / "suppressions.db")
    return config


@pytest.fixture
def api(url, tmp_path):
    """Call the dashboard's API for the current server."""
    client = TestClient(create_app(_config(tmp_path)))

    def call(path: str, **body) -> dict:
        reply = client.post(path, json={"target": url, **body})
        assert reply.status_code == 200, reply.text
        return reply.json()

    call.get = lambda path: client.get(path).json()
    return call


def test_analyze_stores_the_report(api, url):
    info = redis.Redis.from_url(url, decode_responses=True).info("server")
    report = api("/api/analyze")

    assert report["skipped"] == []
    name = report["server"]["server_name"]
    assert info[f"{name.lower()}_version"].endswith(report["server"]["server_version"])
    assert "ttl.locks_without_ttl" in finding_ids(report)

    [row] = api.get("/api/reports")
    assert (row["id"], row["health_score"]) == (report["id"], report["health_score"])
    assert api.get(f"/api/reports/{report['id']}")["findings"] == report["findings"]


def test_muted_finding_is_not_scored(api):
    before = api("/api/analyze")
    # The call sends the target as the user typed it, without the db.
    api("/api/suppressions", finding_id="ttl.locks_without_ttl")
    after = api("/api/analyze")
    assert finding_ids(before) - finding_ids(after) == {"ttl.locks_without_ttl"}
    assert [f["id"] for f in after["suppressed"]] == ["ttl.locks_without_ttl"]


def test_explore_lists_every_key(api):
    keys, cursor = {}, 0
    while True:
        page = api("/api/explore/scan", cursor=cursor, count=5)
        keys |= {k["key"]: k for k in page["keys"]}
        cursor = page["cursor"]
        if page["complete"]:
            break
    assert len(keys) == 33
    assert all(k["memory"] is not None and k["type"] != "none" for k in keys.values())
    assert (keys["big:hash"]["type"], keys["big:hash"]["size"]) == ("hash", 1500)
    assert keys[BINARY]["size"] == 1
    assert 0 < keys["text"]["ttl"] <= 3600

    matched = api("/api/explore/scan", match="big:*")["keys"]
    assert {k["key"] for k in matched} == {
        f"big:{t}" for t in ("text", "hash", "list", "set", "zset")
    }


@pytest.mark.parametrize("full", [False, True], ids=["peek", "full"])
def test_explore_opens_every_type(api, full):
    def preview(key):
        detail = api("/api/explore/key", key=key, full=full)
        assert detail["exists"] and detail["memory"] is not None
        assert detail["truncated"] == (key == "list" and not full)
        return detail["preview"]

    assert preview("text") == "hello"
    assert preview(BINARY) == r"\xfe"
    assert preview("hash") == {"name": "ann"}
    assert sorted(preview("set")) == ["a", "b"]
    [(member, score)] = preview("zset")
    assert (member, float(score)) == ("ann", 1.5)
    assert preview("stream") == [{"id": "1-1", "fields": {"n": "1"}}]
    ends = {"head": "first", "tail": "last"}
    assert preview("list") == (["first", "second", "last"] if full else ends)


def test_explore_caps_large_values(api):
    def opened(key, full):
        detail = api("/api/explore/key", key=key, full=full)
        assert detail["truncated"]
        return detail["preview"]

    for key in ("big:hash", "big:set", "big:zset"):
        assert 0 < len(opened(key, full=False)) <= 25
        assert len(opened(key, full=True)) == 1000
    assert len(opened("big:list", full=True)) == 1000
    assert len(opened("big:text", full=False)) == 4096
    assert "too large" in opened("huge:text", full=True)["note"]


def test_browsing_changes_nothing(api, url):
    whole_value_reads = {"get", "hgetall", "smembers", "zrange", "lrange"}

    def browse(full):
        api("/api/analyze")
        api("/api/explore/functions", full=full)
        for key in api("/api/explore/scan")["keys"]:
            api("/api/explore/key", key=key["key"], full=full)

    with changes_nothing(url) as used:
        browse(full=False)
    assert not whole_value_reads & set(used)
    with changes_nothing(url) as used:
        browse(full=True)
    assert whole_value_reads <= set(used)


@contextmanager
def _dashboard(config: Config):
    [port] = free_ports(1)
    app = uvicorn.Server(uvicorn.Config(create_app(config), port=port, log_level="warning"))
    thread = threading.Thread(target=app.run, daemon=True)
    thread.start()
    try:
        wait_for(lambda: app.started, "dashboard")
        yield f"http://127.0.0.1:{port}"
    finally:
        app.should_exit = True
        thread.join(10)


@pytest.mark.parametrize("kind", ["redis-8", "dragonfly"])
def test_click_through(kind, tmp_path):
    with (
        _seeded(kind) as url,
        _dashboard(_config(tmp_path)) as address,
        sync_playwright() as playwright,
    ):
        browser = playwright.chromium.launch()
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

        page.goto(address)
        page.get_by_label("Redis target").fill(url)
        page.get_by_role("button", name="Analyze").click()
        name = "Dragonfly" if kind == "dragonfly" else "Redis"
        expect(page.locator("#hero")).to_contain_text(re.compile(rf"{name} \d+\.\d+"))
        expect(page.locator("#findings")).to_contain_text("ttl.locks_without_ttl")
        ttl = page.locator(".bar").filter(has_text=re.compile("^ttl"))
        expect(ttl).to_contain_text(re.compile(r"−15\s*1 critical"))

        page.get_by_role("button", name="Explore").click()
        page.get_by_role("button", name="Scan", exact=True).click()
        expect(page.locator("#explore-status")).to_contain_text("33 keys")
        for key, content in ((BINARY, r"\xfe"), ("hash", "ann")):
            page.locator(".kname").get_by_text(key, exact=True).click()
            expect(page.locator("#explore-detail")).to_contain_text(content)

        browser.close()
        assert errors == []
