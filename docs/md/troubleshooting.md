# Troubleshooting

## Could not connect: connection refused

Nothing is listening at that address from where the tool runs. Inside Docker, `localhost`
is the container itself: use `host.docker.internal` for the host, or the service name on
the same Docker network.

## Connection closed by server

Usually a TLS server reached without TLS. Use `rediss://` or `--tls`.

## CERTIFICATE_VERIFY_FAILED

| The message says | Do this |
|---|---|
| self-signed certificate, unable to get local issuer certificate | pass your CA with `--tls-ca-cert ca.crt` |
| hostname mismatch, IP address mismatch | connect with a name or IP that is in the certificate |
| certificate has expired | renew it on the server |

In the dashboard and in fleet files, add `?ssl_ca_certs=/path/ca.crt` to the URL.
`--tls-insecure` skips the check. See [TLS](commands/index.md#tls).

## Authentication failed

- Write special characters in a URL password percent-encoded: `@` is `%40`, `/` is `%2F`
  and `#` is `%23`. Or put it in `REDIS_DOCTOR_PASSWORD`, where no encoding is needed.
- For an ACL user, set the username too.
- Fleet files and the dashboard don't read the environment variables. Put the credentials
  in the URL.

## "Skipped" modules in the report

The Redis user isn't allowed to run a command, or the server doesn't have it. Managed
services often block `CONFIG` and `ACL`. The rest of the report is still valid, but the
score only covers what was checked. See the
[permissions a full run needs](safety.md#least-privilege-user).

If you see "key lookups failed", the user is probably missing `+memory|usage`; the message
names the command.

## The key numbers look too low

The keyspace is sampled: 10,000 keys or 30 seconds, whichever comes first. The report shows
how many keys were scanned and how confident it is. Raise `scan.sample_size` and
`scan.max_seconds` in the [config file](configuration.md#scan-sampling). Streams and large
collections are searched for in all keys.

## The score is 0 but Redis works fine

Each kind of critical finding costs 15 points and each kind of warning 5, so 100 points can
go quickly. Go by the findings, not the number. [Mute](commands/suppress.md) the ones you
accept for now, or turn a rule off for good in the
[config file](configuration.md#rules-enable-disable-override).

## High fragmentation on a small instance

`memory.high_fragmentation` compares resident memory with used memory. With only a few
megabytes of data, the server's own memory dominates and the ratio is always high. It
is safe to ignore there.

## PDF export fails

PDF export needs WeasyPrint's system libraries, mainly Pango. See
[Installation](installation.md#weasyprint-system-libraries-pdf-export). Markdown export
works without them.

## `serve` or `tui` asks for an extra

The basic install has only the command line:

```bash
pipx install --force 'redis-doctor[all]'
```

## The dashboard port is in use

Pick another one with `redis-doctor serve --port 8788`.

## Something else

Exit code `5` means a bug in the tool. Please
[open an issue](https://github.com/pjuwyD/redis-doctor/issues) with the command, the
message and your Redis version. Check the text for key names or addresses first.
