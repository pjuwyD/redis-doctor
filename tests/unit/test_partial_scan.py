"""What a run finds, and says, when the sample does not cover the whole database."""

import io
import json
import re

import pytest
import redis
from rich.console import Console
from typer.testing import CliRunner

from redis_doctor import cli
from redis_doctor.collectors import keyspace
from redis_doctor.config import Config
from redis_doctor.output import markdown, terminal
from redis_doctor.pipeline import run_pipeline
from redis_doctor.tui.panels import health


@pytest.fixture
def big_db(safe_fake, monkeypatch):
    pipe_commands = safe_fake.pipe

    def with_memory(commands):
        """fakeredis has no MEMORY USAGE."""
        replies = pipe_commands(commands)
        return [100 if c[0] == "MEMORY" else r for c, r in zip(commands, replies, strict=True)]

    monkeypatch.setattr(safe_fake, "pipe", with_memory)
    pipe = safe_fake.client.pipeline()
    for i in range(300):
        pipe.set(f"cache:{i}", "x")
        pipe.hset(f"small:{i}", "f", 1)
    pipe.hset("large", mapping={f"f{i}": i for i in range(12_000)})
    pipe.hset("ignored:large", mapping={f"f{i}": i for i in range(12_000)})
    for i in range(130):
        for n in range(1 + i // 100):
            pipe.xadd(f"events:{i}", {"n": n})
    pipe.execute()
    return safe_fake


def _run(safe, only=("bigkey", "streams"), **scan):
    config = Config()
    config.ignore.keys = ["ignored:*"]
    config.scan = config.scan.model_copy(update={"sample_size": 10, "count": 10} | scan)
    return run_pipeline(safe, config, only=list(only))


def _text(report):
    console = Console(width=200, record=True, file=io.StringIO())
    terminal.render(report, console)
    return console.export_text()


def _tui_text(report):
    console = Console(width=200, record=True, file=io.StringIO())
    console.print(health.render(report, None, False))
    return console.export_text()


def _reasons(report):
    return {p.module: p.reason for p in report.partial}


def test_finds_collections_and_streams_outside_the_sample(big_db):
    report = _run(big_db)
    assert [f.affected for f in report.findings if f.id == "bigkey.large_collection"] == [["large"]]
    assert report.stats["overview"]["streams"]["count"] == 130
    lengths = [s["length"] for s in report.stats["streams"]]
    assert len(lengths) == 100 and lengths[:30] == [2] * 30


def test_shares_use_only_the_sample(big_db):
    stats = _run(big_db).stats["keyspace"]
    assert stats["scanned"] == 10
    assert sum(stats["type_distribution"].values()) == 10


def test_says_what_was_partly_checked(big_db):
    report = _run(big_db)
    reasons = _reasons(report)
    assert set(reasons) == {"bigkey", "streams"}
    assert re.match(r"checked 10 of about 732 keys, and every collection", reasons["bigkey"])
    assert reasons["streams"] == "inspected the 100 longest of 130 streams"
    assert not report.complete
    assert "checked 10 of about 732 keys" in _text(report)
    assert "checked 10 of about 732 keys" in _tui_text(report)
    assert "- **bigkey**: checked 10 of about 732 keys" in markdown.render_markdown(report)


def test_complete_scan_is_complete(big_db):
    big_db.client.delete(*[f"events:{i}" for i in range(100)])
    report = _run(big_db, sample_size=1000, count=1000)
    assert report.partial == [] and report.complete


def test_time_limit_is_reported(big_db):
    report = _run(big_db, max_seconds=0.000001)
    assert "not every stream, hash, zset, set, list" in _reasons(report)["bigkey"]
    assert _reasons(report)["streams"] == "not all keys were searched"
    assert "found, not all keys were searched" in _text(report)


def test_server_without_scan_type(big_db, monkeypatch):
    execute = big_db.execute

    def old_server(command, *args):
        if command == "SCAN" and "TYPE" in args:
            raise redis.ResponseError("syntax error")
        return execute(command, *args)

    monkeypatch.setattr(big_db, "execute", old_server)
    report = _run(big_db)
    assert report.skipped == []
    assert set(_reasons(report)) == {"bigkey", "streams"}


def test_failed_lookups_are_reported(big_db, monkeypatch):
    pipe = big_db.pipe

    def no_hlen(commands):
        replies = pipe(commands)
        denied = redis.ResponseError("NOPERM no permission for hlen")
        return [denied if c[0] == "HLEN" else r for c, r in zip(commands, replies, strict=True)]

    monkeypatch.setattr(big_db, "pipe", no_hlen)
    report = _run(big_db)
    assert not report.complete
    assert any("NOPERM" in s.reason for s in report.skipped)


def test_ttl_is_read_only_for_kept_keys(big_db, monkeypatch):
    big_db.client.expire("large", 1000)
    pipe, looked_up = big_db.pipe, []

    def spy(commands):
        looked_up.extend(c[1] for c in commands if c[0] == "TTL")
        return pipe(commands)

    monkeypatch.setattr(big_db, "pipe", spy)
    report = _run(big_db, only=["bigkey", "types"])
    [large] = [k for k in report.stats["keyspace"]["sampled_keys"] if k["key"] == "large"]
    assert 0 < large["ttl"] <= 1000
    # The sample, the large hash and the 100 longest streams, not the 300 small hashes.
    assert len(looked_up) <= 10 + 1 + 100


def test_full_scan_uses_small_pipelines(big_db, monkeypatch):
    monkeypatch.setattr(keyspace, "ENRICH_BATCH", 50)
    pipe, sizes = big_db.pipe, []
    monkeypatch.setattr(big_db, "pipe", lambda cmds: sizes.append(len(cmds)) or pipe(cmds))
    report = _run(big_db, sample_size=1000, count=1000)
    assert max(sizes) == 150
    assert report.stats["keyspace"]["type_distribution"] == {
        "string": 300,
        "hash": 301,
        "stream": 130,
    }
    assert [f.affected for f in report.findings if f.id == "bigkey.large_collection"] == [["large"]]


def test_header_names_the_server_without_the_server_module(big_db):
    assert _run(big_db).server.redis_version == _run(big_db, only=["server"]).server.redis_version


@pytest.fixture
def analyze(big_db, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "connect", lambda target: big_db)
    monkeypatch.setattr(big_db, "close", lambda: None)
    fleet = tmp_path / "fleet.yml"
    fleet.write_text("targets: [{name: a, url: 'redis://a'}, {name: b, url: 'redis://b'}]")

    def run(*args, fleet_run=False):
        target = ["--fleet", str(fleet)] if fleet_run else ["redis://x"]
        size = ["--sample-size", "10", "--scan-count", "10", "--format", "json"]
        return CliRunner().invoke(cli.app, ["analyze", *target, *size, *args])

    return run


@pytest.mark.parametrize("fleet_run", [False, True])
@pytest.mark.parametrize(
    "args, code",
    [
        (["--only", "bigkey", "--fail-on", "critical"], 0),
        (["--only", "bigkey", "--fail-on", "critical", "--require-complete"], 6),
        (["--only", "bigkey", "--require-complete"], 6),
        (["--only", "bigkey", "--require-complete", "--no-fail"], 0),
        # A finding matters more than the gap.
        (["--only", "bigkey", "--fail-on", "warning", "--require-complete"], 1),
        (["--only", "server", "--require-complete"], 0),
    ],
)
def test_require_complete(analyze, fleet_run, args, code):
    result = analyze(*args, fleet_run=fleet_run)
    assert result.exit_code == code, result.output
    assert ("incomplete (redis://" in result.stderr) == (code == 6)
    json.loads(result.stdout)
