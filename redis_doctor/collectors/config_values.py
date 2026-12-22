"""Config collector — CONFIG GET for the selected risk-relevant keys."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .base import Collector

if TYPE_CHECKING:
    from ..pipeline import RunContext

CONFIG_KEYS = [
    "maxmemory",
    "maxmemory-policy",
    "maxclients",
    "timeout",
    "tcp-keepalive",
    "appendonly",
    "save",
    "slowlog-log-slower-than",
    "slowlog-max-len",
    "client-output-buffer-limit",
    "notify-keyspace-events",
    "requirepass",
    "protected-mode",
]


class ConfigValuesCollector(Collector):
    name = "config_values"

    def collect(self, ctx: RunContext) -> dict[str, str]:
        values: dict[str, str] = {}
        for key in CONFIG_KEYS:
            res = ctx.redis.execute("CONFIG", "GET", key)
            # CONFIG GET returns [key, value] or a dict depending on client parsing.
            if isinstance(res, (list, tuple)):
                res = dict(zip(res[::2], res[1::2], strict=False))
            # Dragonfly answers with underscores in the names (tcp_keepalive).
            values.update({str(k).replace("_", "-"): str(v) for k, v in (res or {}).items()})
        return values
