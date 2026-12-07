"""Bring-your-own-key: each user may attach their own LLM provider key. It is encrypted at rest (Fernet), never returned by any
endpoint, never logged (redaction patterns cover key formats) and used only for that user's own agent runs and RAG answers.

Without a key the system falls back to the server's LLM (if configured and BYOK_REQUIRED=false) or to deterministic mode.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import logging
import socket
from datetime import datetime, timezone
from functools import lru_cache
from typing import Optional
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import services
from .config import settings
from .llm import LLMClient, LLMConfig, LLMError, PROVIDER_BASE_URLS, get_llm
from .models import User, UserLLMKey
from .schemas import LLMKeyIn, LLMKeyOut, LLMTestOut

log = logging.getLogger("secureshield.byok")


@lru_cache
def _fernet() -> Fernet:
    if settings.encryption_key:
        return Fernet(settings.encryption_key.encode())
    # development convenience only: derive a key from the JWT secret (get_settings refuses this outside development)
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("byok:" + settings.jwt_secret).encode()).digest()))


def encrypt(secret: str) -> str:
    return _fernet().encrypt(secret.encode()).decode()


def decrypt(token: str) -> Optional[str]:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None


def key_hint(key: str) -> str:
    return "..." + key[-4:]


def validate_base_url(url: str) -> str:
    """SSRF guard for custom endpoints: HTTPS only, no credentials in the URL, and every resolved address must be public."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise HTTPException(422, "base_url must be an https:// URL without credentials")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise HTTPException(422, "base_url host cannot be resolved") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise HTTPException(422, "base_url must point to a public host")
    return url.strip().rstrip("/")


def _row(db: Session, user: User) -> Optional[UserLLMKey]:
    return db.scalar(select(UserLLMKey).where(UserLLMKey.user_id == user.id))


def _require_enabled() -> None:
    if not settings.byok_enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "BYOK is disabled")


def effective_mode(db: Session, user: User) -> str:
    row = _row(db, user)
    if settings.byok_enabled and row and decrypt(row.key_ciphertext):
        return "byok"
    server = LLMClient()
    return "server" if server.enabled else "none"


def to_out(db: Session, user: User) -> LLMKeyOut:
    row = _row(db, user)
    mode = effective_mode(db, user)
    if row is None:
        return LLMKeyOut(configured=False, effective_mode=mode)  # type: ignore[arg-type]
    return LLMKeyOut(configured=True, provider=row.provider, model=row.model, base_url=row.base_url, key_hint=row.key_hint,
                     last_tested_at=row.last_tested_at, last_test_ok=row.last_test_ok, effective_mode=mode)  # type: ignore[arg-type]


def save_key(db: Session, user: User, data: LLMKeyIn) -> LLMKeyOut:
    _require_enabled()
    base_url: Optional[str] = None
    if data.provider == "custom":
        if not data.base_url:
            raise HTTPException(422, "base_url is required for provider 'custom'")
        base_url = validate_base_url(data.base_url)
    elif data.base_url:
        raise HTTPException(422, "base_url is only accepted for provider 'custom'")
    row = _row(db, user) or UserLLMKey(user_id=user.id)
    row.provider, row.model, row.base_url = data.provider, data.model, base_url
    row.key_ciphertext, row.key_hint = encrypt(data.api_key), key_hint(data.api_key)
    row.last_tested_at, row.last_test_ok = None, None
    db.add(row)
    services.audit(db, "LLM_KEY_SET", user=user, guardrail_ref="G10", details={"provider": data.provider, "model": data.model})  # never the key
    db.commit()
    return to_out(db, user)


def delete_key(db: Session, user: User) -> LLMKeyOut:
    _require_enabled()
    row = _row(db, user)
    if row:
        db.delete(row)
        services.audit(db, "LLM_KEY_DELETED", user=user, guardrail_ref="G10", details={})
        db.commit()
    return to_out(db, user)


def client_for(db: Session, user: User) -> Optional[LLMClient]:
    """The caller's own LLM client, or None (then the server default applies). Custom endpoints are re-validated on every use."""
    if not settings.byok_enabled:
        return None
    row = _row(db, user)
    if row is None:
        return None
    key = decrypt(row.key_ciphertext)
    if key is None:
        log.warning("stored LLM key of user %s cannot be decrypted (encryption key changed?)", user.id)
        return None
    base = ""
    if row.provider == "custom":
        try:
            base = validate_base_url(row.base_url or "")
        except HTTPException:
            return None
    return LLMClient(LLMConfig(row.provider, row.model, key, base, "byok"))


def test_key(db: Session, user: User) -> LLMTestOut:
    _require_enabled()
    client = client_for(db, user)
    if client is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No usable key is stored")
    try:
        client.complete("Reply with the single word OK.", "ping", max_tokens=8, timeout=15)
        ok, detail = True, "The provider accepted the key."
    except LLMError as exc:
        ok, detail = False, str(exc)
    row = _row(db, user)
    if row:
        row.last_tested_at, row.last_test_ok = datetime.now(timezone.utc), ok
    services.audit(db, "LLM_KEY_TESTED", user=user, guardrail_ref="G10", details={"ok": ok})
    db.commit()
    return LLMTestOut(ok=ok, detail=detail)


def llm_description() -> dict:
    return get_llm().describe()


SUPPORTED = tuple(PROVIDER_BASE_URLS) + ("custom",)
