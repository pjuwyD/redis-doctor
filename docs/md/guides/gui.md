# Web dashboard

A local web dashboard and JSON API built with FastAPI. Requires the `gui` extra:

```bash
pip install 'redis-doctor[gui]'
redis-doctor serve --host 127.0.0.1 --port 8787
```

Or run the [Docker image](../installation.md#docker).

It binds to `127.0.0.1` by default — **no data leaves the machine**. Passwords
entered for a run are used only for that request and are never persisted; the
stored report carries only the redacted target.

![The Health view: score, critical count, and an overview of memory, keys and clients](../images/dashboard.png)

## Who can reach it

The dashboard has **no login**. Anyone who can open the port can use it to connect to any
Redis the server can reach, read keys through Explore, and see stored reports. Keep it on
`127.0.0.1`, or put it behind a reverse proxy that handles login before using
`--host 0.0.0.0`.

## Views

The single-page app is plain JavaScript with no build step and loads nothing from
the internet, so it also works offline. The target field at the top is shared by
**Analyze** and Explore. For TLS options, see [Connection flags](../commands/index.md#tls).

- **Health**: score, severity counts, an overview (keys, streams, scripts, clients
  by state, memory, hit rate, commands per second), the categories that lost points,
  and the findings. Expand a finding for its evidence, fixes and commands to check it
  yourself, or mute it for 24 hours. Opens on the latest stored report.
- **Explore**: browse keys read-only with metadata and a bounded preview. Tick
  **Read full values** to read whole values. See the [Explore guide](explore.md).
- **History**: trends per target and past reports, with Markdown and PDF export.
- **Diff**: pick two reports and see the [diff](../commands/diff.md).
- **Muted**: list, add or remove muted findings. See [`suppress`](../commands/suppress.md).
- **Schedules**: create, list or delete cron schedules. They live in memory and are
  gone when the server restarts.
- **Fleet**: score cards for the instances configured via `--fleet` (below).

The browser remembers the last target, unless it contains credentials.

## JSON API

```text
POST   /api/analyze      { target, options }        -> Report JSON
GET    /api/reports                                  -> saved report metadata
GET    /api/reports/{id}                             -> one Report
GET    /api/diff?before={id}&after={id}              -> Diff JSON
GET    /api/trends                                   -> metrics over time, per target
POST   /api/schedule     { target, cron, notify }    -> create a schedule
GET    /api/schedule                                 -> list schedules
DELETE /api/schedule/{id}                            -> remove a schedule
GET    /api/export/{id}.md                           -> markdown report
GET    /api/export/{id}.pdf                           -> rendered PDF report
GET    /api/fleet                                    -> configured fleet cards
GET    /api/suppressions                             -> list muted findings
POST   /api/suppressions { finding_id, for_seconds, affected, target, reason }
DELETE /api/suppressions/{id}                        -> unmute
POST   /api/explore/scan { target, match, cursor, count, db }  -> one page of keys
POST   /api/explore/key  { target, key, full, db }   -> metadata and preview of one key
POST   /api/explore/functions { target, full }       -> scripts and Functions
```

Example:

```bash
curl -s localhost:8787/api/analyze \
  -H 'Content-Type: application/json' \
  -d '{"target":"redis://localhost:6379","options":{}}' | jq .health_score
```

## History

Every run started from the dashboard is persisted to a SQLite database
(`~/.redis-doctor/history.db` by default, configurable via `history.path`) with the
full report plus indexable metadata. This is what powers the History and Diff
views, so the GUI records runs regardless of the `history.enabled` flag — that
flag only governs whether the **CLI** `analyze` writes to history. History
survives restarts; only the redacted target is stored, never a password.

## Scheduling

Schedules are backed by APScheduler. A schedule is `{ target, cron, notify }`, with a
five-field cron expression and `notify` as true or false; on
fire it runs the pipeline, saves to history, and notifies per the configured
channels. For unattended runs, prefer a Kubernetes CronJob or CI job calling
`analyze --fail-on critical` — see [CI integration](ci.md).

## Notifications

Schedules with `notify` on send a message through the channels under `notify:` in the
config, when findings meet your threshold. Runs you start with **Analyze** don't send
anything. See [Configuration](../configuration.md#notifications).

## Fleet

The Fleet view shows one score card per instance you configure. Provide the list
when launching the server:

```bash
redis-doctor serve --fleet fleet.yml
```

```yaml
# fleet.yml
targets:
  - name: prod-cache
    url: redis://cache-1:6379
  - name: prod-queue
    url: redis://queue-1:6379
```

Each card shows the **latest stored health score** for that target (from
[history](#history), matched on the redacted target) and links to its latest
report. A card reads `–` until that target has been analyzed at least once — run
it with **Analyze** (or on a [schedule](#scheduling)) and the card fills in.
Without `--fleet`, the view explains how to configure one.

## PDF / Markdown export

The **Markdown** and **PDF** buttons on the **Health** view export the report shown. Directly, the endpoints are
`GET /api/export/{id}.md` and `GET /api/export/{id}.pdf`. PDF rendering uses
WeasyPrint, which needs native libraries — see
[Installation](../installation.md#weasyprint-system-libraries-pdf-export).
