# Redis Doctor

**Diagnose the production health of a Redis deployment** — memory, keys, TTLs,
streams, clients, slow commands, replication, persistence, Sentinel, and Cluster —
and explain, for every problem found:

1. What is wrong?
2. Why is it risky?
3. How bad is it? (severity + evidence)
4. How do I verify it? (suggested checks)
5. How do I fix it? (suggested fixes)

Redis Doctor is **not** a data browser. It is a read-only production diagnostic
tool. It never runs a command that writes, deletes, mutates config, or kills
clients, and `KEYS`/`MONITOR` are blocked unconditionally. See [Safety](safety.md).

```bash
redis-doctor analyze redis://localhost:6379
```

```text
5 critical  8 warning  3 info

Critical findings:
  [TTL] ttl.locks_without_ttl — 100% of lock:* keys have no TTL
    Evidence: no_ttl=12, total_in_category=12, share=1.0
    Impact: Locks without a TTL can deadlock workflows permanently if a holder dies.
    Checks: redis-cli TTL <key>
    Fixes: Set an appropriate EXPIRE/SETEX on these keys; Ensure code paths that create them set a TTL
  [STREAMS] streams.pending_high — Group order-workers on shop:orders has 15,000 pending messages
  ...
```

## Documentation map

### Start here
- [Getting started](getting-started.md) — install and run your first diagnosis.
- [Installation](installation.md) — pip, pipx, Docker, standalone binary, extras.
- [Examples](examples.md) — real commands with real output.

### Reference
- [Commands](commands/index.md) — every subcommand and its flags.
- [Configuration](configuration.md) — the YAML file, env vars, precedence.
- [Findings catalog](findings-catalog.md) — every finding ID, severity, trigger.
- [Output formats & exit codes](output-and-exit-codes.md) — terminal/JSON/markdown/PDF, CI contract.
- [Safety guardrails](safety.md) — what the tool will and will not do, and the Redis permissions it needs.
- [Troubleshooting](troubleshooting.md) — connection errors, skipped modules, missing PDF export.

### Guides
- [Explore](guides/explore.md) — browse keys read-only, with a lock for full values.
- [Terminal UI](guides/tui.md) — the interactive `tui`.
- [Web dashboard](guides/gui.md) — the local `serve` GUI + JSON API.
- [CI integration](guides/ci.md) — GitHub Actions, GitLab CI, Kubernetes CronJob.

### Developer
- [Architecture](developer/architecture.md) — pipeline, models, scoring.
- [Collectors](developer/collectors.md) and [Analyzers](developer/analyzers.md).
- [Rule engine](developer/rule-engine.md) — thresholds, enable/ignore.
- [Adding a module](developer/adding-a-module.md) — end-to-end recipe.
- [Testing](developer/testing.md) — unit + integration, the coverage gate.

## Supported servers

Any server that speaks the Redis protocol. Tested with Redis 6.2, 7.4
and 8.12, Valkey 8 and Dragonfly 1.37. A command the server doesn't have, or doesn't allow, is
listed as [skipped](output-and-exit-codes.md#skipped-modules) and the rest still runs.

## What it diagnoses

| Area | Examples of what it catches |
|---|---|
| Memory | high usage, `noeviction` near the limit, fragmentation |
| Keyspace | dominant prefixes, very large key counts, no-TTL share |
| TTL | locks/sessions/tokens without TTL, inconsistent TTLs |
| Big keys | huge strings, oversized collections |
| Streams | high pending, idle consumers, no consumers, lag |
| Server | near maxclients, blocked clients, evictions, old version |
| Clients | idle, unnamed, output buffers, many from one IP |
| Slowlog | dangerous O(N) commands, repeated slow patterns |
| Scripting | cached script growth, repeated inline `EVAL`, long-running scripts |
| Latency | spikes, slow fork, slow AOF fsync |
| Config | no maxmemory, risky eviction, `timeout=0`, slowlog off |
| Persistence | none enabled, failed RDB/AOF, loading, stale last-save |
| Replication | link down, lag, writable replica |
| Security | no auth, default user, protected-mode off |
| Sentinel | under-quorum, master disagreement, replica lag |
| Cluster | uncovered slots, failed nodes, imbalance |
