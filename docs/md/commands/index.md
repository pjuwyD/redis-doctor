# Commands

Every subcommand. All commands that touch Redis accept the
[connection flags](#connection-flags) and `--config`.

| Command | Purpose |
|---|---|
| [`analyze`](analyze.md) | Full diagnostic run (the primary command). |
| [`scan-keys`](scan-keys.md) | Keyspace + prefix report only. |
| [`inspect-stream`](inspect-stream.md) | Deep single-stream diagnostic. |
| [`inspect-clients`](inspect-clients.md) | Client analysis only. |
| [`config-check`](config-check.md) | Config + persistence + replication risk only. |
| [`analyze-sentinel`](analyze-sentinel.md) | Sentinel topology diagnostic. |
| [`analyze-cluster`](analyze-cluster.md) | Cluster diagnostic. |
| [`report`](report.md) | Re-render a saved JSON report in another format. |
| [`diff`](diff.md) | Diff two saved JSON reports. |
| [`suppress`](suppress.md) | Mute findings for a window (add/list/rm). |
| `tui` | Interactive terminal UI — see [the TUI guide](../guides/tui.md). |
| `serve` | Web GUI + JSON API — see [the GUI guide](../guides/gui.md). |
| `version` | Print the version. |

## Connection flags

Accepted by every command that connects to Redis:

```text
<redis-url>                      redis://, rediss://, or unix:// (positional)
--host --port --db --username --password
--tls --tls-ca-cert --tls-cert --tls-key --tls-insecure
--socket-timeout --connect-timeout   seconds, default 5 or connection.timeout_seconds
--config <file>
```

A `<redis-url>` and explicit flags can be combined; flags override the URL.
Passwords also come from `REDIS_DOCTOR_PASSWORD`. The password is never printed —
see [Safety](../safety.md).

### TLS

The server certificate and host name are always checked, against the system's trusted
CAs or the file given with `--tls-ca-cert`. `--tls-insecure` turns the check off, so
anyone able to intercept the connection can read the password.

The same options work inside a `rediss://` URL, which is the way to set them in the
dashboard and in fleet files:

| Flag | URL parameter |
|---|---|
| `--tls-ca-cert` | `ssl_ca_certs=/path/ca.crt` |
| `--tls-cert` | `ssl_certfile=/path/client.crt` |
| `--tls-key` | `ssl_keyfile=/path/client.key` |
| `--tls-insecure` | `ssl_cert_reqs=none` |

## Common output flags

Where applicable: `--format terminal|markdown|json`, `--output <path>`,
`--fail-on none|warning|critical`, `--no-fail`. See
[Output & exit codes](../output-and-exit-codes.md).
