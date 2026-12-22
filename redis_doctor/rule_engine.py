"""Rule engine (Section 10.1).

Loads the shipped default rule pack, applies user `rules:` overrides per rule ID,
and `ignore.rules` disabling. Analyzers ask `limits(rule_id)` for thresholds; the
pipeline asks `is_active(rule_id)` before emitting a finding.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from .config import Config, Thresholds
from .errors import ConfigError


def _default_pack_path() -> Path | None:
    # Packaged location (wheel) then dev/repo location.
    candidates = [
        Path(__file__).parent / "rules" / "default.yml",
        Path(__file__).parent.parent / "rules" / "default.yml",
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def _load_default_rules() -> dict[str, dict[str, Any]]:
    path = _default_pack_path()
    if path is None:
        return {}
    data = yaml.safe_load(path.read_text()) or {}
    return data.get("rules", {}) or {}


class RuleConfig:
    """Resolved configuration for one rule ID."""

    def __init__(self, rule_id: str, data: dict[str, Any]):
        self.id = rule_id
        self.enabled: bool = bool(data.get("enabled", True))
        self.params: dict[str, Any] = {k: v for k, v in data.items() if k != "enabled"}

    def get(self, key: str, default: Any = None) -> Any:
        return self.params.get(key, default)


# The global thresholds each rule uses, which are also the limits it accepts under `rules:`.
_RULE_THRESHOLDS: dict[str, tuple[str, ...]] = {
    "server.blocked_clients": ("blocked_client_warning", "blocked_client_critical"),
    "memory.high_usage": ("memory_warning_pct", "memory_critical_pct"),
    "memory.high_fragmentation": ("fragmentation_warning_ratio",),
    "bigkey.huge_memory": ("huge_key_mb",),
    "bigkey.big_memory": ("big_key_mb",),
    "bigkey.huge_collection": ("huge_collection",),
    "bigkey.large_collection": ("large_collection",),
    "streams.length_high": ("stream_length_warning",),
    "streams.pending_high": ("stream_pending_warning",),
    "streams.idle_consumer_with_pending": ("consumer_idle_warning_seconds",),
    "streams.many_inactive_consumers": ("consumer_idle_warning_seconds",),
    "clients.idle_many": (
        "idle_client_warning_seconds",
        "idle_client_warning_count",
        "idle_client_critical_count",
    ),
    "config.timeout_zero_with_idle": (
        "idle_client_warning_seconds",
        "idle_client_warning_count",
    ),
    "scripting.many_cached_scripts": ("cached_scripts_warning",),
    "scripting.scripts_high_memory": ("scripts_memory_warning_mb",),
    "scripting.eval_inline_repeated": ("eval_inline_warning",),
    "replication.lag_high": ("replica_lag_warning_seconds", "replica_lag_critical_seconds"),
    "sentinel.replica_lag_high": ("replica_lag_critical_seconds",),
}

# Shorter names accepted for some of them.
_ALIASES: dict[str, dict[str, str]] = {
    "memory.high_usage": {
        "warning_pct": "memory_warning_pct",
        "critical_pct": "memory_critical_pct",
    },
    "memory.high_fragmentation": {"warning_ratio": "fragmentation_warning_ratio"},
    "clients.idle_many": {
        "idle_seconds": "idle_client_warning_seconds",
        "warning_count": "idle_client_warning_count",
        "critical_count": "idle_client_critical_count",
    },
}

# Rule limits that have no global threshold.
_OWN_LIMITS = {"memory.high_usage_noeviction": ("usage_pct",)}


def _rule_thresholds(rule_id: str, override: dict[str, Any], base: Thresholds) -> Thresholds:
    allowed = _RULE_THRESHOLDS.get(rule_id, ())
    own = _OWN_LIMITS.get(rule_id, ())
    aliases = _ALIASES.get(rule_id, {})
    values: dict[str, Any] = {}
    for key, value in override.items():
        if key == "enabled" or key in own:
            continue
        name = aliases.get(key, key)
        if name not in allowed:
            takes = ", ".join(allowed + own) or "only enabled"
            raise ConfigError(f"rules.{rule_id}: unknown setting {key!r} (takes: {takes})")
        values[name] = value
    try:
        return Thresholds.model_validate(base.model_dump() | values)
    except ValidationError as e:
        raise ConfigError(f"rules.{rule_id}: {e}") from e


class RuleEngine:
    def __init__(
        self,
        rules: dict[str, dict[str, Any]],
        ignored: set[str],
        thresholds: Thresholds,
        overrides: dict[str, Thresholds],
    ):
        self._rules = rules
        self._ignored = ignored
        self._thresholds = thresholds
        self._overrides = overrides

    @classmethod
    def from_config(cls, config: Config) -> RuleEngine:
        merged = _load_default_rules()
        overrides: dict[str, Thresholds] = {}
        for rule_id, override in config.rules.items():
            override = override or {}
            merged[rule_id] = merged.get(rule_id, {}) | override
            overrides[rule_id] = _rule_thresholds(rule_id, override, config.thresholds)
        return cls(merged, set(config.ignore.rules), config.thresholds, overrides)

    def limits(self, rule_id: str) -> Thresholds:
        """The global thresholds, with this rule's own limits applied."""
        return self._overrides.get(rule_id, self._thresholds)

    def get(self, rule_id: str) -> RuleConfig:
        return RuleConfig(rule_id, self._rules.get(rule_id, {}))

    def is_active(self, rule_id: str) -> bool:
        if rule_id in self._ignored:
            return False
        return self.get(rule_id).enabled
