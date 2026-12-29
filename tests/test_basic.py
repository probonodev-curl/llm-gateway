import uuid
import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app.llm as llm_module
import app.main as main_module
from app.config import settings
from app.main import app

client = TestClient(app)


def fake_llm(model, messages, max_tokens, temperature):
    return {"text": "fake answer", "input_tokens": 10, "output_tokens": 5}


def make_key(rate_limit_per_minute: int = 3, monthly_budget_usd: float = 5.0) -> str:
    r = client.post(
        "/admin/keys",
        headers={"X-Admin-Secret": settings.admin_secret},
        json={
            "name": "test",
            "rate_limit_per_minute": rate_limit_per_minute,
            "monthly_budget_usd": monthly_budget_usd,
        },
    )
    assert r.status_code == 200
    return r.json()["api_key"]


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_admin_secret_rejected():
    r = client.post(
        "/admin/keys",
        headers={"X-Admin-Secret": "wrong-secret"},
        json={"name": "test"},
    )
    assert r.status_code == 403


def test_invalid_key_rejected():
    r = client.post(
        "/v1/chat",
        headers={"X-API-Key": "nope"},
        json={"messages": [{"role": "user", "content": "hi"}]},
    )
    assert r.status_code == 401


def test_cache_and_rate_limit(monkeypatch):
    monkeypatch.setattr(main_module, "call_llm", fake_llm)
    key = make_key(rate_limit_per_minute=3)
    unique_prompt = f"unique test question {uuid.uuid4().hex}"
    body = {"messages": [{"role": "user", "content": unique_prompt}]}
    h = {"X-API-Key": key}

    first = client.post("/v1/chat", headers=h, json=body)
    assert first.status_code == 200
    assert first.json()["cache_hit"] is False
    assert first.json()["cost_usd"] > 0

    second = client.post("/v1/chat", headers=h, json=body)
    assert second.status_code == 200
    assert second.json()["cache_hit"] is True
    assert second.json()["cost_usd"] == 0.0

    third = client.post("/v1/chat", headers=h, json=body)
    assert third.status_code == 200

    fourth = client.post("/v1/chat", headers=h, json=body)
    assert fourth.status_code == 429
    assert "Retry-After" in fourth.headers


def test_nonzero_temperature_not_cached(monkeypatch):
    calls = {"count": 0}

    def counting_llm(model, messages, max_tokens, temperature):
        calls["count"] += 1
        return fake_llm(model, messages, max_tokens, temperature)

    monkeypatch.setattr(main_module, "call_llm", counting_llm)
    key = make_key(rate_limit_per_minute=10)
    body = {
        "messages": [{"role": "user", "content": f"temp test {uuid.uuid4().hex}"}],
        "temperature": 0.7,
    }
    h = {"X-API-Key": key}

    r1 = client.post("/v1/chat", headers=h, json=body).json()
    r2 = client.post("/v1/chat", headers=h, json=body).json()
    assert r1["cache_hit"] is False
    assert r2["cache_hit"] is False
    assert calls["count"] == 2


def test_budget_exhausted_returns_402(monkeypatch):
    monkeypatch.setattr(main_module, "call_llm", fake_llm)
    key = make_key(rate_limit_per_minute=10, monthly_budget_usd=0.000001)
    h = {"X-API-Key": key}

    first = client.post(
        "/v1/chat",
        headers=h,
        json={"messages": [{"role": "user", "content": f"budget 1 {uuid.uuid4().hex}"}]},
    )
    assert first.status_code == 200

    second = client.post(
        "/v1/chat",
        headers=h,
        json={"messages": [{"role": "user", "content": f"budget 2 {uuid.uuid4().hex}"}]},
    )
    assert second.status_code == 402


def test_usage_endpoint(monkeypatch):
    monkeypatch.setattr(main_module, "call_llm", fake_llm)
    key = make_key(rate_limit_per_minute=10)
    h = {"X-API-Key": key}
    body = {"messages": [{"role": "user", "content": f"usage test {uuid.uuid4().hex}"}]}

    client.post("/v1/chat", headers=h, json=body)
    client.post("/v1/chat", headers=h, json=body)

    usage = client.get("/v1/usage", headers=h)
    assert usage.status_code == 200
    data = usage.json()
    assert data["total_requests"] == 2
    assert data["cache_hits"] == 1
    assert data["cache_hit_rate"] == 0.5
    assert data["month_spend_usd"] > 0


def test_llm_retries_fallback_and_502(monkeypatch):
    sleeps = []
    monkeypatch.setattr(llm_module.time, "sleep", lambda s: sleeps.append(s))
    monkeypatch.setattr(llm_module.settings, "provider", "ollama")

    def fail_ollama(*args, **kwargs):
        raise httpx.ConnectError("Ollama down")

    monkeypatch.setattr(llm_module, "_call_ollama", fail_ollama)

    # Without cloud fallback -> retries 3 times (1s, 2s, 4s) then raises 502
    monkeypatch.setattr(llm_module.settings, "cloud_api_key", "")
    with pytest.raises(HTTPException) as exc:
        llm_module.call_llm("llama3.2:3b", [{"role": "user", "content": "hi"}], 50, 0.0)
    assert exc.value.status_code == 502
    assert sleeps == [1, 2, 4]

    # With cloud fallback -> falls back after 3 primary failures
    sleeps.clear()
    monkeypatch.setattr(llm_module.settings, "cloud_api_key", "fake-cloud-key")
    monkeypatch.setattr(
        llm_module,
        "_call_cloud",
        lambda *args, **kwargs: {"text": "cloud ok", "input_tokens": 5, "output_tokens": 3},
    )
    res = llm_module.call_llm("llama3.2:3b", [{"role": "user", "content": "hi"}], 50, 0.0)
    assert res["text"] == "cloud ok"
    assert sleeps == [1, 2, 4]
