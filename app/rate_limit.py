import time
import redis
from fastapi import HTTPException
from app.config import settings
from app.models import ApiKey

r = redis.Redis.from_url(settings.redis_url, decode_responses=True)


def check_rate_limit(api_key: ApiKey):
    window = int(time.time() // 60)
    redis_key = f"rl:{api_key.id}:{window}"
    count = r.incr(redis_key)
    if count == 1:
        r.expire(redis_key, 70)  # auto-delete shortly after the window ends
    if count > api_key.rate_limit_per_minute:
        retry_after = 60 - int(time.time() % 60)
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(retry_after)},
        )
