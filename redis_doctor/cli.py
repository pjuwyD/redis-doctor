"""Typer CLI: all subcommands."""

from __future__ import annotations

import os

import typer
from rich.console import Console
from rich.markup import escape

from . import __version__
from .config import ENV_PASSWORD, ENV_USERNAME, Config, ExpectConfig, load_config
from .connection import connect, parse_target, redact_url
from .errors import ConfigError, ExitCode, RedisDoctorError
from .logging import configure as configure_logging
from .models.report import Report, SkippedModule
from .output import json_out, terminal
from .pipeline import run_pipeline

app = typer.Typer(
    name="redis-doctor",
    help="Diagnose the production health of a Redis deployment.",
    no_args_is_help=True,
    add_completion=True,
)

# emoji=False: Rich would otherwise turn a key like lock:new:1 into an emoji.
console = Console(emoji=False)
err_console = Console(stderr=True, emoji=False)


# --- shared option groups -------------------------------------------------


def _timeouts(cfg: Config, socket_timeout: float | None, connect_timeout: float | None) -> dict:
    default = cfg.connection.timeout_seconds
    return {
        "socket_timeout": default if socket_timeout is None else socket_timeout,
        "connect_timeout": default if connect_timeout is None else connect_timeout,
    }


def _resolve_target(
    cfg: Config,
    url: str | None,
    host: str | None,
    port: int | None,
    db: int | None,
    username: str | None,
    password: str | None,
    tls: bool,
    tls_ca_cert: str | None,
    tls_cert: str | None,
    tls_key: str | None,
    tls_insecure: bool,
    socket_timeout: float | None,
    connect_timeout: float | None,
):
    username = username or os.environ.get(ENV_USERNAME)
    password = password or os.environ.get(ENV_PASSWORD)
    return parse_target(
        url,
        host=host,
        port=port,
        db=db,
        username=username,
        password=password,
        tls=tls,
        tls_ca_cert=tls_ca_cert,
        tls_cert=tls_cert,
        tls_key=tls_key,
        tls_insecure=tls_insecure,
        **_timeouts(cfg, socket_timeout, connect_timeout),
    )


def _run(fn) -> None:
    """Execute a command body, mapping RedisDoctorError to its exit code."""
    configure_logging()
    try:
        code = fn()
    except RedisDoctorError as e:
        err_console.print(f"[red]error:[/red] {escape(str(e))}")
        raise typer.Exit(e.exit_code) from e
    except typer.Exit:
        raise
    except Exception as e:  # noqa: BLE001 — last-resort guard -> exit 5
        err_console.print(f"[red]internal error:[/red] {escape(str(e))}")
        raise typer.Exit(ExitCode.INTERNAL_ERROR) from e
    raise typer.Exit(code or ExitCode.SUCCESS)


# --- output + exit-code helpers -------------------------------------------


def _split_csv(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [v.strip() for v in value.split(",") if v.strip()]


def _scan_overrides(
    sample_size: int | None,
    scan_count: int | None,
    max_scan_seconds: float | None,
    prefix_depth: int | None,
    prefix_separators: str | None,
) -> dict:
    mapping = {
        "sample_size": sample_size,
        "count": scan_count,
        "max_seconds": max_scan_seconds,
        "prefix_depth": prefix_depth,
        "prefix_separators": prefix_separators,
    }
    return {k: v for k, v in mapping.items() if v is not None}


def _expect(cfg: Config, role: str | None, replicas: bool) -> ExpectConfig:
    """The config's expectations, overridden by --expect-role / --expect-replicas."""
    if role not in (None, "master", "replica"):
        raise ConfigError(f"invalid --expect-role value: {role!r} (use master or replica)")
    return ExpectConfig(role=role or cfg.expect.role, replicas=replicas or cfg.expect.replicas)


def _check_fail_on(fail_on: str) -> None:
    if fail_on not in ("none", "warning", "critical"):
        raise ConfigError(f"invalid --fail-on value: {fail_on!r}")


def compute_exit_code(
    report: Report, fail_on: str, no_fail: bool, require_complete: bool = False
) -> int:
    """Map findings to the exit-code contract (Section 7.4). Findings win over gaps."""
    code = _findings_exit_code(report, fail_on, no_fail)
    if code == ExitCode.SUCCESS and require_complete and not no_fail and not report.complete:
        gaps = "; ".join(f"{g.module}: {g.reason}" for g in [*report.partial, *report.skipped])
        err_console.print(f"incomplete ({report.target}): {gaps}", markup=False, soft_wrap=True)
        return ExitCode.INCOMPLETE
    return code


def _findings_exit_code(report: Report, fail_on: str, no_fail: bool) -> int:
    if no_fail or fail_on == "none":
        return ExitCode.SUCCESS
    _check_fail_on(fail_on)
    if report.summary.critical > 0:
        return ExitCode.FINDINGS_CRITICAL
    if fail_on == "warning" and report.summary.warning > 0:
        return ExitCode.FINDINGS_WARNING
    return ExitCode.SUCCESS


def emit_report(report: Report, fmt: str, output: str | None) -> None:
    if fmt == "json":
        text = json_out.render_json(report)
    elif fmt == "markdown":
        from .output import markdown

        text = markdown.render_markdown(report)
    elif fmt == "terminal":
        if output:
            with open(output, "w") as fh:
                terminal.render(report, Console(file=fh, force_terminal=False, emoji=False))
        else:
            terminal.render(report, console)
        return
    else:
        raise ConfigError(f"invalid --format value: {fmt!r}")

    if output:
        with open(output, "w") as fh:
            fh.write(text)
    else:
        console.print(text, soft_wrap=True, markup=False, highlight=False)


def _active_suppressions(cfg) -> list | None:
    if not cfg.suppress.enabled:
        return None
    from .suppress import load_active

    return load_active(cfg.suppress.path)


def run_and_emit(
    *,
    conn: dict,
    config: str | None,
    fmt: str | None,
    output: str | None,
    fail_on: str | None,
    no_fail: bool,
    only: list[str] | None = None,
    skip: list[str] | None = None,
    options: dict | None = None,
    scan_overrides: dict | None = None,
    disable_dependencies: bool = False,
    expect_role: str | None = None,
    expect_replicas: bool = False,
    require_complete: bool = False,
) -> int:
    """Shared body for analysis subcommands: connect, run pipeline, emit, exit code."""
    cfg = load_config(config)
    if scan_overrides:
        cfg.scan = cfg.scan.model_copy(update=scan_overrides)
    cfg.expect = _expect(cfg, expect_role, expect_replicas)
    resolved_fmt = fmt or cfg.output.format
    resolved_fail_on = fail_on or cfg.output.fail_on
    target = _resolve_target(cfg, **conn)
    suppressions = _active_suppressions(cfg)
    safe = connect(target)
    try:
        report = run_pipeline(
            safe,
            cfg,
            options=options or {},
            only=only,
            skip=skip,
            disable_dependencies=disable_dependencies,
            suppressions=suppressions,
        )
    finally:
        safe.close()

    if cfg.history.enabled:
        from .history.store import HistoryStore

        HistoryStore(cfg.history.path).save(report)
    if cfg.notify.slack_webhook_url or cfg.notify.email or cfg.notify.webhook_url:
        from .notify import notify as send_notify

        send_notify(
            report, cfg.notify, resolved_fail_on if resolved_fail_on != "none" else "warning"
        )

    emit_report(report, resolved_fmt, output)
    return compute_exit_code(report, resolved_fail_on, no_fail, require_complete)


# --- analyze --------------------------------------------------------------


@app.command()
def analyze(
    url: str | None = typer.Argument(None, help="redis:// connection URL"),
    host: str | None = typer.Option(None),
    port: int | None = typer.Option(None),
    db: int | None = typer.Option(None),
    username: str | None = typer.Option(None),
    password: str | None = typer.Option(None),
    tls: bool = typer.Option(False, "--tls"),
    tls_ca_cert: str | None = typer.Option(None, "--tls-ca-cert"),
    tls_cert: str | None = typer.Option(None, "--tls-cert"),
    tls_key: str | None = typer.Option(None, "--tls-key"),
    tls_insecure: bool = typer.Option(
        False, "--tls-insecure", help="do not verify the server certificate"
    ),
    socket_timeout: float | None = typer.Option(
        None, "--socket-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    connect_timeout: float | None = typer.Option(
        None, "--connect-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    config: str | None = typer.Option(None, "--config"),
    fmt: str | None = typer.Option(None, "--format"),
    output: str | None = typer.Option(None, "--output"),
    fail_on: str | None = typer.Option(None, "--fail-on"),
    no_fail: bool = typer.Option(False, "--no-fail"),
    only: str | None = typer.Option(None, "--only", help="run only these modules"),
    skip: str | None = typer.Option(None, "--skip", help="skip these modules"),
    sample_size: int | None = typer.Option(None, "--sample-size"),
    scan_count: int | None = typer.Option(None, "--scan-count"),
    max_scan_seconds: float | None = typer.Option(None, "--max-scan-seconds"),
    prefix_depth: int | None = typer.Option(None, "--prefix-depth"),
    prefix_separators: str | None = typer.Option(None, "--prefix-separators"),
    expect_role: str | None = typer.Option(
        None, "--expect-role", help="warn unless the role is this: master or replica"
    ),
    expect_replicas: bool = typer.Option(
        False, "--expect-replicas", help="warn if a master has no replicas"
    ),
    require_complete: bool = typer.Option(
        False, "--require-complete", help="exit 6 if a check could not cover everything"
    ),
    fleet: str | None = typer.Option(None, "--fleet", help="fleet YAML of targets"),
) -> None:
    """Full diagnostic run (the primary command)."""

    conn = dict(
        url=url,
        host=host,
        port=port,
        db=db,
        username=username,
        password=password,
        tls=tls,
        tls_ca_cert=tls_ca_cert,
        tls_cert=tls_cert,
        tls_key=tls_key,
        tls_insecure=tls_insecure,
        socket_timeout=socket_timeout,
        connect_timeout=connect_timeout,
    )

    scan_overrides = _scan_overrides(
        sample_size, scan_count, max_scan_seconds, prefix_depth, prefix_separators
    )

    def body() -> int:
        if fleet:
            return _run_fleet(
                fleet,
                config=config,
                fmt=fmt,
                output=output,
                fail_on=fail_on,
                no_fail=no_fail,
                only=_split_csv(only),
                skip=_split_csv(skip),
                scan_overrides=scan_overrides,
                timeouts=(socket_timeout, connect_timeout),
                expect=(expect_role, expect_replicas),
                require_complete=require_complete,
            )
        return run_and_emit(
            conn=conn,
            config=config,
            fmt=fmt,
            output=output,
            fail_on=fail_on,
            no_fail=no_fail,
            only=_split_csv(only),
            skip=_split_csv(skip),
            scan_overrides=scan_overrides,
            expect_role=expect_role,
            expect_replicas=expect_replicas,
            require_complete=require_complete,
        )

    _run(body)


def _load_fleet(path: str) -> list[tuple[str, str, ExpectConfig | None]]:
    """Read a fleet file into (name, url, expectations) entries."""
    import yaml

    try:
        with open(path) as fh:
            spec = yaml.safe_load(fh) or {}
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"could not read fleet file {path}: {e}") from e

    targets = spec.get("targets") if isinstance(spec, dict) else None
    if not isinstance(targets, list) or not targets:
        raise ConfigError(f"fleet file {path} has no targets")
    entries = []
    for number, entry in enumerate(targets, 1):
        if not isinstance(entry, dict):
            entry = {"url": entry}
        url = entry.get("url")
        if not isinstance(url, str) or not url:
            raise ConfigError(f"fleet file {path}: target {number} has no url")
        name = str(entry.get("name") or redact_url(url))
        expect = None
        if "expect" in entry:
            try:
                expect = ExpectConfig.model_validate(entry["expect"])
            except ValueError as e:
                raise ConfigError(f"fleet file {path}: {name}: {e}") from e
        entries.append((name, url, expect))
    return entries


def _run_fleet(
    fleet_path: str,
    *,
    config: str | None,
    fmt: str | None,
    output: str | None,
    fail_on: str | None,
    no_fail: bool,
    only: list[str] | None,
    skip: list[str] | None,
    scan_overrides: dict,
    timeouts: tuple[float | None, float | None],
    expect: tuple[str | None, bool],
    require_complete: bool = False,
) -> int:
    """Run all targets in a fleet file sequentially and emit the combined result.

    JSON (the fleet default) is one combined document; markdown and terminal
    concatenate the per-instance reports.
    """
    cfg = load_config(config)
    cfg.scan = cfg.scan.model_copy(update=scan_overrides)
    cfg.expect = _expect(cfg, *expect)
    resolved_fail_on = fail_on or cfg.output.fail_on
    _check_fail_on(resolved_fail_on)
    entries = _load_fleet(fleet_path)

    suppressions = _active_suppressions(cfg)
    results = []  # (name, target_str, report-or-None, error-or-None)
    for name, url, own_expect in entries:
        target_cfg = cfg.model_copy(update={"expect": own_expect}) if own_expect else cfg
        try:
            target = parse_target(url, **_timeouts(cfg, *timeouts))
            safe = connect(target)
            try:
                report = run_pipeline(
                    safe, target_cfg, only=only, skip=skip, suppressions=suppressions
                )
            finally:
                safe.close()
            results.append((name, target.redacted_url(), report, None))
        except RedisDoctorError as e:
            results.append((name, redact_url(url), None, str(e)))

    _emit_fleet(results, fmt, output)
    if no_fail or (resolved_fail_on == "none" and not require_complete):
        return ExitCode.SUCCESS
    if any(report is None for _, _, report, _ in results):
        return ExitCode.CONNECTION_ERROR
    codes = {
        compute_exit_code(report, resolved_fail_on, no_fail, require_complete)
        for _, _, report, _ in results
    }
    findings_code = max(codes - {ExitCode.INCOMPLETE}, default=ExitCode.SUCCESS)
    return findings_code or max(codes)


def _emit_fleet(results: list[tuple], fmt: str | None, output: str | None) -> None:
    import json

    resolved_fmt = fmt or "json"
    if resolved_fmt == "terminal":

        def _emit(sink: Console) -> None:
            for name, target_str, report, error in results:
                sink.print(f"=== {name} ({target_str}) ===", markup=False)
                if report is None:
                    sink.print(f"error: {error}", markup=False)
                else:
                    terminal.render(report, sink)

        if output:
            with open(output, "w") as fh:
                _emit(Console(file=fh, force_terminal=False, emoji=False))
        else:
            _emit(console)
        return

    if resolved_fmt == "json":
        instances = [
            {"name": name, "target": target_str, "error": error}
            if report is None
            else {
                "name": name,
                "target": target_str,
                "score": report.health_score,
                "report": report.model_dump(mode="json"),
            }
            for name, target_str, report, error in results
        ]
        text = json.dumps({"instances": instances}, indent=2, default=str)
    elif resolved_fmt == "markdown":
        from .output import markdown

        blocks = []
        for name, target_str, report, error in results:
            header = f"**Instance:** {name} ({target_str})"
            body = f"**Error:** {error}" if report is None else markdown.render_markdown(report)
            blocks.append(f"{header}\n\n{body}")
        text = "\n\n---\n\n".join(blocks)
    else:
        raise ConfigError(f"invalid --format value: {fmt!r}")

    if output:
        with open(output, "w") as fh:
            fh.write(text)
    else:
        console.print(text, soft_wrap=True, markup=False, highlight=False)


@app.command(name="analyze-sentinel")
def analyze_sentinel(
    sentinel_node: list[str] = typer.Option(
        ..., "--sentinel-node", help="Sentinel host:port (repeatable)"
    ),
    master_name: str = typer.Option(..., "--master-name"),
    username: str | None = typer.Option(None, help="ACL user on the Sentinels"),
    password: str | None = typer.Option(None, help="password of the Sentinels"),
    sentinel_password: str | None = typer.Option(
        None, "--sentinel-password", help="same as --password, and wins over it"
    ),
    tls: bool = typer.Option(False, "--tls"),
    tls_ca_cert: str | None = typer.Option(None, "--tls-ca-cert"),
    tls_cert: str | None = typer.Option(None, "--tls-cert"),
    tls_key: str | None = typer.Option(None, "--tls-key"),
    tls_insecure: bool = typer.Option(
        False, "--tls-insecure", help="do not verify the server certificate"
    ),
    socket_timeout: float | None = typer.Option(
        None, "--socket-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    connect_timeout: float | None = typer.Option(
        None, "--connect-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    config: str | None = typer.Option(None, "--config"),
    fmt: str | None = typer.Option(None, "--format"),
    output: str | None = typer.Option(None, "--output"),
    fail_on: str | None = typer.Option(None, "--fail-on"),
    no_fail: bool = typer.Option(False, "--no-fail"),
) -> None:
    """Sentinel topology diagnostic."""
    from .analyzers.sentinel_rules import analyze_sentinel as run_sentinel
    from .collectors.sentinel import collect_sentinel
    from .pipeline import build_report

    def body() -> int:
        cfg = load_config(config)
        topo = collect_sentinel(
            sentinel_node,
            master_name,
            username=username,
            password=sentinel_password or password,
            tls=tls,
            tls_ca_cert=tls_ca_cert,
            tls_cert=tls_cert,
            tls_key=tls_key,
            tls_insecure=tls_insecure,
            **_timeouts(cfg, socket_timeout, connect_timeout),
        )
        findings = run_sentinel(topo, cfg)
        stats = {
            "sentinel": {
                "master_name": topo.master_name,
                "quorum": topo.quorum,
                "reachable_sentinels": topo.reachable_sentinels,
                "configured_sentinels": topo.configured_sentinels,
                "master_addrs": sorted(topo.master_addrs),
                "replicas": [
                    {"addr": r.addr, "lag_seconds": r.lag_seconds, "reachable": r.reachable}
                    for r in topo.replicas
                ],
                "errors": topo.errors,
            }
        }
        report = build_report(
            f"sentinel://{master_name}",
            findings,
            config=cfg,
            server=topo.server,
            stats=stats,
            skipped=[SkippedModule(module="sentinel", reason=e) for e in topo.errors],
        )
        emit_report(report, fmt or cfg.output.format, output)
        return compute_exit_code(report, fail_on or cfg.output.fail_on, no_fail)

    _run(body)


@app.command(name="analyze-cluster")
def analyze_cluster(
    url: str | None = typer.Argument(None),
    host: str | None = typer.Option(None),
    port: int | None = typer.Option(None),
    username: str | None = typer.Option(None),
    password: str | None = typer.Option(None),
    tls: bool = typer.Option(False, "--tls"),
    tls_ca_cert: str | None = typer.Option(None, "--tls-ca-cert"),
    tls_cert: str | None = typer.Option(None, "--tls-cert"),
    tls_key: str | None = typer.Option(None, "--tls-key"),
    tls_insecure: bool = typer.Option(
        False, "--tls-insecure", help="do not verify the server certificate"
    ),
    socket_timeout: float | None = typer.Option(
        None, "--socket-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    connect_timeout: float | None = typer.Option(
        None, "--connect-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    config: str | None = typer.Option(None, "--config"),
    fmt: str | None = typer.Option(None, "--format"),
    output: str | None = typer.Option(None, "--output"),
    fail_on: str | None = typer.Option(None, "--fail-on"),
    no_fail: bool = typer.Option(False, "--no-fail"),
) -> None:
    """Cluster diagnostic."""
    from .analyzers.cluster_rules import analyze_cluster as run_cluster
    from .collectors.cluster import collect_cluster
    from .pipeline import build_report

    def body() -> int:
        cfg = load_config(config)
        target = _resolve_target(
            cfg,
            url,
            host,
            port,
            None,
            username,
            password,
            tls,
            tls_ca_cert,
            tls_cert,
            tls_key,
            tls_insecure,
            socket_timeout,
            connect_timeout,
        )
        safe = connect(target)
        try:
            data = collect_cluster(safe)
        finally:
            safe.close()
        if not data.enabled:
            console.print("This instance is not running in cluster mode.")
            return ExitCode.SUCCESS
        findings = run_cluster(data)
        stats = {
            "cluster": {
                "state": data.state,
                "slots_assigned": data.slots_assigned,
                "uncovered_slots": data.uncovered_slots,
                "known_nodes": data.known_nodes,
                "size": data.size,
                "nodes": [
                    {
                        "addr": n.addr,
                        "role": n.role,
                        "slots": n.slots,
                        "keys": n.keys,
                        "used_memory": n.used_memory,
                        "clients": n.clients,
                        "failed": n.failed,
                        "reachable": n.reachable,
                    }
                    for n in data.nodes
                ],
            }
        }
        report = build_report(
            target.redacted_url(), findings, config=cfg, server=data.server, stats=stats
        )
        emit_report(report, fmt or cfg.output.format, output)
        return compute_exit_code(report, fail_on or cfg.output.fail_on, no_fail)

    _run(body)


@app.command(name="scan-keys")
def scan_keys(
    url: str | None = typer.Argument(None),
    host: str | None = typer.Option(None),
    port: int | None = typer.Option(None),
    db: int | None = typer.Option(None),
    username: str | None = typer.Option(None),
    password: str | None = typer.Option(None),
    tls: bool = typer.Option(False, "--tls"),
    tls_ca_cert: str | None = typer.Option(None, "--tls-ca-cert"),
    tls_cert: str | None = typer.Option(None, "--tls-cert"),
    tls_key: str | None = typer.Option(None, "--tls-key"),
    tls_insecure: bool = typer.Option(
        False, "--tls-insecure", help="do not verify the server certificate"
    ),
    socket_timeout: float | None = typer.Option(
        None, "--socket-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    connect_timeout: float | None = typer.Option(
        None, "--connect-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    config: str | None = typer.Option(None, "--config"),
    fmt: str | None = typer.Option(None, "--format"),
    output: str | None = typer.Option(None, "--output"),
    sample_size: int | None = typer.Option(None, "--sample-size"),
    scan_count: int | None = typer.Option(None, "--scan-count"),
    max_scan_seconds: float | None = typer.Option(None, "--max-scan-seconds"),
    prefix_depth: int | None = typer.Option(None, "--prefix-depth"),
    prefix_separators: str | None = typer.Option(None, "--prefix-separators"),
) -> None:
    """Keyspace + prefix report only."""
    conn = dict(
        url=url,
        host=host,
        port=port,
        db=db,
        username=username,
        password=password,
        tls=tls,
        tls_ca_cert=tls_ca_cert,
        tls_cert=tls_cert,
        tls_key=tls_key,
        tls_insecure=tls_insecure,
        socket_timeout=socket_timeout,
        connect_timeout=connect_timeout,
    )
    scan_overrides = _scan_overrides(
        sample_size, scan_count, max_scan_seconds, prefix_depth, prefix_separators
    )

    def body() -> int:
        return run_and_emit(
            conn=conn,
            config=config,
            fmt=fmt,
            output=output,
            fail_on="none",
            no_fail=True,
            only=["server", "keyspace"],
            scan_overrides=scan_overrides,
        )

    _run(body)


@app.command(name="inspect-stream")
def inspect_stream(
    url: str | None = typer.Argument(None),
    stream: str = typer.Argument(..., help="stream key name"),
    host: str | None = typer.Option(None),
    port: int | None = typer.Option(None),
    db: int | None = typer.Option(None),
    username: str | None = typer.Option(None),
    password: str | None = typer.Option(None),
    tls: bool = typer.Option(False, "--tls"),
    tls_ca_cert: str | None = typer.Option(None, "--tls-ca-cert"),
    tls_cert: str | None = typer.Option(None, "--tls-cert"),
    tls_key: str | None = typer.Option(None, "--tls-key"),
    tls_insecure: bool = typer.Option(
        False, "--tls-insecure", help="do not verify the server certificate"
    ),
    socket_timeout: float | None = typer.Option(
        None, "--socket-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    connect_timeout: float | None = typer.Option(
        None, "--connect-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    config: str | None = typer.Option(None, "--config"),
    fmt: str | None = typer.Option(None, "--format"),
    output: str | None = typer.Option(None, "--output"),
) -> None:
    """Deep single-stream diagnostic."""
    conn = dict(
        url=url,
        host=host,
        port=port,
        db=db,
        username=username,
        password=password,
        tls=tls,
        tls_ca_cert=tls_ca_cert,
        tls_cert=tls_cert,
        tls_key=tls_key,
        tls_insecure=tls_insecure,
        socket_timeout=socket_timeout,
        connect_timeout=connect_timeout,
    )

    def body() -> int:
        return run_and_emit(
            conn=conn,
            config=config,
            fmt=fmt,
            output=output,
            fail_on="none",
            no_fail=True,
            only=["server", "streams"],
            options={"stream_names": [stream]},
            disable_dependencies=True,
        )

    _run(body)


@app.command(name="inspect-clients")
def inspect_clients(
    url: str | None = typer.Argument(None),
    host: str | None = typer.Option(None),
    port: int | None = typer.Option(None),
    db: int | None = typer.Option(None),
    username: str | None = typer.Option(None),
    password: str | None = typer.Option(None),
    tls: bool = typer.Option(False, "--tls"),
    tls_ca_cert: str | None = typer.Option(None, "--tls-ca-cert"),
    tls_cert: str | None = typer.Option(None, "--tls-cert"),
    tls_key: str | None = typer.Option(None, "--tls-key"),
    tls_insecure: bool = typer.Option(
        False, "--tls-insecure", help="do not verify the server certificate"
    ),
    socket_timeout: float | None = typer.Option(
        None, "--socket-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    connect_timeout: float | None = typer.Option(
        None, "--connect-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    config: str | None = typer.Option(None, "--config"),
    fmt: str | None = typer.Option(None, "--format"),
    output: str | None = typer.Option(None, "--output"),
) -> None:
    """Client analysis only."""
    conn = dict(
        url=url,
        host=host,
        port=port,
        db=db,
        username=username,
        password=password,
        tls=tls,
        tls_ca_cert=tls_ca_cert,
        tls_cert=tls_cert,
        tls_key=tls_key,
        tls_insecure=tls_insecure,
        socket_timeout=socket_timeout,
        connect_timeout=connect_timeout,
    )

    def body() -> int:
        return run_and_emit(
            conn=conn,
            config=config,
            fmt=fmt,
            output=output,
            fail_on="none",
            no_fail=True,
            only=["server", "clients"],
        )

    _run(body)


@app.command(name="config-check")
def config_check(
    url: str | None = typer.Argument(None),
    host: str | None = typer.Option(None),
    port: int | None = typer.Option(None),
    db: int | None = typer.Option(None),
    username: str | None = typer.Option(None),
    password: str | None = typer.Option(None),
    tls: bool = typer.Option(False, "--tls"),
    tls_ca_cert: str | None = typer.Option(None, "--tls-ca-cert"),
    tls_cert: str | None = typer.Option(None, "--tls-cert"),
    tls_key: str | None = typer.Option(None, "--tls-key"),
    tls_insecure: bool = typer.Option(
        False, "--tls-insecure", help="do not verify the server certificate"
    ),
    socket_timeout: float | None = typer.Option(
        None, "--socket-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    connect_timeout: float | None = typer.Option(
        None, "--connect-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    config: str | None = typer.Option(None, "--config"),
    fmt: str | None = typer.Option(None, "--format"),
    output: str | None = typer.Option(None, "--output"),
    fail_on: str | None = typer.Option(None, "--fail-on"),
    no_fail: bool = typer.Option(False, "--no-fail"),
    expect_role: str | None = typer.Option(
        None, "--expect-role", help="warn unless the role is this: master or replica"
    ),
    expect_replicas: bool = typer.Option(
        False, "--expect-replicas", help="warn if a master has no replicas"
    ),
) -> None:
    """Config + persistence + replication risk only.

    The server module also runs so the summary header is populated.
    """
    conn = dict(
        url=url,
        host=host,
        port=port,
        db=db,
        username=username,
        password=password,
        tls=tls,
        tls_ca_cert=tls_ca_cert,
        tls_cert=tls_cert,
        tls_key=tls_key,
        tls_insecure=tls_insecure,
        socket_timeout=socket_timeout,
        connect_timeout=connect_timeout,
    )

    def body() -> int:
        return run_and_emit(
            conn=conn,
            config=config,
            fmt=fmt,
            output=output,
            fail_on=fail_on,
            no_fail=no_fail,
            only=["server", "config", "persistence", "replication"],
            expect_role=expect_role,
            expect_replicas=expect_replicas,
        )

    _run(body)


@app.command()
def report(
    input_json: str = typer.Argument(..., help="path to a saved JSON report"),
    fmt: str = typer.Option("terminal", "--format"),
    output: str | None = typer.Option(None, "--output"),
) -> None:
    """Re-render a saved JSON report in another format."""

    def body() -> int:
        import json

        try:
            with open(input_json) as fh:
                data = json.load(fh)
        except (OSError, json.JSONDecodeError) as e:
            raise ConfigError(f"could not read report {input_json}: {e}") from e
        try:
            rep = Report.model_validate(data)
        except Exception as e:
            raise ConfigError(f"invalid report schema: {e}") from e
        emit_report(rep, fmt, output)
        return ExitCode.SUCCESS

    _run(body)


@app.command()
def diff(
    before: str = typer.Argument(..., help="earlier report JSON"),
    after: str = typer.Argument(..., help="later report JSON"),
    fmt: str = typer.Option("terminal", "--format"),
    output: str | None = typer.Option(None, "--output"),
) -> None:
    """Diff two saved JSON reports."""
    from .history.diff import diff_reports, render_diff_text

    def body() -> int:
        try:
            before_rep = Report.model_validate_json(open(before).read())
            after_rep = Report.model_validate_json(open(after).read())
        except (OSError, ValueError) as e:
            raise ConfigError(f"could not load reports: {e}") from e
        d = diff_reports(before_rep, after_rep)
        text = d.model_dump_json(indent=2) if fmt == "json" else render_diff_text(d)
        if output:
            with open(output, "w") as fh:
                fh.write(text)
        else:
            console.print(text, markup=False, highlight=False)
        return ExitCode.SUCCESS

    _run(body)


@app.command()
def tui(
    url: str | None = typer.Argument(None),
    host: str | None = typer.Option(None),
    port: int | None = typer.Option(None),
    db: int | None = typer.Option(None),
    username: str | None = typer.Option(None),
    password: str | None = typer.Option(None),
    tls: bool = typer.Option(False, "--tls"),
    tls_ca_cert: str | None = typer.Option(None, "--tls-ca-cert"),
    tls_cert: str | None = typer.Option(None, "--tls-cert"),
    tls_key: str | None = typer.Option(None, "--tls-key"),
    tls_insecure: bool = typer.Option(
        False, "--tls-insecure", help="do not verify the server certificate"
    ),
    socket_timeout: float | None = typer.Option(
        None, "--socket-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    connect_timeout: float | None = typer.Option(
        None, "--connect-timeout", help="seconds; default connection.timeout_seconds, 5"
    ),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    """Interactive terminal UI."""
    conn = dict(
        url=url,
        host=host,
        port=port,
        db=db,
        username=username,
        password=password,
        tls=tls,
        tls_ca_cert=tls_ca_cert,
        tls_cert=tls_cert,
        tls_key=tls_key,
        tls_insecure=tls_insecure,
        socket_timeout=socket_timeout,
        connect_timeout=connect_timeout,
    )

    def body() -> int:
        try:
            from .tui.app import RedisDoctorTUI
        except ImportError as e:
            raise ConfigError(
                "the TUI requires the 'tui' extra: pip install 'redis-doctor[tui]'"
            ) from e

        cfg = load_config(config)
        target = _resolve_target(cfg, **conn)

        def run_analysis() -> Report:
            safe = connect(target)
            try:
                return run_pipeline(safe, cfg, suppressions=_active_suppressions(cfg))
            finally:
                safe.close()

        RedisDoctorTUI(run_analysis, target=target.redacted_url()).run()
        return ExitCode.SUCCESS

    _run(body)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8787, "--port"),
    config: str | None = typer.Option(None, "--config"),
    fleet: str | None = typer.Option(None, "--fleet", help="fleet YAML for the Fleet view"),
) -> None:
    """Launch the local web GUI + JSON API."""

    def body() -> int:
        try:
            from .gui.server import load_fleet
            from .gui.server import serve as run_server
        except ImportError as e:
            raise ConfigError(
                "the GUI requires the 'gui' extra: pip install 'redis-doctor[gui]'"
            ) from e
        cfg = load_config(config)
        fleet_targets = load_fleet(fleet) if fleet else None
        console.print(f"redis-doctor serving on http://{host}:{port}")
        run_server(host=host, port=port, config=cfg, fleet=fleet_targets)
        return ExitCode.SUCCESS

    _run(body)


# --- suppress (acknowledge / mute findings) -------------------------------

suppress_app = typer.Typer(help="Mute findings for a time window without disabling the rule.")
app.add_typer(suppress_app, name="suppress")


def _suppress_store(config: str | None):
    from .suppress import SuppressionStore

    return SuppressionStore(load_config(config).suppress.path)


@suppress_app.command("add")
def suppress_add(
    finding_id: str = typer.Argument(..., help="finding id, e.g. memory.high_usage"),
    for_: str = typer.Option("24h", "--for", help="duration: 30m, 24h, 7d, 2w"),
    affected: str | None = typer.Option(None, "--affected", help="scope to one key/prefix/addr"),
    target: str | None = typer.Option(None, "--target", help="scope to one redacted target"),
    reason: str = typer.Option("", "--reason"),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    """Suppress a finding for a window (default 24h)."""

    def body() -> int:
        from datetime import UTC, datetime

        from .suppress import parse_duration

        until = datetime.now(UTC) + parse_duration(for_)
        s = _suppress_store(config).add(
            finding_id, until, affected=affected, target=target, reason=reason
        )
        console.print(
            f"Suppressed [bold]{s.finding_id}[/bold]"
            + (f" (affected={s.affected})" if s.affected else "")
            + (f" (target={s.target})" if s.target else "")
            + f" until {s.until:%Y-%m-%d %H:%M} UTC  [dim]#{s.id}[/dim]"
        )
        return ExitCode.SUCCESS

    _run(body)


@suppress_app.command("list")
def suppress_list(
    all_: bool = typer.Option(False, "--all", help="include expired entries"),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    """List suppressions (active only by default)."""

    def body() -> int:
        from datetime import UTC, datetime

        rows = _suppress_store(config).list(active_only=not all_)
        if not rows:
            console.print("No suppressions.")
            return ExitCode.SUCCESS
        now = datetime.now(UTC)
        for s in rows:
            state = "active" if s.is_active(now) else "expired"
            scope = []
            if s.affected:
                scope.append(f"affected={s.affected}")
            if s.target:
                scope.append(f"target={s.target}")
            extra = ("  " + " ".join(scope)) if scope else ""
            reason = f"  ({s.reason})" if s.reason else ""
            console.print(
                f"#{s.id}  {s.finding_id}  until {s.until:%Y-%m-%d %H:%M} [{state}]{extra}{reason}"
            )
        return ExitCode.SUCCESS

    _run(body)


@suppress_app.command("rm")
def suppress_rm(
    suppression_id: int = typer.Argument(..., help="suppression id (from `suppress list`)"),
    config: str | None = typer.Option(None, "--config"),
) -> None:
    """Remove a suppression by id."""

    def body() -> int:
        ok = _suppress_store(config).remove(suppression_id)
        console.print(f"Removed #{suppression_id}" if ok else f"No suppression #{suppression_id}")
        return ExitCode.SUCCESS

    _run(body)


@app.command()
def version() -> None:
    """Print the redis-doctor version."""
    console.print(__version__)


if __name__ == "__main__":
    app()
