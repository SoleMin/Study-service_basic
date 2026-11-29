import hashlib
import logging
import os

import redis.asyncio as redis
from redis.exceptions import RedisError

logger = logging.getLogger("cache")

TTL = int(os.getenv("CACHE_TTL", "60"))

# 설정이 바뀌면 같은 질문도 답이 달라질 수 있으므로 키에 넣는다
_CONFIG_TAG = "|".join(
    os.getenv(k, "") for k in ("LLM_MODEL", "EMBED_MODEL", "CHUNK_SIZE", "CHUNK_OVERLAP", "TOP_K", "RERANK")
)

_client = redis.Redis(
    host=os.getenv("REDIS_HOST", "localhost"),
    port=int(os.getenv("REDIS_PORT", "6379")),
    decode_responses=True,
    socket_connect_timeout=1,   # Redis가 죽어도 오래 기다리지 않는다
    socket_timeout=1,
)


def make_key(prefix: str, text: str) -> str:
    normalized = " ".join(text.lower().split())
    raw = f"{_CONFIG_TAG}|{normalized}"
    return f"{prefix}:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def get(key: str) -> str | None:
    try:
        return await _client.get(key)
    except RedisError as e:        # fail-open: 캐시 실패는 miss로 취급
        logger.warning("cache get failed: %s", e)
        return None


async def set(key: str, value: str) -> None:
    try:
        await _client.set(key, value, ex=TTL)
    except RedisError as e:
        logger.warning("cache set failed: %s", e)
