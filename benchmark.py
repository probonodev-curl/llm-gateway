import os
import sys
import time
import requests

from app.config import settings

BASE_URL = os.getenv("GATEWAY_URL", "http://127.0.0.1:8000")


def resolve_api_key() -> str:
    if len(sys.argv) > 1:
        return sys.argv[1]
    env_key = os.getenv("GATEWAY_API_KEY", "").strip()
    if env_key:
        return env_key

    resp = requests.post(
        f"{BASE_URL}/admin/keys",
        headers={"X-Admin-Secret": settings.admin_secret},
        json={"name": "benchmark", "rate_limit_per_minute": 20, "monthly_budget_usd": 5.0},
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()["api_key"]


def main():
    api_key = resolve_api_key()
    url = f"{BASE_URL}/v1/chat"
    headers = {"X-API-Key": api_key}
    body = {
        "messages": [{"role": "user", "content": "What is Redis? Answer briefly."}],
        "max_tokens": 120,
    }

    for i in range(5):
        t = time.time()
        resp = requests.post(url, headers=headers, json=body, timeout=130)
        resp.raise_for_status()
        data = resp.json()
        print(
            i,
            "cache_hit:",
            data.get("cache_hit"),
            "ms:",
            int((time.time() - t) * 1000),
            "cost:",
            data.get("cost_usd"),
        )
        time.sleep(1)


if __name__ == "__main__":
    main()
