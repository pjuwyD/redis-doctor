"""Keyspace sampling engine (Section 6) + prefix grouping.

Uses SCAN with COUNT, never KEYS. Stops when the sample size or max scan time is
reached. Enriches each sampled key with type, TTL, memory, and element count so
the TTL, big-key, and type analyzers can reuse one sample.

One huge key in a large database is unlikely to be in the sample. If the sample is
incomplete, a second pass goes through all collections and streams with SCAN TYPE
and keeps the large ones, within the same time limit.
"""

from __future__ import annotations

import fnmatch
import sys
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import redis

from ..models.finding import Confidence
from ..models.sample import KeyInfo, KeySample
from .base import Collector

if TYPE_CHECKING:
    from ..pipeline import RunContext

# Size command per Redis type.
_SIZE_CMD = {
    "string": "STRLEN",
    "list": "LLEN",
    "set": "SCARD",
    "zset": "ZCARD",
    "hash": "HLEN",
    "stream": "XLEN",
}
MAX_STREAMS = 100
ENRICH_BATCH = 1000
_COLLECTIONS = ("stream", "hash", "zset", "set", "list")
UNTRIMMED_MIN_ELEMENTS = 1000


def tokenize_prefix(key: str, depth: int, separators: str) -> str:
    """Return the first `depth` tokens of a key joined by the first separator seen.

    `session:user:123` depth 2 -> `session:user`.
    """
    if not separators:
        return key
    # Build a split pattern of the separator characters.
    tokens: list[str] = []
    current = []
    seps_used: list[str] = []
    for ch in key:
        if ch in separators:
            tokens.append("".join(current))
            seps_used.append(ch)
            current = []
            if len(tokens) >= depth:
                break
        else:
            current.append(ch)
    if len(tokens) < depth:
        tokens.append("".join(current))
        return key if len(tokens) == 1 else _join(tokens, seps_used)
    return _join(tokens[:depth], seps_used[:depth])


def _join(tokens: list[str], seps: list[str]) -> str:
    out = tokens[0]
    for i, tok in enumerate(tokens[1:]):
        sep = seps[i] if i < len(seps) else ":"
        out += sep + tok
    return out


@dataclass
class PrefixStat:
    prefix: str
    count: int = 0
    memory_bytes: int = 0


@dataclass
class KeyspaceData:
    sample: KeySample
    dbsize: int = 0
    by_count: list[PrefixStat] = field(default_factory=list)
    by_memory: list[PrefixStat] = field(default_factory=list)
    type_distribution: dict[str, int] = field(default_factory=dict)
    # Large collections and the longest streams that are not in the sample.
    found: list[KeyInfo] = field(default_factory=list)
    stream_count: int = 0  # every stream seen, also those not kept in found
    unsearched: list[str] = field(default_factory=list)  # types the time limit cut off

    @property
    def all_keys(self) -> list[KeyInfo]:
        """For checks on single keys. Shares and ratios must use the sample alone."""
        return self.sample.keys + self.found


def group_prefixes(
    keys: list[KeyInfo], depth: int, separators: str
) -> tuple[list[PrefixStat], list[PrefixStat]]:
    stats: dict[str, PrefixStat] = {}
    for ki in keys:
        prefix = tokenize_prefix(ki.key, depth, separators)
        st = stats.setdefault(prefix, PrefixStat(prefix=prefix))
        st.count += 1
        st.memory_bytes += ki.memory_bytes or 0
    by_count = sorted(stats.values(), key=lambda s: s.count, reverse=True)
    by_memory = sorted(stats.values(), key=lambda s: s.memory_bytes, reverse=True)
    return by_count, by_memory


def _confidence(scanned: int, dbsize: int) -> Confidence:
    if dbsize <= 0:
        return Confidence.HIGH
    ratio = scanned / dbsize
    if ratio >= 0.5 or dbsize <= scanned:
        return Confidence.HIGH
    if ratio >= 0.05:
        return Confidence.MEDIUM
    return Confidence.LOW


class KeyspaceCollector(Collector):
    name = "keyspace"

    def collect(self, ctx: RunContext) -> KeyspaceData:
        scan = ctx.config.scan
        ignore_patterns = ctx.config.ignore.keys
        start = time.monotonic()

        try:
            dbsize = int(ctx.redis.execute("DBSIZE"))
        except Exception:
            dbsize = 0

        key_names = self._scan_keys(ctx, scan, ignore_patterns, start)
        scan_finished = self._scan_finished
        elapsed = time.monotonic() - start

        keys, vanished = self._enrich(ctx, key_names)
        if vanished:
            ctx.skip(
                "keyspace",
                f"MEMORY USAGE skipped for {vanished} keys: keys expired during scan",
                expected=True,
            )

        scanned = len(key_names)
        complete = scan_finished
        if not complete:
            ctx.sampled = True

        sample = KeySample(
            scanned=scanned,
            estimated_total=dbsize,
            duration_seconds=round(elapsed, 3),
            complete=complete,
            confidence=_confidence(scanned, dbsize),
            keys=keys,
        )

        by_count, by_memory = group_prefixes(keys, scan.prefix_depth, scan.prefix_separators)
        type_dist: dict[str, int] = {}
        for ki in keys:
            type_dist[ki.type] = type_dist.get(ki.type, 0) + 1

        data = KeyspaceData(
            sample=sample,
            dbsize=dbsize,
            by_count=by_count,
            by_memory=by_memory,
            type_distribution=type_dist,
            stream_count=type_dist.get("stream", 0),
        )
        if not complete:
            self._find_collections(ctx, data, set(key_names), start)
        return data

    def _find_collections(self, ctx, data: KeyspaceData, seen: set[str], start: float) -> None:
        """Add the streams and large collections that the sample missed."""
        if ctx.modules & {"bigkey", "types"}:
            types = _COLLECTIONS
        else:
            types = ("stream",) if "streams" in ctx.modules else ()
        elements = min(
            ctx.limits("bigkey.large_collection").large_collection,
            ctx.limits("bigkey.huge_collection").huge_collection,
            UNTRIMMED_MIN_ELEMENTS,
        )
        megabytes = min(
            ctx.limits("bigkey.big_memory").big_key_mb,
            ctx.limits("bigkey.huge_memory").huge_key_mb,
        )

        def is_large(ki: KeyInfo) -> bool:
            return (ki.element_count or 0) >= elements or (
                (ki.memory_bytes or 0) > megabytes * 1024 * 1024
            )

        failed: list[Exception] = []
        small_streams: list[KeyInfo] = []
        for i, ktype in enumerate(types):
            cursor = 0
            while True:
                if time.monotonic() - start >= ctx.config.scan.max_seconds:
                    data.unsearched = list(types[i:])
                    break
                try:
                    cursor, batch = ctx.redis.execute(
                        "SCAN", cursor, "COUNT", ctx.config.scan.count, "TYPE", ktype
                    )
                except redis.ResponseError:  # before Redis 6.0
                    data.unsearched = list(types[i:])
                    break
                cursor = int(cursor)
                names = [
                    k
                    for k in dict.fromkeys(map(_as_str, batch))
                    if k not in seen
                    and not any(fnmatch.fnmatch(k, p) for p in ctx.config.ignore.keys)
                ]
                seen.update(names)
                infos = self._measure(ctx, names, ktype, failed)
                data.found += self._add_ttl(ctx, [ki for ki in infos if is_large(ki)], failed)
                if ktype == "stream":
                    data.stream_count += len(infos)
                    small_streams += [ki for ki in infos if not is_large(ki)]
                    small_streams.sort(key=lambda ki: ki.element_count or 0, reverse=True)
                    del small_streams[MAX_STREAMS:]
                if cursor == 0:
                    break
            if data.unsearched:
                break
        data.found += self._add_ttl(ctx, small_streams, failed)
        if failed:
            ctx.skip("keyspace", f"{len(failed):,} key lookups failed: {failed[0]}")

    def _measure(self, ctx, names: list[str], ktype: str, failed: list) -> list[KeyInfo]:
        if not names:
            return []
        lookups = ((_SIZE_CMD[ktype],), ("MEMORY", "USAGE"))
        res = ctx.redis.pipe([(*cmd, k) for k in names for cmd in lookups])
        failed += _failures(res)
        return [
            KeyInfo(
                key=k,
                type=ktype,
                element_count=_as_int_or_none(res[2 * i]),
                memory_bytes=_as_int_or_none(res[2 * i + 1]),
            )
            for i, k in enumerate(names)
            if res[2 * i + 1] is not None  # expired in the meantime
        ]

    def _add_ttl(self, ctx, infos: list[KeyInfo], failed: list) -> list[KeyInfo]:
        if not infos:
            return []
        res = ctx.redis.pipe([("TTL", ki.key) for ki in infos])
        failed += _failures(res)
        for ki, ttl in zip(infos, res, strict=True):
            ki.ttl_seconds = _as_int(ttl, -1)
        return [ki for ki in infos if ki.ttl_seconds != -2]

    def _scan_keys(self, ctx, scan, ignore_patterns, start) -> list[str]:
        names: list[str] = []
        cursor = 0
        self._scan_finished = False
        while True:
            cursor, batch = ctx.redis.execute("SCAN", cursor, "COUNT", scan.count)
            cursor = int(cursor)
            for raw in batch:
                key = raw.decode() if isinstance(raw, bytes) else str(raw)
                if any(fnmatch.fnmatch(key, p) for p in ignore_patterns):
                    continue
                names.append(key)
            if cursor == 0:
                self._scan_finished = True
                break
            if len(names) >= scan.sample_size:
                break
            if (time.monotonic() - start) >= scan.max_seconds:
                break
        # SCAN may return the same key more than once.
        unique = list(dict.fromkeys(names))
        if len(unique) > scan.sample_size:
            self._scan_finished = False
        return unique[: scan.sample_size]

    def _enrich(self, ctx, key_names: list[str]) -> tuple[list[KeyInfo], int]:
        infos: list[KeyInfo] = []
        failed: list[Exception] = []
        # In batches, one pipeline for a full scan would hold millions of commands in memory.
        for i in range(0, len(key_names), ENRICH_BATCH):
            infos += self._enrich_batch(ctx, key_names[i : i + ENRICH_BATCH], failed)
        if failed:
            ctx.skip("keyspace", f"{len(failed):,} key lookups failed: {failed[0]}")
        return infos, sum(ki.type == "none" and ki.ttl_seconds == -2 for ki in infos)

    def _enrich_batch(self, ctx, key_names: list[str], failed: list) -> list[KeyInfo]:
        # Pass 1: TYPE, TTL, MEMORY USAGE per key.
        lookups = (("TYPE",), ("TTL",), ("MEMORY", "USAGE"))
        res = ctx.redis.pipe([(*cmd, k) for k in key_names for cmd in lookups])
        failed += _failures(res)

        infos: list[KeyInfo] = []
        for i, k in enumerate(key_names):
            ktype, ttl, mem = res[3 * i : 3 * i + 3]
            info = KeyInfo(
                key=k,
                type=sys.intern(_as_str(ktype) or "none"),
                ttl_seconds=_as_int(ttl, -1),
                memory_bytes=_as_int_or_none(mem),
            )
            infos.append(info)

        # Pass 2: element counts for collection types.
        sized = [ki for ki in infos if ki.type in _SIZE_CMD]
        if sized:
            res = ctx.redis.pipe([(_SIZE_CMD[ki.type], ki.key) for ki in sized])
            failed += _failures(res)
            for ki, value in zip(sized, res, strict=True):
                ki.element_count = _as_int_or_none(value)
        return infos


def _failures(replies: list) -> list[Exception]:
    """Lookups that failed, except where a key was replaced by one of another type."""
    return [r for r in replies if isinstance(r, Exception) and "WRONGTYPE" not in str(r)]


def _as_str(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, Exception):
        return "none"
    return str(value) if value is not None else "none"


def _as_int(value, default: int) -> int:
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


def _as_int_or_none(value):
    if value is None or isinstance(value, Exception):
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None
