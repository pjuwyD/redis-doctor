# redis-doctor

Read-only health checks for Redis, Valkey and Dragonfly. It looks at memory, keys without a
TTL, big keys, streams, clients, slow commands, replication, persistence and security, and
explains each problem it finds with commands to check it and ways to fix it.

## Command line

```bash
docker run --rm pjuwy/redis-doctor analyze redis://host.docker.internal:6379
```

`host.docker.internal` is the machine Docker runs on. On Linux, also pass
`--add-host host.docker.internal:host-gateway`.

## Web dashboard

```bash
docker run -d -p 127.0.0.1:8787:8787 \
  -v redis-doctor:/home/doctor/.redis-doctor \
  pjuwy/redis-doctor:latest-gui
```

Then open http://localhost:8787. The volume keeps the stored reports. The dashboard has
**no login**, so keep the `127.0.0.1` in `-p`.

![The dashboard: score, critical count, and an overview of memory, keys and clients](https://raw.githubusercontent.com/pjuwyD/redis-doctor/main/docs/md/images/dashboard.png)

## Tags

| Tags | Contains |
|---|---|
| `latest`, `X.Y`, `X.Y.Z` | command line |
| `latest-gui`, `X.Y-gui`, `X.Y.Z-gui` | command line and web dashboard, with PDF export |

All tags are built for amd64 and arm64 and run as an unprivileged user (uid 10001).

## Links

- [Documentation](https://pjuwyd.github.io/redis-doctor/html/)
- [Source and issues](https://github.com/pjuwyD/redis-doctor)
- [Release notes](https://github.com/pjuwyD/redis-doctor/releases)
- [PyPI](https://pypi.org/project/redis-doctor/)

MIT license.
