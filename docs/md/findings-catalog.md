# Findings catalog

Every finding the tool can emit has a **stable ID** (`category.name`). These IDs
are a contract: they are stable across versions, appear in JSON output, and are
what you reference in `rules:`/`ignore.rules` ([Configuration](configuration.md)).

Severities: **critical**, **warning**, **info**. A name like `big_key_mb` is a
[threshold](configuration.md#thresholds) you can change, shown with its default. Plain
numbers are fixed.

## server

| ID | Severity | Trigger |
|---|---|---|
| `server.version_outdated` | warning | Redis major version < 7 (not checked on Valkey and Dragonfly) |
| `server.recent_restart` | info | uptime < 1h |
| `server.role_unexpected` | warning | role differs from [`expect.role`](configuration.md#expectations) or `--expect-role` |
| `server.high_client_count` | warning/critical | connected clients ≥ 80% / 95% of maxclients |
| `server.blocked_clients` | warning/critical | blocked clients ≥ `blocked_client_warning` (1) / `blocked_client_critical` (100) |
| `server.evictions_occurring` | warning | evicted_keys > 0 |

## memory

| ID | Severity | Trigger |
|---|---|---|
| `memory.high_usage` | warning/critical | used ≥ `memory_warning_pct` (80) / `memory_critical_pct` (90) percent of maxmemory |
| `memory.high_usage_noeviction` | critical | policy `noeviction` and usage ≥ 85% |
| `memory.high_fragmentation` | warning | fragmentation ratio > `fragmentation_warning_ratio` (1.5) |
| `memory.rss_overhead` | warning | resident memory over 1.5 times used memory, and over 100 MB more |

## keyspace

| ID | Severity | Trigger |
|---|---|---|
| `keyspace.dominant_prefix` | info | one prefix > 50% of the sample |
| `keyspace.high_key_count` | warning | at least 1 million keys, more than half of the sample without TTL |
| `keyspace.multiple_dbs` | info | keys spread across more than one logical DB |

## ttl

| ID | Severity | Trigger |
|---|---|---|
| `ttl.locks_without_ttl` | critical | `lock:*`-style keys without TTL |
| `ttl.sessions_without_ttl` | critical | at least half of session/temp keys have no TTL |
| `ttl.tokens_without_ttl` | critical | OTP/token/reset keys without TTL |
| `ttl.cache_permanent` | warning | at least 70% of cache keys have no TTL |
| `ttl.excessive_ttl` | warning | TTL beyond `max_ttl_seconds` in your [TTL expectations](configuration.md#ttl-expectations) |
| `ttl.inconsistent_within_prefix` | warning | 10% to 90% of a prefix has no TTL (5 keys or more) |

## bigkey

| ID | Severity | Trigger |
|---|---|---|
| `bigkey.huge_memory` | critical | key memory > `huge_key_mb` (100) |
| `bigkey.big_memory` | warning | key memory > `big_key_mb` (10) |
| `bigkey.huge_collection` | critical | element count > `huge_collection` (100,000) |
| `bigkey.large_collection` | warning | element count > `large_collection` (10,000) |

## types

| ID | Severity | Trigger |
|---|---|---|
| `types.mixed_under_prefix` | warning | one prefix contains unexpectedly mixed types |
| `types.untrimmed_collections` | info | list/zset/stream with at least 1,000 elements and no TTL |

## streams

| ID | Severity | Trigger |
|---|---|---|
| `streams.length_high` | critical | length > `stream_length_warning` (100,000) |
| `streams.pending_high` | critical | group pending > `stream_pending_warning` (10,000) |
| `streams.idle_consumer_with_pending` | critical | consumer idle > `consumer_idle_warning_seconds` (3600) with pending messages |
| `streams.no_consumers` | critical | a group on a non-empty stream has no consumers |
| `streams.lag_high` | warning | group is at least 1,000 entries behind |
| `streams.many_inactive_consumers` | warning | at least 5 consumers in one group idle > `consumer_idle_warning_seconds` (3600) |
| `streams.no_groups` | warning | stream exists with no consumer groups |

## clients

| ID | Severity | Trigger |
|---|---|---|
| `clients.idle_many` | warning/critical | clients idle over `idle_client_warning_seconds` (3600): `idle_client_warning_count` (100) / `idle_client_critical_count` (500) |
| `clients.output_buffer_large` | critical | a client output buffer of 10 MB or more |
| `clients.unnamed` | warning | at least 80% of clients have no name (20 clients or more) |
| `clients.same_ip_many` | warning | at least 50 clients, and half of all, from one IP |

## slowlog

| ID | Severity | Trigger |
|---|---|---|
| `slowlog.dangerous_command` | critical | `KEYS`, `SORT`, `SMEMBERS`, `HGETALL`, full `LRANGE` or `FLUSHALL`/`FLUSHDB` in the slowlog |
| `slowlog.repeated_slow_command` | warning | same command pattern at least 5 times |
| `slowlog.length_near_max` | warning | slowlog at least 90% full (on Dragonfly the limit is per thread) |

## scripting

| ID | Severity | Trigger |
|---|---|---|
| `scripting.many_cached_scripts` | warning | cached scripts > `cached_scripts_warning` (1,000) |
| `scripting.scripts_high_memory` | warning | script/function memory > `scripts_memory_warning_mb` (50) |
| `scripting.long_running_script` | critical | a script/function is currently running (`FUNCTION STATS`) |
| `scripting.functions_registered` | info | registered Function libraries/functions (visibility) |
| `scripting.eval_inline_repeated` | warning | inline `EVAL` at least `eval_inline_warning` (5) times in the slowlog (use EVALSHA/Functions) |

Note: legacy `EVAL`/`EVALSHA` scripts cannot be enumerated by Redis, so only the
cache count and memory are available; Functions (Redis 7.0+) are listed by name.

## latency

| ID | Severity | Trigger |
|---|---|---|
| `latency.spike` | warning | an event's max latency ≥ 100 ms |
| `latency.fork_slow` | warning | fork latency ≥ 100 ms |
| `latency.aof_fsync_slow` | warning | aof-fsync latency ≥ 100 ms |

## config

| ID | Severity | Trigger |
|---|---|---|
| `config.no_maxmemory` | warning | maxmemory unset |
| `config.risky_eviction_policy` | warning | maxmemory is set and the policy is `noeviction` |
| `config.timeout_zero_with_idle` | warning | `timeout=0` with at least `idle_client_warning_count` (100) clients idle over `idle_client_warning_seconds` (3600) |
| `config.tcp_keepalive_bad` | info | keepalive disabled or above 600 seconds |
| `config.slowlog_disabled` | warning | slowlog disabled or threshold above 1 second |

## persistence

| ID | Severity | Trigger |
|---|---|---|
| `persistence.rdb_failed` | critical | last RDB bgsave status is error |
| `persistence.aof_failed` | critical | AOF last write/rewrite status is error |
| `persistence.loading` | critical | instance is loading a dataset |
| `persistence.none_enabled` | warning | no persistence (acceptable for a pure cache) |
| `persistence.last_save_old` | warning | last save over 1 hour ago with at least 10,000 changes since |

## replication

| ID | Severity | Trigger |
|---|---|---|
| `replication.link_down` | critical | replica link != up |
| `replication.lag_high` | warning/critical | replica lag ≥ `replica_lag_warning_seconds` (30) / `replica_lag_critical_seconds` (120) |
| `replication.no_replicas` | warning | master has 0 replicas, with [`expect.replicas`](configuration.md#expectations) or `--expect-replicas` set |
| `replication.replica_writable` | critical | replica is not read-only |

## security

| ID | Severity | Trigger |
|---|---|---|
| `security.no_auth` | critical | no auth configured |
| `security.default_user` | warning | default user has no password, or at least half of the clients use it |
| `security.protected_mode_off` | warning | protected-mode disabled |

## sentinel

| ID | Severity | Trigger |
|---|---|---|
| `sentinel.insufficient_quorum` | critical | reachable sentinels < quorum |
| `sentinel.replica_lag_high` | critical | replica's link to the master down for `replica_lag_critical_seconds` (120) or more |
| `sentinel.master_disagreement` | critical | sentinels disagree on the master |
| `sentinel.unreachable_replica` | warning | a replica is unreachable |
| `sentinel.failover_timeout_unusual` | warning | failover-timeout over 180 seconds, the Sentinel default |

## cluster

| ID | Severity | Trigger |
|---|---|---|
| `cluster.uncovered_slots` | critical | slots not assigned / state not ok |
| `cluster.failed_node` | critical | a node reports fail |
| `cluster.master_without_replica` | warning | a master has no replica |
| `cluster.uneven_keys` | warning | one master has at least twice the keys of another |
| `cluster.uneven_memory` | warning | one master uses at least twice the memory of another |
