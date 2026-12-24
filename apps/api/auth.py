"""
API-key authentication that FAILS CLOSED.

  RISK_API_KEYS="key1:alice,key2:bob"   -> X-API-Key must match one of them; the actor name is recorded in
                                           every audit event and trade
  RISK_AUTH_DISABLED=1                  -> development only: everyone is actor 'dev-anonymous'
  neither set                           -> every request is rejected with 401

An audit trail that does not say WHO did something is much less useful; v1 had no identity at all.
"""
from __future__ import annotations

import hmac
import os
from typing import Dict, Optional

from fastapi import Header, HTTPException


def _load_keys() -> Dict[str, str]:
    keys: Dict[str, str] = {}
    for part in os.getenv("RISK_API_KEYS", "").split(","):
        if ":" in part:
            k, actor = part.split(":", 1)
            if k.strip() and actor.strip():
                keys[k.strip()] = actor.strip()
    return keys


def require_actor(x_api_key: Optional[str] = Header(default=None, alias="X-API-Key")) -> str:
    if os.getenv("RISK_AUTH_DISABLED") == "1":
        return "dev-anonymous"
    if x_api_key:
        for key, actor in _load_keys().items():
            if hmac.compare_digest(key, x_api_key):
                return actor
    raise HTTPException(status_code=401, detail="missing or invalid API key")
