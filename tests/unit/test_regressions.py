"""Regression tests for bugs that only showed up against a real server or in the GUI."""

from __future__ import annotations

import ssl
import sys
from datetime import UTC, datetime
from types import SimpleNamespace

import fakeredis
import pytest
from typer.testing import CliRunner

from redis_doctor import notify as notify_pkg
from redis_doctor.analyzers.security_rules import SecurityAnalyzer
from redis_doctor.analyzers.ttl_rules import TTLAnalyzer
from redis_doctor.cli import app, emit_report
from redis_doctor.collectors.cluster import _parse_nodes
from redis_doctor.collectors.config_values import ConfigValuesCollector
from redis_doctor.collectors.keyspace import KeyspaceData
from redis_doctor.config import Config, NotifyConfig, TTLExpectation
from redis_doctor.connection import (
    RDConnectionError,
    SafeRedis,
    _build_kwargs,
    parse_target,
    redact_url,
)
from redis_doctor.errors import UnsafeCommandError
from redis_doctor.explore import key_detail, scan_page
from redis_doctor.history.diff import diff_reports
from redis_doctor.models.finding import Category, Finding, Severity
from redis_doctor.models.report import Report, ReportSummary
from redis_doctor.models.sample import KeyInfo, KeySample
from redis_doctor.models.server import ServerInfo
from redis_doctor.models.target import RedisTarget
from redis_doctor.rule_engine import RuleEngine


def _report(*findings: Finding) -> Report:
    return Report(
        target="redis://localhost:6379/0",
        generated_at=datetime.now(UTC),
        redis_doctor_version="1.0.0",
        health_score=50,
        summary=ReportSummary(critical=len(findings)),
        server=ServerInfo(),
        findings=list(findings),
    )


def _finding(**evidence) -> Finding:
    return Finding(
        id="streams.high_pending",
        severity=Severity.CRITICAL,
        category=Category.STREAMS,
        title="t",
        explanation="e",
        affected=["orders"],
        evidence=evidence,
    )


# --- connection ---


@pytest.mark.parametrize(
    ("url", "flags", "verify", "ca"),
    [
        ("rediss://h", {}, True, None),
        ("rediss://h", {"tls_ca_cert": "/ca"}, True, "/ca"),
        ("rediss://h?ssl_ca_certs=/ca", {}, True, "/ca"),
        ("rediss://h?ssl_ca_certs=/ca", {"tls_ca_cert": "/flag"}, True, "/flag"),
        ("rediss://h", {"tls_insecure": True}, False, None),
        ("rediss://h?ssl_cert_reqs=none", {}, False, None),
    ],
)
def test_tls_verifies_unless_told_not_to(url, flags, verify, ca):
    kwargs = _build_kwargs(parse_target(url, **flags))
    assert kwargs["ssl_cert_reqs"] == (ssl.CERT_REQUIRED if verify else ssl.CERT_NONE)
    assert kwargs["ssl_check_hostname"] is verify
    assert kwargs["ssl_ca_certs"] == ca


def test_bad_ssl_cert_reqs_is_an_error():
    with pytest.raises(RDConnectionError, match="ssl_cert_reqs"):
        parse_target("rediss://h?ssl_cert_reqs=nope")


@pytest.mark.parametrize(
    ("command", "module", "extra"),
    [("serve", "redis_doctor.gui.server", "[gui]"), ("tui", "redis_doctor.tui.app", "[tui]")],
)
def test_missing_extra_hint_names_the_extra(monkeypatch, command, module, extra):
    monkeypatch.setitem(sys.modules, module, None)
    result = CliRunner().invoke(app, [command])
    assert result.exit_code == 4
    assert f"redis-doctor{extra}" in result.output.replace("\n", "")


def test_key_names_are_not_turned_into_emoji(capsys):
    finding = _finding()
    finding.affected = ["lock:new:1"]
    emit_report(_report(finding), "json", None)
    assert "lock:new:1" in capsys.readouterr().out


def test_tls_flag_applies_to_plain_url():
    assert parse_target("redis://h:6379", tls=True).tls is True
    assert parse_target("redis://h:6379").tls is False


def test_bare_host_port_is_accepted():
    t = parse_target("cache-1:6380")
    assert (t.host, t.port) == ("cache-1", 6380)


@pytest.mark.parametrize("url", ["redis://h:notaport", "redis://h:6379/x", "redis://h?db=x"])
def test_malformed_url_is_a_connection_error(url):
    with pytest.raises(RDConnectionError):
        parse_target(url)


def test_db_can_be_given_as_query():
    assert parse_target("redis://h:6379?db=3").db == 3


def test_redact_url_masks_only_the_password():
    assert redact_url("redis://u:p@ss@h:1/0") == "redis://u:***@h:1/0"
    assert redact_url("redis://h:1/0") == "redis://h:1/0"


def test_non_utf8_key_is_shown_escaped_and_queried_by_its_real_name():
    client = fakeredis.FakeStrictRedis(decode_responses=True, encoding_errors="surrogateescape")
    client.set(b"bin:\xff\xc3\xa9", b"\xfe")
    safe = SafeRedis(client, RedisTarget(host="h"))
    assert _build_kwargs(safe.target)["encoding_errors"] == "surrogateescape"

    _, [key] = safe.execute("SCAN", 0)
    assert key == "bin:\\xff\u00e9"
    assert safe.pipe([("TYPE", key), ("GETRANGE", key, 0, 9)]) == ["string", "\\xfe"]

    # A new connection only has the name the user saw.
    other = SafeRedis(client, RedisTarget(host="h"))
    assert key_detail(other, key)["type"] == "string"


def test_key_with_a_literal_backslash_is_left_alone():
    client = fakeredis.FakeStrictRedis(decode_responses=True, encoding_errors="surrogateescape")
    client.set("lit:\\xff", "x")
    assert key_detail(SafeRedis(client, RedisTarget(host="h")), "lit:\\xff")["exists"]


@pytest.mark.parametrize(
    ("command", "reply", "expected"),
    [
        (("XINFO", "GROUPS", "s"), [["name", "g", "pending", 2]], [{"name": "g", "pending": 2}]),
        (("XINFO", "GROUPS", "s"), [{"name": "g"}], [{"name": "g"}]),
        (
            ("FUNCTION", "LIST"),
            [["library_name", "l", "functions", [["name", "f"]]]],
            [{"library_name": "l", "functions": [{"name": "f"}]}],
        ),
    ],
)
def test_resp2_and_resp3_replies_look_the_same(command, reply, expected):
    client = SimpleNamespace(execute_command=lambda *a: reply)
    assert SafeRedis(client, RedisTarget(host="h")).execute(*command) == expected


@pytest.mark.parametrize(
    "command",
    [
        ("CLUSTER", "RESET"),
        ("SENTINEL", "FAILOVER", "m"),
        ("LATENCY", "RESET"),
        ("CLIENT", "REPLY", "OFF"),
        ("CLIENT", "UNBLOCK", "1"),
    ],
)
def test_guard_blocks_mutating_subcommands(safe_fake, command):
    with pytest.raises(UnsafeCommandError):
        safe_fake.execute(*command)


# --- explore ---


def test_paging_lists_every_key(safe_fake, fake_redis):
    for i in range(1500):
        fake_redis.set(f"k:{i}", i)
    seen, cursor = set(), 0
    while True:
        page = scan_page(safe_fake, cursor=cursor, count=500)
        seen.update(k["key"] for k in page["keys"])
        cursor = page["cursor"]
        if page["complete"]:
            break
    assert len(seen) == 1500


def test_small_values_are_not_reported_as_truncated(safe_fake, fake_redis):
    fake_redis.hset("small", mapping={"a": 1})
    fake_redis.sadd("big", *range(5000))
    assert key_detail(safe_fake, "small")["truncated"] is False
    assert key_detail(safe_fake, "big")["truncated"] is True


# --- analysis ---


def test_nofailover_replica_is_not_failed():
    line = "id1 10.0.0.1:7000@17000 slave,nofailover id2 0 0 1 connected\n"
    failed = line.replace("nofailover", "fail").replace("id1", "id3")
    assert [n.failed for n in _parse_nodes(line + failed)] == [False, True]


def test_user_threshold_beats_shipped_pack():
    cfg = Config.model_validate({"thresholds": {"memory_warning_pct": 50}})
    assert RuleEngine.from_config(cfg).limits("memory.high_usage").memory_warning_pct == 50
    cfg.rules = {"memory.high_usage": {"warning_pct": 60}}
    assert RuleEngine.from_config(cfg).limits("memory.high_usage").memory_warning_pct == 60


def test_diff_separates_groups_of_one_stream():
    d = diff_reports(_report(_finding(group="a")), _report(_finding(group="b")))
    assert (len(d.added), len(d.removed), len(d.unchanged)) == (1, 1, 0)


def _ctx(**collected):
    return SimpleNamespace(config=Config(), collected=collected)


@pytest.mark.parametrize(
    ("data", "open_"),
    [
        ({"connected_with_password": True}, False),
        ({"connected_with_password": False}, True),
        ({"acl_list": ["user default off nopass ~* +@all"]}, False),
        ({"acl_list": ["user default on nopass ~* +@all"]}, True),
    ],
)
def test_no_auth_only_when_the_server_is_open(data, open_):
    ids = [f.id for f in SecurityAnalyzer().analyze(_ctx(security=data))]
    assert ("security.no_auth" in ids) is open_


def test_dragonfly_config_names_are_understood():
    replies = {
        "tcp-keepalive": ["tcp_keepalive", "300"],
        "slowlog-max-len": {"slowlog_max_len": 20},
    }
    redis = SimpleNamespace(execute=lambda *a: replies.get(a[2], []))
    values = ConfigValuesCollector().collect(SimpleNamespace(redis=redis))
    assert values == {"tcp-keepalive": "300", "slowlog-max-len": "20"}


def test_ttl_expectation_does_not_count_keys_twice():
    keys = [KeyInfo(key=f"lock:{i}", type="string", ttl_seconds=-1) for i in range(20)]
    sample = KeySample(scanned=20, estimated_total=20, complete=True, keys=keys)
    ctx = _ctx(keyspace=KeyspaceData(sample=sample, dbsize=20))
    ctx.config.ttl_expectations = [TTLExpectation(pattern="lock:*", ttl_required=True)]
    found = {f.id: f for f in TTLAnalyzer().analyze(ctx)}
    assert found["ttl.locks_without_ttl"].evidence["no_ttl"] == 20


# --- notifications ---


def test_failing_channel_does_not_stop_the_others(monkeypatch):
    def boom(*a):
        raise OSError("unreachable")

    got = []
    monkeypatch.setattr(notify_pkg.slack, "send", boom)
    monkeypatch.setattr(notify_pkg.webhook, "send", lambda url, report: got.append(url))
    cfg = NotifyConfig(slack_webhook_url="https://s", webhook_url="https://w")
    assert notify_pkg.notify(_report(_finding()), cfg) == ["webhook"]
    assert got == ["https://w"]


# --- GUI ---


@pytest.fixture
def client(tmp_path):
    from fastapi.testclient import TestClient

    from redis_doctor.gui.server import create_app

    cfg = Config()
    cfg.history.path = str(tmp_path / "h.db")
    cfg.suppress.path = str(tmp_path / "s.db")
    return TestClient(create_app(cfg))


def test_bad_cron_is_rejected_and_leaves_no_schedule(client):
    body = {"target": "redis://u:secret@h:1", "cron": "bad", "notify": False}
    assert client.post("/api/schedule", json=body).status_code == 400
    assert client.get("/api/schedule").json() == []


def test_schedule_never_returns_the_password(client):
    body = {"target": "redis://u:secret@h:1", "cron": "0 3 1 1 *", "notify": False}
    assert client.post("/api/schedule", json=body).status_code == 200
    listed = client.get("/api/schedule")
    assert "secret" not in listed.text
    assert listed.json()[0]["next_run"]


def test_scheduled_run_notifies_with_default_fail_on(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from redis_doctor.gui import server

    jobs = []
    scheduler = SimpleNamespace(
        start=lambda: None,
        get_job=lambda sid: None,
        add_job=lambda func, *a, **kw: jobs.append((func, kw.get("args", ()))),
    )
    sent = []
    monkeypatch.setattr(server, "_make_scheduler", lambda: scheduler)
    monkeypatch.setattr(server, "analyze_target", lambda *a: _report(_finding()))
    monkeypatch.setattr(notify_pkg.webhook, "send", lambda url, report: sent.append(url))
    cfg = Config()
    cfg.history.path = str(tmp_path / "h.db")
    cfg.suppress.path = str(tmp_path / "s.db")
    cfg.notify.webhook_url = "https://w"
    assert cfg.output.fail_on == "none"

    body = {"target": "redis://h:1", "cron": "0 3 1 1 *", "notify": True}
    assert TestClient(server.create_app(cfg)).post("/api/schedule", json=body).status_code == 200
    func, args = jobs[0]
    func(*args)
    assert sent == ["https://w"]


def test_fleet_file_redacts_unnamed_targets(tmp_path):
    from redis_doctor.gui.server import load_fleet

    f = tmp_path / "fleet.yml"
    f.write_text("targets:\n  - redis://u:secret@h:1\n  - url: redis://u:secret@h:2\n")
    assert "secret" not in str(load_fleet(str(f)))


def test_page_loads_nothing_from_the_internet(client):
    page = client.get("/").text
    assert "/static/orb.js?v=" in page
    assert 'src="http' not in page and 'href="http' not in page
