import hashlib
import secrets
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session
from app.db import get_db
from app.models import ApiKey
from app.config import settings


def generate_key() -> str: 
    return "gw_" + secrets.token_urlsafe(32)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def get_api_key(
    x_api_key: str = Header(...),
    db: Session = Depends(get_db),
) -> ApiKey:
    record = db.query(ApiKey).filter(ApiKey.key_hash == hash_key(x_api_key)).first()
    if not record or not record.is_active:
        raise HTTPException(status_code=401, detail="Invalid or inactive API key")
    return record


def require_admin(x_admin_secret: str = Header(...)):
    if not secrets.compare_digest(x_admin_secret, settings.admin_secret):
        raise HTTPException(status_code=403, detail="Not allowed")
