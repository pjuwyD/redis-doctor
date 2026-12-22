# analyze-sentinel

Sentinel topology diagnostic. Connects to one or more Sentinel nodes using
read-only `SENTINEL` subcommands.

```bash
redis-doctor analyze-sentinel \
  --sentinel-node host:port [--sentinel-node host:port ...] \
  --master-name <name> [options]
```

## Flags

```text
--sentinel-node host:port    (repeatable, required)
--master-name <name>         (required)
--username --password        (of the Sentinels, if they need them)
--sentinel-password <password>   (same as --password, and wins over it)
--tls --tls-ca-cert --tls-cert --tls-key --tls-insecure
--socket-timeout --connect-timeout
--format terminal|markdown|json   --output <path>
--fail-on none|warning|critical   --no-fail
--config <file>
```

It connects to the Sentinel nodes only, not to Redis itself, so give it the Sentinels'
credentials. `REDIS_DOCTOR_USERNAME` and `REDIS_DOCTOR_PASSWORD` are not used here.

List every Sentinel you have. The quorum check counts only the nodes you pass, so passing
one of three reports `sentinel.insufficient_quorum`.

A Sentinel that can't be reached is listed under "Skipped". If none of them knows the
master, the command exits `3`.

## What it checks

Monitored masters, current master address, sentinel count vs. quorum,
failover-timeout, down-after-milliseconds, replica flags and lag. Findings:
`sentinel.insufficient_quorum`, `sentinel.replica_lag_high`,
`sentinel.master_disagreement`, `sentinel.unreachable_replica`,
`sentinel.failover_timeout_unusual`
(see the [catalog](../findings-catalog.md#sentinel)).

## Example

```bash
redis-doctor analyze-sentinel --sentinel-node 127.0.0.1:26379 --master-name mymaster
```

```text
Critical findings:
  [SENTINEL] sentinel.insufficient_quorum — Only 1 Sentinel(s) reachable, but quorum is 2
    Evidence: reachable_sentinels=1, quorum=2
```
