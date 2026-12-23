"""A single server of every supported kind, with data that has known problems."""

from __future__ import annotations

import pytest
import redis

from .conftest import finding_ids
from .servers import IMAGES, server, wait_for


def _seed(client: redis.Redis) -> None:
    pipe = client.pipeline()
    for i in range(20):
        pipe.set(f"lock:{i}", 1)
        pipe.set(f"cache:{i}", "x", ex=3600)
        pipe.xadd("events", {"n": i})
    pipe.hset("user:1", mapping={"name": "a"})
    pipe.rpush("jobs", 1, 2, 3)
    pipe.sadd("tags", "a", "b")
    pipe.zadd("board", {"a": 1})
    pipe.xgroup_create("events", "workers", id="0")
    pipe.execute()
    client.xreadgroup("workers", "w1", {"events": ">"}, count=4)
    client.config_set("slowlog-log-slower-than", 0)
    client.keys("*")
    client.config_set("slowlog-log-slower-than", 10000)


@pytest.fixture(scope="module", params=IMAGES)
def target(request):
    with server(request.param) as port:
        client = redis.Redis(port=port, decode_responses=True)
        wait_for(client.ping, request.param)
        _seed(client)
        yield f"redis://localhost:{port}", client
        client.close()


def test_analyze_runs_every_module(target, doctor):
    url, client = target
    report = doctor("analyze", url)

    assert report["skipped"] == []
    assert report["server"]["redis_version"] == client.info("server")["redis_version"]
    assert report["server"]["total_keys"] == 45
    assert report["stats"]["keyspace"]["type_distribution"] == {
        "string": 40,
        "hash": 1,
        "list": 1,
        "set": 1,
        "zset": 1,
        "stream": 1,
    }


def test_analyze_finds_the_seeded_problems(target, doctor):
    url, _ = target
    found = finding_ids(doctor("analyze", url))
    assert {"ttl.locks_without_ttl", "slowlog.dangerous_command", "security.no_auth"} <= found
    assert (
        not {"replication.link_down", "persistence.rdb_failed", "server.evictions_occurring"}
        & found
    )


def test_stream_groups(target, doctor):
    url, client = target
    [stream] = doctor("analyze", url)["stats"]["streams"]
    [group] = stream["groups"]
    assert (stream["name"], stream["length"]) == ("events", 20)
    assert (group["name"], group["pending"]) == ("workers", 4)
    assert group["consumer_list"][0]["name"] == "w1"
    # Redis reports the lag since 7.0.
    old = client.info("server")["redis_version"].startswith("6.")
    assert group["lag"] == (None if old else 16)


@pytest.mark.parametrize(
    "command", [["scan-keys"], ["inspect-clients"], ["config-check"], ["inspect-stream", "events"]]
)
def test_other_commands(target, doctor, command):
    url, _ = target
    name, *args = command
    assert doctor(name, url, *args)["skipped"] == []


def _snapshot(client: redis.Redis):
    keys = sorted(client.scan_iter())
    return client.config_get("*"), [(k, client.type(k), client.dump(k)) for k in keys]


def _is_write(client: redis.Redis, command: str) -> bool:
    [info] = client.execute_command("COMMAND", "INFO", command).values()
    return any("write" in str(flag) for flag in info["flags"])


def test_analyze_changes_nothing(target, doctor):
    url, _ = target
    # DUMP replies are binary, so this client must not decode.
    raw = redis.Redis.from_url(url)
    before = _snapshot(raw)
    raw.config_resetstat()
    doctor("analyze", url)
    used = [name.removeprefix("cmdstat_") for name in raw.info("commandstats")]

    assert _snapshot(raw) == before
    assert "scan" in used
    assert _is_write(raw, "set")
    assert [name for name in used if _is_write(raw, name.split(" ")[0])] == []
    raw.close()


def test_restricted_user_skips_modules(target, doctor):
    url, client = target
    client.execute_command("ACL", "SETUSER", "limited", "on", ">pw", "~*", "+ping", "+info")
    try:
        report = doctor("analyze", url.replace("//", "//limited:pw@"))
    finally:
        client.execute_command("ACL", "DELUSER", "limited")
    skipped = {s["module"] for s in report["skipped"]}
    assert {"keyspace", "slowlog", "clients"} <= skipped
    assert "info" not in skipped


def test_wrong_password_exits_3(target, doctor):
    url, _ = target
    error = doctor("analyze", url.replace("//", "//nobody:wrong@"), exit_code=3)["error"]
    assert "Authentication failed" in error


def test_binary_key_is_measured(target, doctor):
    url, client = target
    client.xadd(b"bin:\xff", {"n": 1})
    try:
        report = doctor("analyze", url)
        stream = doctor("inspect-stream", url, r"bin:\xff")
    finally:
        client.delete(b"bin:\xff")
    assert report["skipped"] == stream["skipped"] == []
    [key] = [k for k in report["stats"]["keyspace"]["sampled_keys"] if k["key"] == r"bin:\xff"]
    assert key["type"] == "stream" and key["memory"] and key["size"] == 1
    assert r"bin:\xff" in [s["name"] for s in report["stats"]["streams"]]
    assert stream["stats"]["streams"][0]["length"] == 1


def test_server_name_and_version(target, doctor):
    url, client = target
    server, info = doctor("analyze", url, "--only", "server")["server"], client.info("server")
    own = [n for n in ("Valkey", "Dragonfly") if f"{n.lower()}_version" in info]
    assert server["server_name"] == (own[0] if own else "Redis")
    assert info[f"{server['server_name'].lower()}_version"].endswith(server["server_version"])
    assert server["server_version"][0].isdigit()
