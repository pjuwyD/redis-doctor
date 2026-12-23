# Contributing

Bug reports and pull requests are welcome. For a bug, open an
[issue](https://github.com/pjuwyD/redis-doctor/issues) with the command you ran, its
output, and the Redis version. Remove key names and addresses you don't want public.

## Setup

You need Python 3.11 or newer.

```bash
git clone https://github.com/pjuwyD/redis-doctor && cd redis-doctor
python -m venv .venv && source .venv/bin/activate
pip install -e ".[all,dev]"
```

## Before you open a pull request

```bash
pytest -q
ruff check .
ruff format --check redis_doctor tests
```

These tests use a fake Redis, so no server is needed. If you have Docker, also run the
ones that start real servers (Redis 6.2, 7 and 8, Valkey, Dragonfly):

```bash
playwright install chromium   # once, for the dashboard test
pytest -m integration
```

The two PDF tests need
[Pango](https://doc.courtbouillon.org/weasyprint/stable/first_steps.html#installation) and
fail without it. CI runs everything on Python 3.11 to 3.14.

Add a test for what you change. The tool must stay read-only: every Redis command goes
through the [safety layer](docs/md/safety.md), which rejects anything that writes.

## Documentation

Edit the Markdown in `docs/md`, then rebuild the site and commit both:

```bash
python docs/tools/converter.py
```

## Finding your way around

- [Architecture](docs/md/developer/architecture.md)
- [Adding a module](docs/md/developer/adding-a-module.md), step by step
- [Rule engine](docs/md/developer/rule-engine.md): limits and turning rules off
- [Testing](docs/md/developer/testing.md)

Contributions are released under the [MIT license](LICENSE).
