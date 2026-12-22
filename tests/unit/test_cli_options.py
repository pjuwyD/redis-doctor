"""CLI and config options that must actually change what a run does."""

from __future__ import annotations

import json

import fakeredis
import pytest
from typer.testing import CliRunner

from redis_doctor import cli
from redis_doctor.analyzers.sentinel_rules import analyze_sentinel
from redis_doctor.collectors import sentinel
from redis_doctor.config import Config, load_config
from redis_doctor.connection import SafeRedis
from redis_doctor.errors import ConfigError
from redis_doctor.errors import ConnectionError as RDConnectionError
from redis_doctor.pipeline import run_pipeline
from redis_doctor.rule_engine import _OWN_LIMITS, _RULE_THRESHOLDS, _load_default_rules

INFO = {
    "redis_version": "7.4.7",
    "role": "master",
    "connected_slaves": 0,
    "uptime_in_seconds": 9999,
}


class Client(fakeredis.FakeStrictRedis):
    """fakeredis with a chosen INFO reply."""

    info_reply: dict = INFO

    def execute_command(self, *args, **kwargs):
        if args[0] == "INFO":
            return dict(self.info_reply)
        return super().execute_command(*args, **kwargs)


@pytest.fixture
def targets(monkeypatch, tmp_path):
    """Replace connect() with fakes and record the targets it was asked for."""
    monkeypatch.setenv("HOME", str(tmp_path))
    seen = []

    def connect(target):
        seen.append(target)
        if target.host == "down":
            raise RDConnectionError("refused")
        client = Client(server=fakeredis.FakeServer(), decode_responses=True)
        blocked = {"warn": 1, "crit": 100}.get(target.host, 0)
        client.info_reply = INFO | {"blocked_clients": blocked}
        return SafeRedis(client, target)

    monkeypatch.setattr(cli, "connect", connect)
    return seen


def _run(*args):
    return CliRunner().invoke(cli.app, [str(a) for a in args])


def _ids(result):
    return {f["id"] for f in json.loads(result.stdout)["findings"]}


def _fleet(tmp_path, *hosts):
    path = tmp_path / "fleet.yml"
    path.write_text(json.dumps({"targets": [{"name": h, "url": f"redis://{h}"} for h in hosts]}))
    return path


# --- fleet ---


@pytest.mark.parametrize(
    ("hosts", "fail_on", "code"),
    [
        (["ok", "ok"], "warning", 0),
        (["ok", "warn"], "warning", 1),
        (["ok", "warn"], "critical", 0),
        (["crit", "warn"], "critical", 2),
        (["crit", "down"], "critical", 3),
        (["crit", "down"], "none", 0),
    ],
)
def test_fleet_exit_code(targets, tmp_path, hosts, fail_on, code):
    path = _fleet(tmp_path, *hosts)
    result = _run("analyze", "--fleet", path, "--only", "server", "--fail-on", fail_on)
    assert result.exit_code == code, result.output
    assert len(json.loads(result.stdout)["instances"]) == len(hosts)


def test_fleet_honors_no_fail_only_and_config_fail_on(targets, tmp_path):
    cfg = tmp_path / "c.yml"
    cfg.write_text("output: {fail_on: critical}\n")
    args = ("analyze", "--fleet", _fleet(tmp_path, "crit"), "--config", cfg)
    result = _run(*args, "--only", "server")
    assert result.exit_code == 2
    categories = {
        f["category"] for f in json.loads(result.stdout)["instances"][0]["report"]["findings"]
    }
    assert categories == {"server"}
    assert _run(*args, "--no-fail").exit_code == 0


@pytest.mark.parametrize(
    "text",
    ["targets:\n", "- x\n", "targets:\n  - name: a\n", "targets: [{url: a, expect: {x: 1}}]"],
)
def test_bad_fleet_file_is_a_config_error(targets, tmp_path, text):
    path = tmp_path / "f.yml"
    path.write_text(text)
    assert _run("analyze", "--fleet", path).exit_code == 4
    assert targets == []


# --- expectations ---


def test_expect_flags_report_wrong_role_and_missing_replicas(targets):
    base = ("analyze", "redis://ok", "--only", "server,replication", "--format", "json")
    expected = {"server.role_unexpected", "replication.no_replicas"}
    assert not expected & _ids(_run(*base))
    assert expected <= _ids(_run(*base, "--expect-role", "replica", "--expect-replicas"))
    assert not expected & _ids(_run(*base, "--expect-role", "master"))
    assert _run(*base, "--expect-role", "slave").exit_code == 4


def test_replica_matches_the_slave_role_in_info(safe_fake, monkeypatch):
    cfg = Config.model_validate({"expect": {"role": "replica"}})
    reply = INFO | {"role": "slave"}
    monkeypatch.setattr(safe_fake.client, "execute_command", lambda *a: reply)
    report = run_pipeline(safe_fake, cfg, only=["server"])
    assert "server.role_unexpected" not in {f.id for f in report.findings}


def test_fleet_targets_have_their_own_expectations(targets, tmp_path):
    path = tmp_path / "f.yml"
    path.write_text("targets:\n  - {url: a, expect: {role: replica}}\n  - {url: b}\n")
    result = _run("analyze", "--fleet", path, "--only", "server")
    found = [
        "server.role_unexpected" in {f["id"] for f in i["report"]["findings"]}
        for i in json.loads(result.stdout)["instances"]
    ]
    assert found == [True, False]


# --- sampling and timeouts ---


def test_analyze_sampling_flags(targets, monkeypatch):
    seen = {}

    def pipeline(safe, cfg, **kwargs):
        seen["scan"] = cfg.scan
        return run_pipeline(safe, cfg, only=["server"])

    monkeypatch.setattr(cli, "run_pipeline", pipeline)
    assert _run("analyze", "redis://ok", "--sample-size", 7, "--prefix-depth", 3).exit_code == 0
    assert (seen["scan"].sample_size, seen["scan"].prefix_depth) == (7, 3)
    assert seen["scan"].count == 1000


def test_timeout_comes_from_config_unless_a_flag_is_given(targets, tmp_path):
    cfg = tmp_path / "c.yml"
    cfg.write_text("connection: {timeout_seconds: 12}\n")
    args = ("analyze", "redis://ok", "--only", "server", "--config", cfg)
    _run(*args)
    _run(*args, "--socket-timeout", 2)
    _run("analyze", "--fleet", _fleet(tmp_path, "ok"), "--only", "server", "--config", cfg)
    assert [(t.socket_timeout, t.connect_timeout) for t in targets] == [(12, 12), (2, 12), (12, 12)]


def test_dashboard_uses_the_configured_timeout():
    pytest.importorskip("fastapi")
    from redis_doctor.gui.server import _target

    cfg = Config.model_validate({"connection": {"timeout_seconds": 12}})
    target = _target("redis://h", cfg, 2)
    assert (target.socket_timeout, target.connect_timeout, target.db) == (12, 12, 2)


# --- per-rule limits ---


def test_rule_limit_applies_to_that_rule_only():
    from redis_doctor.rule_engine import RuleEngine

    cfg = Config.model_validate(
        {
            "thresholds": {"consumer_idle_warning_seconds": 50},
            "rules": {
                "streams.many_inactive_consumers": {"consumer_idle_warning_seconds": 9},
                "clients.idle_many": {"warning_count": 3},
            },
        }
    )
    engine = RuleEngine.from_config(cfg)
    assert engine.limits("streams.many_inactive_consumers").consumer_idle_warning_seconds == 9
    assert engine.limits("streams.idle_consumer_with_pending").consumer_idle_warning_seconds == 50
    assert engine.limits("clients.idle_many").idle_client_warning_count == 3


def test_rule_limit_changes_the_finding(targets, tmp_path):
    cfg = tmp_path / "c.yml"
    cfg.write_text("rules: {server.blocked_clients: {blocked_client_warning: 5}}\n")
    args = ("analyze", "redis://warn", "--only", "server", "--format", "json")
    assert "server.blocked_clients" in _ids(_run(*args))
    assert "server.blocked_clients" not in _ids(_run(*args, "--config", cfg))


@pytest.mark.parametrize(
    "rule",
    [
        "server.recent_restart: {warning_pct: 1}",
        "memory.high_usage: {waning_pct: 1}",
        "memory.high_usage: {warning_pct: lots}",
    ],
)
def test_rule_limit_without_effect_is_rejected(tmp_path, rule):
    cfg = tmp_path / "c.yml"
    cfg.write_text(f"rules: {{{rule}}}\n")
    with pytest.raises(ConfigError, match="rules"):
        load_config(str(cfg))


def test_limit_tables_name_real_rules():
    assert not (_RULE_THRESHOLDS.keys() | _OWN_LIMITS.keys()) - _load_default_rules().keys()


# --- sentinel ---

MASTER = {"quorum": "2", "failover-timeout": "180000", "num-other-sentinels": "1"}


@pytest.fixture
def sentinels(monkeypatch):
    """Two Sentinels: s1 answers, s2 is down, s3 does not know the master."""
    import redis

    seen = []

    class Node:
        def __init__(self, target):
            self.target = target

        def execute(self, *args):
            if args[0] == "INFO":
                return {"redis_version": "7.4.7", "redis_mode": "sentinel"}
            if self.target.host == "s3":
                raise redis.ResponseError("No such master with that name")
            if args[1] == "MASTER":
                return MASTER
            return ["10.0.0.1", "6379"] if args[1].startswith("GET") else []

        def close(self):
            pass

    def connect(target):
        seen.append(target)
        if target.host == "s2":
            raise RDConnectionError("refused")
        return Node(target)

    monkeypatch.setattr(sentinel, "connect", connect)
    return seen


def _sentinel(*args):
    return _run("analyze-sentinel", "--master-name", "m", "--format", "json", *args)


def test_sentinel_connection_options_and_header(sentinels):
    result = _sentinel(
        *("--sentinel-node", "s1", "--sentinel-node", "s2:26380"),
        *("--username", "doc", "--password", "pw", "--tls", "--tls-ca-cert", "ca.crt"),
    )
    assert result.exit_code == 0, result.output
    assert [(t.host, t.port) for t in sentinels] == [("s1", 26379), ("s2", 26380)]
    t = sentinels[0]
    assert (t.username, t.password, t.tls, t.tls_ca_cert) == ("doc", "pw", True, "ca.crt")
    report = json.loads(result.stdout)
    assert report["server"]["redis_version"] == "7.4.7"
    assert report["server"]["role"] == "sentinel"
    assert "s2:26380" in report["skipped"][0]["reason"]
    assert "sentinel.failover_timeout_unusual" not in _ids(result)


def test_sentinel_password_wins(sentinels):
    _sentinel("--sentinel-node", "s1", "--password", "a", "--sentinel-password", "b")
    assert sentinels[0].password == "b"


@pytest.mark.parametrize("node", ["s2", "s3"])
def test_no_answer_from_any_sentinel_is_an_error(sentinels, node):
    assert _sentinel("--sentinel-node", node).exit_code == 3


def test_raised_failover_timeout_is_reported():
    topo = sentinel.SentinelTopology(master_name="m", failover_timeout_ms=180_000)
    assert analyze_sentinel(topo, Config()) == []
    topo.failover_timeout_ms += 1
    assert [f.id for f in analyze_sentinel(topo, Config())] == ["sentinel.failover_timeout_unusual"]


# --- cluster ---


def test_cluster_report_shows_the_server(targets, monkeypatch):
    replies = {
        "INFO": INFO | {"cluster_enabled": 1, "redis_mode": "cluster"},
        "CLUSTER INFO": "cluster_state:ok\ncluster_slots_assigned:16384\n",
        "CLUSTER NODES": "",
    }

    class Node(Client):
        def execute_command(self, *args, **kwargs):
            return replies[" ".join(args[:2]) if args[0] == "CLUSTER" else args[0]]

    def connect(target):
        targets.append(target)
        return SafeRedis(Node(), target)

    monkeypatch.setattr(cli, "connect", connect)
    result = _run("analyze-cluster", "redis://h", "--username", "doc", "--format", "json")
    server = json.loads(result.stdout)["server"]
    assert (server["redis_version"], server["redis_mode"]) == ("7.4.7", "cluster")
    assert targets[0].username == "doc"
