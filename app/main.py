import time
from typing import List
from fastapi import FastAPI, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.db import Base, engine, get_db
from app.models import ApiKey, RequestLog, utc_now
from app.auth import get_api_key, require_admin, generate_key, hash_key
from app.rate_limit import check_rate_limit
from app.cache import make_cache_key, get_cached, set_cached
from app.llm import call_llm
from app.cost import calculate_cost

Base.metadata.create_all(bind=engine)
app = FastAPI(title="LLM Gateway")


# ---------- Schemas ----------
class Message(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(min_length=1, max_length=20000)


class ChatRequest(BaseModel):
    messages: List[Message]
    model: str = settings.default_model
    max_tokens: int = Field(default=500, ge=1, le=2000)
    temperature: float = Field(default=0.0, ge=0.0, le=1.0)


class CreateKeyRequest(BaseModel):
    name: str
    rate_limit_per_minute: int = 10
    monthly_budget_usd: float = 5.0


# ---------- Helpers ----------
def month_spend(db: Session, api_key_id: int) -> float:
    start = utc_now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = (
        db.query(func.coalesce(func.sum(RequestLog.cost_usd), 0.0))
        .filter(RequestLog.api_key_id == api_key_id, RequestLog.created_at >= start)
        .scalar()
    )
    return float(total)


# ---------- Routes ----------
@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/admin/keys", dependencies=[Depends(require_admin)])
def create_key(body: CreateKeyRequest, db: Session = Depends(get_db)):
    raw = generate_key()
    db.add(
        ApiKey(
            name=body.name,
            key_hash=hash_key(raw),
            rate_limit_per_minute=body.rate_limit_per_minute,
            monthly_budget_usd=body.monthly_budget_usd,
        )
    )
    db.commit()
    return {"api_key": raw, "note": "Save this now. It cannot be shown again."}


@app.post("/v1/chat")
def chat(
    body: ChatRequest,
    api_key: ApiKey = Depends(get_api_key),
    db: Session = Depends(get_db),
):
    start = time.time()

    # 1. Rate limit
    check_rate_limit(api_key)

    # 2. Budget
    if month_spend(db, api_key.id) >= api_key.monthly_budget_usd:
        raise HTTPException(status_code=402, detail="Monthly budget exhausted")

    messages = [m.model_dump() for m in body.messages]
    cache_key = make_cache_key(
        body.model, messages, body.max_tokens, body.temperature
    )

    # 3. Cache (only for deterministic requests)
    cacheable = body.temperature == 0.0
    if cacheable:
        hit = get_cached(cache_key)
        if hit:
            latency = int((time.time() - start) * 1000)
            db.add(
                RequestLog(
                    api_key_id=api_key.id,
                    model=body.model,
                    cost_usd=0.0,
                    latency_ms=latency,
                    cache_hit=True,
                    status="ok",
                )
            )
            db.commit()
            return {
                **hit,
                "cache_hit": True,
                "cost_usd": 0.0,
                "latency_ms": latency,
            }

    # 4. Call the LLM
    result = call_llm(body.model, messages, body.max_tokens, body.temperature)
    cost = calculate_cost(
        body.model, result["input_tokens"], result["output_tokens"]
    )
    if cacheable:
        set_cached(cache_key, result)

    # 5. Log
    latency = int((time.time() - start) * 1000)
    db.add(
        RequestLog(
            api_key_id=api_key.id,
            model=body.model,
            input_tokens=result["input_tokens"],
            output_tokens=result["output_tokens"],
            cost_usd=cost,
            latency_ms=latency,
            cache_hit=False,
            status="ok",
        )
    )
    db.commit()
    return {
        **result,
        "cache_hit": False,
        "cost_usd": cost,
        "latency_ms": latency,
    }


@app.get("/v1/usage")
def usage(api_key: ApiKey = Depends(get_api_key), db: Session = Depends(get_db)):
    rows = db.query(RequestLog).filter(RequestLog.api_key_id == api_key.id)
    total = rows.count()
    hits = rows.filter(RequestLog.cache_hit == True).count()  # noqa: E712
    spend = month_spend(db, api_key.id)
    return {
        "total_requests": total,
        "cache_hits": hits,
        "cache_hit_rate": round(hits / total, 2) if total else 0,
        "month_spend_usd": round(spend, 6),
        "monthly_budget_usd": api_key.monthly_budget_usd,
    }
