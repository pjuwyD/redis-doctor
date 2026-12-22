"""Sentinel collector (Section 9.15).

Connects to one or more Sentinel nodes using read-only SENTINEL subcommands and
builds a normalized topology for the analyzer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import redis

from ..connection import SafeRedis, connect, parse_target
from ..errors import ConfigError
from ..errors import ConnectionError as RDConnectionError
from ..models.server import ServerInfo
from .info import build_server_info, parse_info


def _s(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value) if value is not None else ""


def _i(d: dict, key: str, default: int = 0) -> int:
    try:
        return int(d.get(key, default))
    except (ValueError, TypeError):
        return default


@dataclass
class SentinelReplica:
    addr: str
    flags: str = ""
    lag_seconds: int = 0
    reachable: bool = True


@dataclass
class SentinelTopology:
    master_name: str
    quorum: int = 0
    reachable_sentinels: int = 0
    configured_sentinels: int = 0
    failover_timeout_ms: int = 0
    down_after_ms: int = 0
    master_addrs: set[str] = field(default_factory=set)
    replicas: list[SentinelReplica] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    server: ServerInfo | None = None


def _connect(node: str, options: dict[str, Any]) -> SafeRedis:
    host, _, port = node.rpartition(":")
    if not host:
        host, port = node, "26379"
    if not port.isdigit():
        raise ConfigError(f"invalid --sentinel-node {node!r}, expected host:port")
    return connect(parse_target(host=host.strip("[]"), port=int(port), **options))


def _server_info(sr: SafeRedis) -> ServerInfo | None:
    try:
        raw = sr.execute("INFO", "all")
    except redis.RedisError:
        return None  # an ACL may forbid it; only the report header needs it
    fields = parse_info(raw) if isinstance(raw, str) else dict(raw)
    return build_server_info(fields | {"role": "sentinel"})


def collect_sentinel(nodes: list[str], master_name: str, **options: Any) -> SentinelTopology:
    """Query each Sentinel. `options` are parse_target's credentials, TLS and timeouts.

    Raises if no Sentinel answers for the master: an empty topology has no findings
    and would read as healthy.
    """
    topo = SentinelTopology(master_name=master_name)
    if not nodes:
        raise RDConnectionError("at least one --sentinel-node is required")

    num_other = 0
    answered = False
    for node in nodes:
        try:
            sr = _connect(node, options)
        except RDConnectionError as e:
            topo.errors.append(f"sentinel {node} unreachable: {e}")
            continue
        topo.reachable_sentinels += 1
        try:
            master = sr.execute("SENTINEL", "MASTER", master_name) or {}
            master = {_s(k): _s(v) for k, v in master.items()} if isinstance(master, dict) else {}
            answered = True
            topo.server = topo.server or _server_info(sr)
            topo.quorum = _i(master, "quorum", topo.quorum)
            topo.failover_timeout_ms = _i(master, "failover-timeout", topo.failover_timeout_ms)
            topo.down_after_ms = _i(master, "down-after-milliseconds", topo.down_after_ms)
            num_other = max(num_other, _i(master, "num-other-sentinels"))

            addr = sr.execute("SENTINEL", "GET-MASTER-ADDR-BY-NAME", master_name)
            if isinstance(addr, (list, tuple)) and len(addr) >= 2:
                topo.master_addrs.add(f"{_s(addr[0])}:{_s(addr[1])}")

            _collect_replicas(sr, master_name, topo)
        except Exception as e:
            topo.errors.append(f"sentinel {node} query failed: {e}")
        finally:
            sr.close()

    if not answered:
        raise RDConnectionError(
            f"no Sentinel answered for master {master_name!r}:\n" + "\n".join(topo.errors)
        )

    topo.configured_sentinels = max(len(nodes), num_other + 1 if topo.reachable_sentinels else 0)
    return topo


def _collect_replicas(sr: SafeRedis, master_name: str, topo: SentinelTopology) -> None:
    if topo.replicas:
        return  # one sentinel's view is enough for the replica list
    try:
        replicas = sr.execute("SENTINEL", "REPLICAS", master_name) or []
    except redis.ResponseError:
        replicas = sr.execute("SENTINEL", "SLAVES", master_name) or []
    for r in replicas:
        rd: dict[str, Any] = {_s(k): _s(v) for k, v in r.items()} if isinstance(r, dict) else {}
        flags = rd.get("flags", "")
        down_ms = _i(rd, "master-link-down-time")
        reachable = not any(f in flags for f in ("s_down", "o_down", "disconnected"))
        topo.replicas.append(
            SentinelReplica(
                addr=f"{rd.get('ip', '?')}:{rd.get('port', '?')}",
                flags=flags,
                lag_seconds=down_ms // 1000,
                reachable=reachable,
            )
        )
