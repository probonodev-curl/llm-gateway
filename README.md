# LLM Gateway

A lightweight backend gateway service built with FastAPI, Redis, SQLite, and Ollama that sits between client applications and LLM providers. Instead of letting every app manage keys, call models directly, and duplicate spend or latency, the gateway centralizes API-key authentication, per-key fixed-window rate limiting, deterministic response caching, retry-with-backoff and optional cloud fallback, and per-request token and equivalent-cost tracking.

## Request Flow

```text
Client --> [Auth] --> [Rate limit] --> [Budget check] --> [Cache lookup]
                                                               |
                 hit: return saved answer (cost = $0) <--------+
                 miss: call Ollama (3 retries w/ backoff, optional cloud fallback)
                       --> calculate tokens + equivalent cost --> save cache --> log --> respond
```

## Features

- **API-Key Authentication (`X-API-Key`)**: Admin-issued `gw_...` keys stored exclusively as SHA-256 hashes in SQLite (`api_keys`).
- **Admin Endpoint (`X-Admin-Secret`)**: Protected `POST /admin/keys` route using constant-time secret comparison (`secrets.compare_digest`).
- **Per-Key Rate Limiting**: Atomic fixed-window request counters in Redis returning `HTTP 429` with a `Retry-After` header.
- **Deterministic Response Caching**: Redis caching keyed on model, messages, `max_tokens`, and `temperature` when `temperature == 0.0`.
- **Retries & Optional Cloud Fallback**: Calls local Ollama (`/api/chat`) with 3 exponential-backoff attempts (1s, 2s, 4s), optional OpenAI-compatible cloud fallback, and `HTTP 502` on total failure.
- **Equivalent-Cost & Usage Tracking**: Estimates what requests would cost on a paid API, enforces per-key `monthly_budget_usd` (`HTTP 402`), logs every request in `request_logs`, and exposes `GET /v1/usage` plus `GET /health`.

## Note on Cost

Actual LLM spend with local Ollama inference is **$0**. The `cost_usd` and `month_spend_usd` fields represent an **equivalent-cost estimate** (using `REFERENCE_PRICE = (0.50, 1.50)` USD per 1M input/output tokens in `app/cost.py`) to enforce per-key monthly budgets and quantify the value of caching.

## How to Run

### 1. Prerequisites

- Python 3.11+
- [Ollama](https://ollama.com/) with `llama3.2:3b` pulled:
  ```bash
  ollama pull llama3.2:3b
  ```
- Redis running on `localhost:6379` (via WSL `redis-server`, native Windows Redis/Memurai, or Docker `docker run -d --name redis-gateway -p 6379:6379 redis:7`)

### 2. Setup

```bash
git clone <your-repo-url>
cd llm-gateway
python -m venv venv
```

Activate the virtual environment:

- **Windows (PowerShell):** `venv\Scripts\Activate.ps1`
- **Mac/Linux:** `source venv/bin/activate`

Install dependencies and configure `.env`:

```bash
pip install -r requirements.txt
cp .env.example .env
```

> **Windows 11 Note:** If Windows Smart App Control blocks SQLAlchemy's compiled `.pyd` extensions, reinstall SQLAlchemy in pure-Python mode:
> ```powershell
> $env:DISABLE_SQLALCHEMY_CEXT="1"; pip install --force-reinstall --no-binary sqlalchemy sqlalchemy
> ```

Edit `.env` and set a strong `ADMIN_SECRET` (and optionally `CLOUD_API_KEY` / `CLOUD_MODEL` for cloud fallback).

### 3. Start the Server

```bash
uvicorn app.main:app --reload
```

Interactive Swagger docs are available at `http://127.0.0.1:8000/docs`.

### 4. Run Tests (No Real LLM Required)

```bash
pytest -v
```

## Example `curl` Requests

### Health check

```bash
curl http://127.0.0.1:8000/health
```

Response:

```json
{"status": "ok"}
```

### Create an API key

```bash
curl -X POST http://127.0.0.1:8000/admin/keys \
  -H "X-Admin-Secret: YOUR_ADMIN_SECRET" \
  -H "Content-Type: application/json" \
  -d '{"name": "my-test-app", "rate_limit_per_minute": 10, "monthly_budget_usd": 1.0}'
```

Response:

```json
{
  "api_key": "gw_...",
  "note": "Save this now. It cannot be shown again."
}
```

### Send a chat request (cache miss, then cache hit)

```bash
curl -X POST http://127.0.0.1:8000/v1/chat \
  -H "X-API-Key: gw_YOURKEY" \
  -H "Content-Type: application/json" \
  -d '{"messages": [{"role": "user", "content": "Explain caching in one sentence."}]}'
```

Cache miss response shape:

```json
{
  "text": "...",
  "input_tokens": 31,
  "output_tokens": 24,
  "cache_hit": false,
  "cost_usd": 0.0000515,
  "latency_ms": 4200
}
```

Repeating the exact same request returns `cache_hit: true` and `cost_usd: 0.0` in milliseconds.

### Check usage

```bash
curl http://127.0.0.1:8000/v1/usage -H "X-API-Key: gw_YOURKEY"
```

Response shape:

```json
{
  "total_requests": 2,
  "cache_hits": 1,
  "cache_hit_rate": 0.5,
  "month_spend_usd": 0.000052,
  "monthly_budget_usd": 1.0
}
```

## Benchmark (Cache Miss vs Cache Hit)

Run `python benchmark.py` while the server, Redis, and Ollama are running:

*Pending live benchmark run on this machine.*

## Design Decisions

- **Why hash API keys?** Storing only SHA-256 hashes means a leaked `gateway.db` does not expose usable API keys.
- **Why cache only at `temperature == 0.0`?** Higher temperatures intentionally produce varied responses; caching them would defeat non-deterministic sampling.
- **Why fixed-window rate limiting?** Using Redis `INCR` + `EXPIRE` per 1-minute bucket is atomic, fast, and simple to reason about under concurrent load.
- **Why a local Ollama model?** It keeps inference free (`$0`), private on-device, and demonstrates that the gateway architecture is decoupled from the underlying LLM provider.

## Known Limitations & Future Work

- **Fixed-window burst edge**: Requests clustered around a minute boundary can briefly reach 2x the per-minute limit; upgrading to a sliding-window or token-bucket Lua script in Redis solves this.
- **SQLite & sync I/O**: Ideal for an MVP, while production should switch `DATABASE_URL` to PostgreSQL and use async endpoints with `httpx.AsyncClient` and `redis.asyncio`.
- **Non-streaming & exact cache**: Adding SSE streaming responses, semantic caching (embeddings), API-key rotation/revocation endpoints, and Prometheus/Grafana metrics are natural next upgrades.
