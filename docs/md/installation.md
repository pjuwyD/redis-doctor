# Installation

Redis Doctor is a Python 3.11+ application. The core install has a small
dependency set (Typer, redis-py, Rich, Pydantic, PyYAML). Optional features live
behind extras.

## pip / pipx

```bash
pipx install redis-doctor      # isolated, on your PATH (recommended)
pip install redis-doctor       # into the current environment
```

The console entry point is `redis-doctor` (also runnable as `python -m redis_doctor`).

Upgrade with `pipx upgrade redis-doctor` or `pip install -U redis-doctor`.
`redis-doctor --install-completion` adds tab completion to your shell.

## Extras

| Extra | Adds | Pulls in |
|---|---|---|
| `tui` | the interactive [terminal UI](guides/tui.md) | Textual |
| `gui` | the [web dashboard](guides/gui.md), scheduling, PDF export | FastAPI, uvicorn, APScheduler, WeasyPrint |
| `all` | both of the above | |

```bash
pip install 'redis-doctor[tui]'
pip install 'redis-doctor[gui]'
pip install 'redis-doctor[all]'       # both
```

If you launch `tui` or `serve` without the matching extra, the tool exits with a
clear message telling you which extra to install (exit code `4`).

### WeasyPrint system libraries (PDF export)

PDF export renders HTML with WeasyPrint, which needs native libraries (Pango,
Cairo, GDK-PixBuf). On Debian/Ubuntu:

```bash
apt-get install -y libpango-1.0-0 libpangocairo-1.0-0 libgdk-pixbuf-2.0-0 libcairo2
```

Markdown and JSON export have no such requirement.

## Docker

Every release is on [Docker Hub](https://hub.docker.com/r/pjuwy/redis-doctor) for amd64
and arm64, as two images:

| Tags | Contains |
|---|---|
| `latest`, `1.2`, `1.2.0` | command line |
| `latest-gui`, `1.2-gui`, `1.2.0-gui` | command line and web dashboard, with PDF export |

```bash
docker run --rm pjuwy/redis-doctor analyze redis://host.docker.internal:6379
```

`host.docker.internal` is the machine Docker runs on. On Linux, also pass
`--add-host host.docker.internal:host-gateway`. To use a config file, mount it:

```bash
docker run --rm -v "$PWD/redis-doctor.yml:/config.yml:ro" pjuwy/redis-doctor \
  analyze redis://host.docker.internal:6379 --config /config.yml
```

The `-gui` image starts the [dashboard](guides/gui.md):

```bash
docker run -d -p 127.0.0.1:8787:8787 \
  -v redis-doctor:/home/doctor/.redis-doctor \
  pjuwy/redis-doctor:latest-gui
```

The volume keeps the stored reports and muted findings. The dashboard has
[no login](guides/gui.md#who-can-reach-it): without `127.0.0.1` in `-p`, anyone who can
reach the machine can use it.

Both run as an unprivileged user (uid 10001). To build them yourself:

```bash
docker build -t redis-doctor .                    # add --build-arg VERSION=x.y.z to set the version
docker build -t redis-doctor:gui --target gui .
```

## Standalone binary

Build a single self-contained executable with PyInstaller:

```bash
pip install pyinstaller
pyinstaller redis-doctor.spec     # produces dist/redis-doctor
./dist/redis-doctor analyze redis://localhost:6379
```

The spec bundles the default rule pack and excludes the heavy optional GUI/TUI
dependencies to keep the binary small.

## From source (development)

```bash
git clone https://github.com/pjuwyD/redis-doctor && cd redis-doctor
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,tui,gui]"
pytest -q
```

See [Testing](developer/testing.md) for how the test suite is structured and the
coverage gate.

## Verifying the install

```bash
redis-doctor version
redis-doctor --help
```
