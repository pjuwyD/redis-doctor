# Examples

Real commands with real output, from a small shop-like Redis 7.4 with a few common
problems: locks and sessions without TTL, a stream whose consumer stopped acknowledging,
and a long job queue.

## A full `analyze`

```bash
redis-doctor analyze redis://localhost:6379
```

```text
Redis Doctor Report
Target: redis://localhost:6379/0
Generated: 2026-12-22 19:51:33
Health score: 0/100
╭────────────────────── Server ───────────────────────╮
│ Redis 7.4.7 (standalone) · role master · uptime 14s │
╰─────────────────────────────────────────────────────╯
                               Overview
                Keys  2,814   string 2,412, hash 400, list 1, stream 1
             Streams  1  (15,000 pending)
 Scripts / Functions  0 cached · 0 functions in 0 lib(s)
             Clients  1 / 10,000 · 0 blocked · 1 unnamed
       Client states  active 1
              Memory  5.4 MB / 48.0 MB (11%) · noeviction
          Throughput  0 ops/s · 100% hit rate
             Slowlog  2 entries

                               Streams
┏━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━┳━━━━━━━┓
┃ Stream      ┃ Length ┃ Group         ┃ Consumers ┃ Pending ┃   Lag ┃
┡━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━╇━━━━━━━┩
│ shop:orders │ 24,000 │ order-workers │         1 │  15,000 │ 9,000 │
└─────────────┴────────┴───────────────┴───────────┴─────────┴───────┘
5 critical  8 warning  3 info

Critical findings:
  [TTL] ttl.locks_without_ttl — 100% of lock:* keys have no TTL
    Evidence: no_ttl=12, total_in_category=12, share=1.0
    Impact: Locks without a TTL can deadlock workflows permanently if a holder dies.
    Checks: redis-cli TTL <key>
    Fixes: Set an appropriate EXPIRE/SETEX on these keys; Ensure code paths that create them set a
TTL
  [TTL] ttl.sessions_without_ttl — 67% of session/temp keys have no TTL
  [STREAMS] streams.pending_high — Group order-workers on shop:orders has 15,000 pending messages
  [SLOWLOG] slowlog.dangerous_command — Dangerous O(N) commands in slowlog: KEYS
  [SECURITY] security.no_auth — Redis has no authentication configured

Warnings:
  [MEMORY] memory.high_fragmentation — Memory fragmentation ratio is high (3.30)
  [CONFIG] config.risky_eviction_policy — maxmemory-policy is noeviction with a memory limit set
  [PERSISTENCE] persistence.none_enabled — No persistence is enabled
  [BIGKEY] bigkey.large_collection — Collection shop:orders has 24,000 elements (stream)
  [BIGKEY] bigkey.large_collection — Collection queue:emails has 14,000 elements (list)
  [STREAMS] streams.lag_high — Group order-workers on shop:orders is 9,000 entries behind
  [SECURITY] security.default_user — The default user is enabled / widely used
  [SECURITY] security.protected_mode_off — protected-mode is disabled

Info:
  [SERVER] server.recent_restart — Redis restarted within the last hour
  [KEYSPACE] keyspace.dominant_prefix — Prefix cache:product:* dominates the keyspace (53%)
  [TYPES] types.untrimmed_collections — 2 growing collection(s) have no TTL or trim
```

The first finding is shown in full. The others have the same Evidence, Impact, Checks and
Fixes lines, left out here, and so are the key prefix and client tables.

## Keyspace-only report

```bash
redis-doctor scan-keys redis://localhost:6379 --prefix-depth 1
```

Prints the prefix-by-count and prefix-by-memory tables, the type distribution, and
the sampling metadata block — without running the other analyzers:

```text
Key analysis based on sample:
- scanned 2,814 keys from estimated 2,814 total keys
- confidence: high
- scan duration: 0.003s
- complete scan: yes

      Top prefixes by count
┏━━━┳━━━━━━━━━━━┳━━━━━━━┳━━━━━━━┓
┃ # ┃ Prefix    ┃  Keys ┃ Share ┃
┡━━━╇━━━━━━━━━━━╇━━━━━━━╇━━━━━━━┩
│ 1 │ cache:*   │ 1,500 │   53% │
│ 2 │ session:* │   900 │   32% │
│ 3 │ user:*    │   400 │   14% │
│ 4 │ lock:*    │    12 │    0% │
│ 5 │ queue:*   │     1 │    0% │
│ 6 │ shop:*    │     1 │    0% │
└───┴───────────┴───────┴───────┘
       Top prefixes by memory
┏━━━┳━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━┓
┃ # ┃ Prefix    ┃   Memory ┃  Keys ┃
┡━━━╇━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━┩
│ 1 │ shop:*    │   8.7 MB │     1 │
│ 2 │ cache:*   │ 984.4 KB │ 1,500 │
│ 3 │ queue:*   │ 763.8 KB │     1 │
│ 4 │ session:* │  83.6 KB │   900 │
│ 5 │ user:*    │  46.8 KB │   400 │
│ 6 │ lock:*    │    864 B │    12 │
└───┴───────────┴──────────┴───────┘
Type distribution: string 86%, hash 14%, list 0%, stream 0%
```

## Config / persistence / replication only

```bash
redis-doctor config-check redis://localhost:6379
```

```text
Health score: 90/100

0 critical  2 warning  1 info

Warnings:
  [CONFIG] config.risky_eviction_policy — maxmemory-policy is noeviction with a memory limit set
  [PERSISTENCE] persistence.none_enabled — No persistence is enabled

Info:
  [SERVER] server.recent_restart — Redis restarted within the last hour
```

## JSON for automation

```bash
redis-doctor analyze redis://localhost:6379 --format json --only server,memory
```

```json
{
  "target": "redis://localhost:6379/0",
  "redis_doctor_version": "1.2.0",
  "health_score": 95,
  "category_scores": { "server": 100, "memory": 95, "...": 100 },
  "summary": { "critical": 0, "warning": 1, "info": 1 },
  "server": {
    "server_name": "Redis", "server_version": "7.4.7",
    "redis_version": "7.4.7", "role": "master",
    "used_memory_bytes": 5689768, "maxmemory_bytes": 50331648
  },
  "findings": [ /* ... */ ]
}
```

Pipe it into `jq`:

```bash
redis-doctor analyze redis://localhost:6379 --format json \
  | jq -r '.findings[] | select(.severity=="critical") | .id'
```

## Compare two runs

From a different instance:

```bash
redis-doctor analyze redis://localhost:6379 --format json --output before.json
# ... time passes ...
redis-doctor analyze redis://localhost:6379 --format json --output after.json
redis-doctor diff before.json after.json
```

```text
Since previous report:
- health score 85 -> 60 (-25)
- memory changed by +38% (+1240000 bytes)
- idle clients 44 -> 426
- stream shop:orders.stream changed by +122000 entries
- 2 new finding(s): clients.idle_many, streams.pending_high
```

## Focus on one module

```bash
redis-doctor analyze redis://localhost:6379 --only streams,clients
redis-doctor analyze redis://localhost:6379 --skip keyspace,ttl,bigkey,types
```

## A single stream, deeply

```bash
redis-doctor inspect-stream redis://localhost:6379 shop:orders
```

```text
                               Streams
┏━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━┳━━━━━━━┓
┃ Stream      ┃ Length ┃ Group         ┃ Consumers ┃ Pending ┃   Lag ┃
┡━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━╇━━━━━━━┩
│ shop:orders │ 24,000 │ order-workers │         1 │  15,000 │ 9,000 │
└─────────────┴────────┴───────────────┴───────────┴─────────┴───────┘
1 critical  1 warning  1 info

Critical findings:
  [STREAMS] streams.pending_high — Group order-workers on shop:orders has 15,000 pending messages
    Evidence: stream=shop:orders, group=order-workers, pending=15000
    Impact: A large pending-entries list means consumers are not acknowledging messages fast enough;
work is backing up.
    Checks: redis-cli XINFO GROUPS shop:orders | redis-cli XPENDING shop:orders order-workers
    Fixes: Scale up consumers; Reclaim stuck messages with XAUTOCLAIM

Warnings:
  [STREAMS] streams.lag_high — Group order-workers on shop:orders is 9,000 entries behind
    Evidence: stream=shop:orders, group=order-workers, lag=9000
    Impact: The group's last-delivered id is far behind the stream tail.
    Checks: redis-cli XINFO GROUPS shop:orders
    Fixes: Increase consumer throughput

Info:
  [SERVER] server.recent_restart — Redis restarted within the last hour
    Evidence: uptime_seconds=15
    Impact: A recent restart can explain cold caches, dropped connections, or lost in-memory state.
    Checks: redis-cli INFO server | grep uptime
    Fixes: Confirm the restart was intentional
```

## CI gate

```bash
redis-doctor analyze "$REDIS_URL" --fail-on critical
echo "exit code: $?"   # 0 if healthy, 2 if any critical finding
```

See [Commands](commands/index.md) for the full flag reference and
[CI integration](guides/ci.md) for pipeline snippets.
