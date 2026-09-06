import pytest

from sched_services import RedisUnavailable
from sched_services.redis import RedisManager, lock_key, rate_limit_key

pytestmark = pytest.mark.integration


def test_key_builders():
    assert rate_limit_key("voice", "fake") == "rl:voice:fake"
    assert lock_key("generate_duties") == "lock:cron:generate_duties"
    assert lock_key("generate_duties", "a b/c") == "lock:cron:generate_duties:a_b_c"
    assert len(rate_limit_key("k", "x" * 500)) <= 110
    with pytest.raises(ValueError):
        rate_limit_key("", "x")


async def test_rate_limit_boundary(redis: RedisManager, key_prefix: str):
    key = key_prefix + "rl"
    await redis.client.delete(key)
    results = [await redis.rate_limit.allow(key, limit=3, window_seconds=60) for _ in range(4)]
    assert results == [True, True, True, False]
    with pytest.raises(ValueError):
        await redis.rate_limit.allow(key, limit=0, window_seconds=60)


async def test_lock_lifecycle(redis: RedisManager, key_prefix: str):
    key = key_prefix + "lock"
    await redis.client.delete(key)
    token = await redis.lock.acquire(key, ttl_seconds=30)
    assert token is not None
    assert await redis.lock.acquire(key, ttl_seconds=30) is None
    assert await redis.lock.extend(key, token, ttl_seconds=60) is True
    assert await redis.lock.extend(key, "other", ttl_seconds=60) is False
    assert await redis.lock.release(key, "other") is False
    assert await redis.lock.release(key, token) is True
    assert await redis.lock.release(key, token) is False


async def test_ping_and_unavailable(redis: RedisManager):
    assert await redis.ping() is True
    dead = RedisManager("redis://127.0.0.1:1/0", socket_timeout_seconds=0.2)
    assert await dead.ping() is False
    with pytest.raises(RedisUnavailable):
        await dead.lock.acquire("x", ttl_seconds=1)
    await dead.aclose()
