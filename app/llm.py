import time
import httpx
from fastapi import HTTPException
from app.config import settings


def _call_ollama(model, messages, max_tokens, temperature):
    r = httpx.post(
        f"{settings.ollama_url}/api/chat",
        json={
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        },
        timeout=120.0,  # local models can be slow on a laptop
    )
    r.raise_for_status()
    data = r.json()
    return {
        "text": data["message"]["content"],
        "input_tokens": data.get("prompt_eval_count", 0),
        "output_tokens": data.get("eval_count", 0),
    }


def _call_cloud(model, messages, max_tokens, temperature):
    r = httpx.post(
        f"{settings.cloud_base_url}/chat/completions",
        headers={"Authorization": f"Bearer {settings.cloud_api_key}"},
        json={
            "model": settings.cloud_model or model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        },
        timeout=60.0,
    )
    r.raise_for_status()
    data = r.json()
    return {
        "text": data["choices"][0]["message"]["content"],
        "input_tokens": data["usage"]["prompt_tokens"],
        "output_tokens": data["usage"]["completion_tokens"],
    }


def call_llm(model, messages, max_tokens, temperature) -> dict:
    primary = _call_ollama if settings.provider == "ollama" else _call_cloud
    fallback = (
        _call_cloud
        if (primary is _call_ollama and settings.cloud_api_key)
        else None
    )

    last_error = None
    for attempt in range(3):
        try:
            return primary(model, messages, max_tokens, temperature)
        except (httpx.HTTPError, KeyError) as e:
            last_error = e
            time.sleep(2**attempt)  # wait 1s, 2s, 4s

    if fallback:  # primary failed 3 times: try the second provider once
        try:
            return fallback(model, messages, max_tokens, temperature)
        except (httpx.HTTPError, KeyError) as e:
            last_error = e

    raise HTTPException(
        status_code=502,
        detail=f"LLM provider failed: {type(last_error).__name__}",
    )
