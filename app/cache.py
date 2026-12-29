import hashlib
import json
import redis
from app.config import settings

r = redis.Redis.from_url(settings.redis_url, decode_responses=True)


def make_cache_key(
    model: str, messages: list, max_tokens: int, temperature: float
) -> str:
    payload = json.dumps(
        {"m": model, "msgs": messages, "mt": max_tokens, "t": temperature},
        sort_keys=True,
    )
    return "cache:" + hashlib.sha256(payload.encode()).hexdigest()


def get_cached(key: str):
    value = r.get(key)
    return json.loads(value) if value else None


def set_cached(key: str, value: dict):
    r.setex(key, settings.cache_ttl_seconds, json.dumps(value))
