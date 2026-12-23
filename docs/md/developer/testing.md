# Testing

```bash
pip install -e ".[dev,tui,gui]"
pytest -q
ruff check redis_doctor tests
ruff format --check redis_doctor tests
```

## Layout

- `tests/unit/` — fast tests using **fakeredis** and synthetic data.
- `tests/integration/` — tests against real servers in Docker. A plain `pytest` leaves
  them out.
- `tests/conftest.py` — fixtures: `fake_redis` and `safe_fake` (a `SafeRedis` over
  fakeredis).

## Integration tests

```bash
playwright install chromium           # once, for the click-through below
pytest -m integration                 # everything
pytest -m integration -k dragonfly    # one kind of server
```

They need Docker, start their own containers on random local ports, and remove them
afterwards. CI runs them on every push, with the oldest supported redis-py and the newest.

- `test_servers.py` runs every command on Redis 6.2, 7 and 8, Valkey 8 and Dragonfly. It
  also checks that an analysis leaves the data and settings unchanged and uses no write
  command.
- `test_topologies.py` builds a master with a replica, a Sentinel setup, and a cluster
  with and without TLS, then breaks each one and expects the matching finding.
- `test_dashboard.py` calls the dashboard's API on the same five servers: analyze, mute,
  and Explore on every key type. On Redis 8 and Dragonfly it also clicks through the page
  in headless Chromium.
- `test_tools.py` covers fleet runs, `diff` and the terminal UI on Redis 8.

Images are listed in `servers.py`. Their tags follow new releases, so a new server version
can fail CI without a change here.

## How analyzers are tested

Build a `RunContext`, drop synthetic data into `ctx.collected`, call the analyzer,
and assert on finding IDs and severities:

```python
def test_locks_without_ttl(safe_fake):
    from redis_doctor.pipeline import RunContext
    ctx = RunContext(redis=safe_fake, config=Config())
    ctx.collected["keyspace"] = _keyspace(
        [KeyInfo(key=f"lock:{i}", type="string", ttl_seconds=-1) for i in range(20)]
    )
    ids = {f.id: f for f in TTLAnalyzer().analyze(ctx)}
    assert ids["ttl.locks_without_ttl"].severity == Severity.CRITICAL
```

This mirrors the spec's seeded-state approach: for each known-bad state, assert the
exact finding IDs at the right severity, and that unrelated findings are absent.

## What the suite guarantees

- **Finding-ID assertions** for every analyzer.
- **Safety**: `KEYS`/`MONITOR` blocked, write commands blocked, `SafeRedis.pipe`
  guarded.
- **Output contract**: JSON validates against the `Report` model; exit codes match
  the [contract](../output-and-exit-codes.md#exit-codes) for each `--fail-on`;
  secrets never appear in any output.
- **TUI**: mounts headlessly (Textual pilot), panels render, key bindings work.
- **GUI**: API endpoints via FastAPI `TestClient`; PDF renders a real `%PDF`.

## Coverage gate

Core modules — `pipeline`, `scoring`, `rule_engine`, `connection`, `safety`, and
every analyzer — are held at **≥85%**. Check it:

```bash
pytest -q --cov=redis_doctor --cov-report=term-missing
```

## Verifying against a real Redis

Seed a known-bad local instance and run the CLI to confirm behavior end-to-end:

```bash
redis-server --port 7799 --maxmemory 4mb --maxmemory-policy noeviction --save '' \
  --daemonize yes --logfile /tmp/r.log
redis-cli -p 7799 mset lock:1 1 lock:2 1            # locks without TTL
redis-doctor analyze redis://localhost:7799
redis-cli -p 7799 shutdown nosave
```
