# Rule engine

`rule_engine.py` decouples detection logic from policy. Analyzers ask it for
thresholds and the pipeline asks it whether a finding may be emitted.

## The rule pack

`rules/default.yml` lists **every** finding ID with its default `enabled` state and
the few limits that have no global threshold:

```yaml
rules:
  memory.high_usage_noeviction: { enabled: true, usage_pct: 85 }
  server.recent_restart: { enabled: true }
  ...
```

The pack is bundled into the wheel (and the PyInstaller binary) at
`redis_doctor/rules/default.yml`; the engine also finds it in the source tree
during development.

## Resolution

`RuleEngine.from_config(config)` merges, per rule ID:

```text
default.yml  <  config "rules:" overrides
```

and records `config.ignore.rules`. It exposes:

- `limits(rule_id) -> Thresholds` — the global thresholds with that rule's own limits
  applied. An unknown or invalid limit raises `ConfigError` when the config is loaded.
- `get(rule_id) -> RuleConfig` — `.enabled` plus a `params` dict, for the rare limit that
  has no global threshold (`usage_pct`).
- `is_active(rule_id) -> bool` — `enabled` **and** not in `ignore.rules`.

## How emission is gated

The pipeline filters every analyzer's output:

```python
findings = [f for f in findings if engine.is_active(f.id)]
```

So an analyzer always emits; the engine decides what survives. Disabling a rule
(`rules.<id>.enabled: false`) and ignoring it (`ignore.rules: [<id>]`) both remove
it — see [Configuration](../configuration.md#rules-enable-disable-override).

## Per-rule threshold overrides

An analyzer reads thresholds for the rule it is about to report, so an override under
`rules:` applies:

```python
limit = ctx.limits("streams.length_high").stream_length_warning
```

`_RULE_THRESHOLDS` in `rule_engine.py` lists the thresholds each rule accepts.

## Adding a new rule

1. Emit the finding from an analyzer with a new `category.name` ID.
2. Add the ID to `rules/default.yml` with `{ enabled: true }`, and any threshold it uses
   to `_RULE_THRESHOLDS`.
3. Document it in the [findings catalog](../findings-catalog.md).
4. Add a test asserting the ID and severity.
