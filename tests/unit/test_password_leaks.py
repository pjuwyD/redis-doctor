"""A password in a target URL must not show up in any output, also if the URL is wrong."""

import json

import pytest
import redis
from typer.testing import CliRunner

from redis_doctor import cli
from redis_doctor.connection import parse_target, redact_url
from redis_doctor.errors import ConnectionError as RDConnectionError

UNREACHABLE = "127.0.0.1:1"
URLS = [
    f"redis://u:SECRET@{UNREACHABLE}/0",
    f"redis://:SECRET@{UNREACHABLE}/x",
    "redis://u:SECRET@127.0.0.1:nope/0",
    # Characters that should have been percent-encoded.
    f"redis://u:SECRET@SECRET@{UNREACHABLE}/0",
    f"redis://u:SECRET/SECRET@{UNREACHABLE}/0",
    f"redis://u:SECRET#SECRET@{UNREACHABLE}/0",
    f"redis://u:SECRET?SECRET@{UNREACHABLE}/0",
    f"redis://u:1/SECRET@{UNREACHABLE}/0",
    f"redis://u:1#SECRET@{UNREACHABLE}/0",
    f"redis://u:1?SECRET@{UNREACHABLE}/0",
    f"redis://u:x@SECRET/SECRET@{UNREACHABLE}/0",
    f"redis://u:SECRET[@{UNREACHABLE}/0",
    f"redis://u:SECRET\u2100@{UNREACHABLE}/0",
    # No host.
    "redis://u:SECRET",
    "redis://:SECRET/0",
    f"redis://{UNREACHABLE}/0?password=SECRET",
    f"redis://{UNREACHABLE}/0?db=0&ssl_password=SECRET@SECRET",
]


@pytest.fixture(autouse=True)
def refused(monkeypatch):
    """Refuse every connection at once. The real error names the host too."""

    def execute_command(self, *args, **kwargs):
        to = self.connection_pool.connection_kwargs
        raise redis.ConnectionError(f"Error 61 connecting to {to.get('host')}:{to.get('port')}.")

    monkeypatch.setattr(redis.Redis, "execute_command", execute_command)


@pytest.mark.parametrize("url", URLS)
def test_cli_does_not_print_the_password(url):
    result = CliRunner().invoke(cli.app, ["analyze", url])
    assert result.exit_code == 3, result.output
    assert "SECRET" not in result.output


@pytest.mark.parametrize("fmt", ["json", "markdown", "terminal"])
def test_fleet_does_not_print_the_password(tmp_path, fmt):
    fleet = tmp_path / "fleet.yml"
    fleet.write_text(json.dumps({"targets": [*URLS, {"name": "a", "url": URLS[4]}]}))
    result = CliRunner().invoke(cli.app, ["analyze", "--fleet", str(fleet), "--format", fmt])
    assert result.exit_code == 0, result.output
    assert "SECRET" not in result.output


@pytest.mark.parametrize("url", URLS)
def test_dashboard_does_not_return_the_password(url, tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from redis_doctor.gui.server import create_app, load_fleet

    monkeypatch.setenv("HOME", str(tmp_path))
    client = TestClient(create_app(), raise_server_exceptions=False)
    for path in ("/api/analyze", "/api/explore/scan", "/api/schedule"):
        response = client.post(path, json={"target": url, "cron": "0 0 1 1 *"})
        assert "SECRET" not in response.text, path
        assert response.status_code != 500, path
    assert "SECRET" not in client.get("/api/schedule").text
    client.post("/api/suppressions", json={"id": "x.y", "target": url, "days": 1})
    assert "SECRET" not in client.get("/api/suppressions").text

    fleet = tmp_path / "fleet.yml"
    fleet.write_text(json.dumps({"targets": [url]}))
    try:
        shown = str(load_fleet(str(fleet)))
    except RDConnectionError as e:
        shown = str(e)
    assert "SECRET" not in shown


def test_error_says_how_to_fix_the_url():
    with pytest.raises(RDConnectionError, match="%2F"):
        parse_target("redis://u:a/b@localhost:6379/0")
    assert parse_target("redis://u:a%2Fb@localhost:6379/0").password == "a/b"


@pytest.mark.parametrize(
    "url",
    [
        "redis://h",
        "redis://h:6379",
        "redis://h:6379/0?db=1",
        "redis://[::1]:6379/0",
        "rediss://h:6379?ssl_ca_certs=/ca@home.crt",
        "unix:///tmp/a@b.sock",
    ],
)
def test_url_without_a_password_is_accepted(url):
    parse_target(url)
    if "@" not in url:
        assert redact_url(url) == url
