# redis-doctor

Diagnose the production health of a Redis deployment — memory, keys, TTLs, streams,
clients, slow commands, replication, persistence, Sentinel, and Cluster — and explain,
for every problem found: what is wrong, why it is risky, how bad it is, how to verify it,
and how to fix it.

`redis-doctor` is **read-only by default**. It never runs a command that writes, deletes,
mutates config, or kills clients. `KEYS` and `MONITOR` are blocked unconditionally.

```bash
pipx install redis-doctor
redis-doctor analyze redis://localhost:6379
```

```text
Critical findings:
  [STREAMS] streams.pending_high — Group order-workers on shop:orders has 15,000 pending messages
    Evidence: stream=shop:orders, group=order-workers, pending=15000
    Impact: A large pending-entries list means consumers are not acknowledging messages fast enough;
            work is backing up.
    Checks: redis-cli XINFO GROUPS shop:orders | redis-cli XPENDING shop:orders order-workers
    Fixes: Scale up consumers; Reclaim stuck messages with XAUTOCLAIM
```

There is also a web dashboard (`redis-doctor serve`) and a terminal UI (`redis-doctor tui`):

![The redis-doctor dashboard](https://raw.githubusercontent.com/pjuwyD/redis-doctor/main/docs/md/images/dashboard.png)

Tested with Redis 6.2 to 8.12, Valkey 8 and Dragonfly 1.37.

## Documentation

**Browse the HTML docs online:** https://pjuwyd.github.io/redis-doctor/html/

The source lives in [`docs/`](https://github.com/pjuwyD/redis-doctor/tree/main/docs) — read the Markdown starting at
[`docs/md/index.md`](https://github.com/pjuwyD/redis-doctor/blob/main/docs/md/index.md), or rebuild the HTML site locally:

```bash
python docs/tools/converter.py     # builds docs/html/ ; open docs/html/index.html
```

## Install

Python 3.11 or newer:

```bash
pipx install redis-doctor      # isolated, on your PATH
pip install redis-doctor       # into the current environment
```

Wheels are also attached to each
[GitHub Release](https://github.com/pjuwyD/redis-doctor/releases).

## Usage

```bash
redis-doctor analyze redis://localhost:6379
redis-doctor analyze redis://localhost:6379 --format json
redis-doctor scan-keys redis://localhost:6379
redis-doctor config-check redis://localhost:6379
redis-doctor inspect-stream redis://localhost:6379 my:stream
redis-doctor inspect-clients redis://localhost:6379
redis-doctor analyze redis://localhost:6379 --format markdown --output report.md
redis-doctor report report.json --format markdown
redis-doctor analyze-sentinel --sentinel-node host:26379 --master-name mymaster
redis-doctor analyze-cluster redis://localhost:7000
redis-doctor diff before.json after.json
redis-doctor analyze --fleet fleet.yml --output fleet.json
```

## Optional extras

```bash
pipx install 'redis-doctor[tui]'   # interactive terminal UI (Textual)
pipx install 'redis-doctor[gui]'   # web dashboard + PDF export (FastAPI, WeasyPrint)
pipx install 'redis-doctor[all]'   # both
```

The `gui` extra's PDF export uses WeasyPrint, which needs system Pango libraries
(e.g. `libpango-1.0-0`, `libpangoft2-1.0-0`) installed on the machine.

```bash
redis-doctor tui redis://localhost:6379      # interactive TUI
redis-doctor serve --host 127.0.0.1 --port 8787   # local web dashboard + JSON API
```

The web GUI has no login and binds to localhost by default. Put it behind a proxy with
a login before exposing it. No data leaves the machine. Passwords
entered in the UI are used only for the request and never persisted (history stores
only the redacted target).

## Configuration

Resolution order: built-in defaults < config file < environment < CLI flags.
See [`redis-doctor.example.yml`](https://github.com/pjuwyD/redis-doctor/blob/main/redis-doctor.example.yml) for the full schema. Pass a file with `--config`.
Environment: `REDIS_DOCTOR_PASSWORD`, `REDIS_DOCTOR_USERNAME`, `REDIS_DOCTOR_CONFIG`.

## TLS

Use a `rediss://` URL or `--tls`. The server certificate is checked against the system's
trusted CAs.

```bash
redis-doctor analyze rediss://redis.example.com:6379
redis-doctor analyze rediss://redis.internal:6379 --tls-ca-cert ca.crt   # private CA
redis-doctor analyze rediss://localhost:6379 --tls-insecure              # no check
```

Where there is only a URL (the dashboard and fleet files), use
`?ssl_ca_certs=/path/ca.crt` or `?ssl_cert_reqs=none`.

## Exit codes

```
0  success; no findings at or above --fail-on
1  findings at/above the warning threshold
2  findings at/above the critical threshold
3  connection / authentication error
4  invalid config / arguments
5  internal error
6  incomplete run (only with --require-complete)
```

`--fail-on none|warning|critical` (default none); `--no-fail` forces exit 0.

## Docker

```bash
# command line
docker run --rm pjuwy/redis-doctor analyze redis://host.docker.internal:6379

# web dashboard on http://localhost:8787
docker run -d -p 127.0.0.1:8787:8787 -v redis-doctor:/home/doctor/.redis-doctor pjuwy/redis-doctor:latest-gui
```

The dashboard has no login, so keep the `127.0.0.1` in `-p`. More in the
[installation guide](https://pjuwyd.github.io/redis-doctor/html/installation.html#docker).

## Standalone binary

```bash
pip install pyinstaller
pyinstaller redis-doctor.spec       # produces dist/redis-doctor
```

## CI integration

GitHub Actions:

```yaml
- name: Redis health gate
  run: |
    pipx install redis-doctor
    redis-doctor analyze "$REDIS_URL" --fail-on critical --require-complete \
      --sample-size 5000000 --max-scan-seconds 300
```

GitLab CI:

```yaml
redis-health:
  image: python:3.11-slim
  script:
    - pip install redis-doctor
    - >-
      redis-doctor analyze "$REDIS_URL" --fail-on critical --require-complete
      --sample-size 5000000 --max-scan-seconds 300
```

`--require-complete` fails the job with exit code `6` if something could not be checked. Up
to 10,000 keys you can leave out the two scan limits. See
[large databases](https://pjuwyd.github.io/redis-doctor/html/guides/ci.html#large-databases).

Kubernetes CronJob, on a sample of 10,000 keys because it runs every hour:

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: redis-doctor
spec:
  schedule: "0 * * * *"
  jobTemplate:
    spec:
      template:
        spec:
          restartPolicy: Never
          containers:
            - name: redis-doctor
              image: pjuwy/redis-doctor:latest
              args: ["analyze", "redis://my-redis:6379", "--fail-on", "critical"]
```

## Contributing

See [CONTRIBUTING.md](https://github.com/pjuwyD/redis-doctor/blob/main/CONTRIBUTING.md).
