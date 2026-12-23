"""Shared fixtures for the unit tests, backed by fakeredis."""

from __future__ import annotations

import pytest


@pytest.fixture
def fake_redis():
    import fakeredis

    server = fakeredis.FakeServer()
    return fakeredis.FakeStrictRedis(server=server, decode_responses=True)


@pytest.fixture
def safe_fake(fake_redis):
    from redis_doctor.connection import SafeRedis
    from redis_doctor.models.target import RedisTarget

    return SafeRedis(fake_redis, RedisTarget(host="fake"))
