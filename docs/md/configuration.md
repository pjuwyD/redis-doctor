# Configuration

Redis Doctor reads settings from, in increasing order of precedence:

1. **Built-in defaults**
2. **A config file** (`--config redis-doctor.yml` or `REDIS_DOCTOR_CONFIG`)
3. **Environment variables**
4. **CLI flags**

A flag always wins over the file; the file always wins over the defaults. Unknown keys
are ignored without a warning, so check the spelling if a setting has no effect. Under
`rules:` and `expect:`, an unknown setting is an error.

## Environment variables

| Variable | Purpose |
|---|---|
| `REDIS_DOCTOR_PASSWORD` | password used if `--password` is not given |
| `REDIS_DOCTOR_USERNAME` | username used if `--username` is not given |
| `REDIS_DOCTOR_CONFIG` | path to a config file if `--config` is not given |

The username and password variables apply to targets given on the command line. Fleet
files and the web dashboard take credentials from the URL only.

SMTP settings for the email notifier are also read from the environment:
`REDIS_DOCTOR_SMTP_HOST`, `REDIS_DOCTOR_SMTP_PORT`, `REDIS_DOCTOR_SMTP_FROM`.

## Full config file schema

```yaml
connection:
  timeout_seconds: 5        # connect and read timeout

expect:
  role: null                # master | replica: warn if the target is something else
  replicas: false           # true: warn if a master has no replicas

scan:
  sample_size: 10000        # max keys to sample
  count: 1000               # COUNT hint per SCAN iteration
  max_seconds: 30           # hard cap on total scan time
  prefix_depth: 2           # tokens kept when grouping prefixes
  prefix_separators: ":.|/_" # characters that split a key into tokens

thresholds:
  memory_warning_pct: 80
  memory_critical_pct: 90
  fragmentation_warning_ratio: 1.5
  idle_client_warning_seconds: 3600
  idle_client_warning_count: 100
  idle_client_critical_count: 500
  blocked_client_warning: 1
  blocked_client_critical: 100
  big_key_mb: 10
  huge_key_mb: 100
  large_collection: 10000
  huge_collection: 100000
  stream_length_warning: 100000
  stream_pending_warning: 10000
  consumer_idle_warning_seconds: 3600
  slowlog_max_entries: 128
  replica_lag_warning_seconds: 30
  replica_lag_critical_seconds: 120
  cached_scripts_warning: 1000
  scripts_memory_warning_mb: 50
  eval_inline_warning: 5

ttl_expectations:
  - pattern: "session:*"
    ttl_required: true
    max_ttl_seconds: 86400
  - pattern: "lock:*"
    ttl_required: true
    max_ttl_seconds: 300
  - pattern: "cache:*"
    ttl_required: true

rules:                      # per-rule overrides / disabling
  memory.high_usage:
    enabled: true
    warning_pct: 80
    critical_pct: 90
  server.recent_restart:
    enabled: false

ignore:
  keys:
    - "metrics:*"           # excluded from sampling/analysis
  rules:
    - "security.default_user"  # this finding is never emitted

output:
  format: terminal          # terminal | markdown | json
  fail_on: none             # none | warning | critical

notify:
  slack_webhook_url: null
  email: null
  webhook_url: null

history:
  enabled: false
  path: "~/.redis-doctor/history.db"

suppress:
  enabled: true
  path: "~/.redis-doctor/suppressions.db"
```

## Suppressions vs. ignore

`ignore.rules` disables a rule **permanently and globally**. A **suppression**
(see [`suppress`](commands/suppress.md)) mutes a finding **temporarily** (and
optionally scoped to one affected item or target), then it reappears. Suppressed
findings are excluded from the score and exit code but reported separately. Set
`suppress.enabled: false` to ignore the store entirely.

A ready-to-edit copy ships as `redis-doctor.example.yml`.

## Scan / sampling

The keyspace is **never fully scanned by default**. Sampling stops as soon as any
limit is hit (`sample_size` reached or `max_seconds` elapsed). The report always
states how many keys were scanned, the estimated total, and a confidence level.

Streams and large collections (hashes, lists, sets and sorted sets) are different: one
huge key would rarely be in the sample. If the sample is incomplete, `analyze` goes
through all of them, within the same `max_seconds`. Large strings outside the sample are
still missed.

The report lists every check that didn't cover all keys. To make a CI job fail in that
case, use [`--require-complete`](guides/ci.md#large-databases).
See the [keyspace sampler internals](developer/collectors.md#keyspace-sampler).

[`scan-keys`](commands/scan-keys.md) takes these as flags: `--sample-size`,
`--scan-count`, `--max-scan-seconds`, `--prefix-depth` and `--prefix-separators`.
So does [`analyze`](commands/analyze.md).

## Expectations

Some setups are only wrong if you know what they should be. `expect.role` reports
`server.role_unexpected` when the target has the other role, for example after a
failover. `expect.replicas: true` reports `replication.no_replicas` for a master that has
none. `analyze` and `config-check` take the same as `--expect-role` and
`--expect-replicas`, and a [fleet file](commands/analyze.md#fleet-mode) can set them per
target.

## Thresholds

The `thresholds:` block holds every limit you can change. The
[findings catalog](findings-catalog.md) shows which finding uses which one. Limits
listed there as plain numbers are fixed.

## TTL expectations

`ttl_expectations` lets you encode your conventions. A pattern with
`ttl_required: true` whose matching keys lack a TTL produces a finding; a
`max_ttl_seconds` that is exceeded produces `ttl.excessive_ttl`. Patterns use glob
syntax (`session:*`).

Keys named like locks, sessions, tokens or caches are checked without any setup. Other
patterns are reported as `ttl.sessions_without_ttl`, together with session keys.

## Rules: enable, disable, override

The shipped rule pack (`rules/default.yml`) lists every finding ID with its
default `enabled` state. Your `rules:` block overrides it per rule ID. To turn a rule
off:

```yaml
rules:
  server.recent_restart:
    enabled: false
```

A rule also takes the thresholds the [findings catalog](findings-catalog.md) shows for it.
They win over `thresholds:` and apply to that rule only:

```yaml
rules:
  memory.high_usage:
    warning_pct: 70
    critical_pct: 85
  memory.high_usage_noeviction:
    usage_pct: 80
  streams.many_inactive_consumers:
    consumer_idle_warning_seconds: 86400
```

Some have a shorter name here: `warning_pct` and `critical_pct` for `memory.high_usage`,
`warning_ratio` for `memory.high_fragmentation`, and `idle_seconds`, `warning_count` and
`critical_count` for `clients.idle_many`. `usage_pct` exists only here. A limit the rule doesn't use stops the run with exit code `4`.

A finding is emitted only if its rule is enabled **and** its ID is not in
`ignore.rules`. See the [rule engine](developer/rule-engine.md).

## Ignore

```yaml
ignore:
  keys:                     # glob patterns excluded from the keyspace sample
    - "metrics:*"
  rules:                    # finding IDs that are never emitted
    - "security.default_user"
```

## Notifications

Set any of these under `notify:` and a run sends a message when it has findings at or
above `fail_on` (`warning` if `fail_on` is `none`):

| Key | Sends |
|---|---|
| `slack_webhook_url` | score, counts and the top critical and warning titles to a Slack incoming webhook |
| `webhook_url` | the full JSON report, as a POST |
| `email` | a message to this address, through the SMTP server from the environment (default `localhost:25`, no login or TLS) |

A channel that fails is logged and doesn't stop the run or the other channels. Reports
contain key names and client addresses, so only send them somewhere you trust.

## History

With `history.enabled: true`, runs from the command line are saved to the same database
the [web dashboard](guides/gui.md) reads. Runs started in the dashboard are always saved.

## Output and CI

`output.format` sets the default rendering and `output.fail_on` the default
CI-gate behavior; both are overridden by `--format` and `--fail-on`. See
[Output & exit codes](output-and-exit-codes.md).
