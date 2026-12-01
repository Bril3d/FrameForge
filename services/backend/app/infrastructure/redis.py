from arq import create_pool
from arq.connections import ArqRedis, RedisSettings


async def create_redis_pool(redis_url: str) -> ArqRedis:
    """Create an async ARQ Redis connection pool from a DSN."""
    return await create_pool(RedisSettings.from_dsn(redis_url))


async def check_redis_health(pool: ArqRedis | None) -> tuple[bool, str | None]:
    """Verify Redis connectivity with a PING command."""
    if pool is None:
        return False, "pool_not_initialized"
    try:
        pong = await pool.ping()
        return bool(pong), None if pong else "ping_failed"
    except Exception as exc:
        return False, type(exc).__name__
