"""Senhas, tokens, criptografia de credenciais e permissões por função."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import get_settings
from .db import utcnow

_ph = PasswordHasher()

# --------------------------------------------------------------------------- permissões
PERMISSIONS = [
    "dashboard.view",
    "printers.view", "printers.control", "printers.manage",
    "gateways.manage",
    "cameras.view",
    "queue.view", "queue.manage",
    "production.view", "production.manage",
    "orders.view", "orders.manage",
    "products.view", "products.manage",
    "materials.view", "materials.manage",
    "finance.view", "finance.manage",
    "ai.use", "ai.approve",
    "maintenance.view", "maintenance.manage",
    "reports.view",
    "automations.manage",
    "integrations.manage",
    "users.manage",
    "settings.manage",
    "audit.view",
]

_VIEW = [p for p in PERMISSIONS if p.endswith(".view")]

ROLE_DEFAULTS: dict[str, tuple[str, list[str]]] = {
    "admin": ("Administrador", list(PERMISSIONS)),
    "operator": ("Operador", sorted(set(_VIEW) - {"finance.view", "audit.view"} | {
        "printers.control", "queue.manage", "production.manage", "orders.manage",
        "materials.manage", "maintenance.manage", "ai.use",
    })),
    "finance": ("Financeiro", sorted(set(_VIEW) | {"finance.manage", "ai.use"} - {"audit.view"})),
    "viewer": ("Consulta", sorted(set(_VIEW) - {"finance.view", "audit.view"})),
}


def has_permission(user, perm: str) -> bool:
    perms = set(user.role.permissions or []) | set(user.extra_permissions or [])
    return perm in perms


# --------------------------------------------------------------------------- senhas
def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def password_problems(password: str) -> list[str]:
    problems = []
    if len(password) < 10:
        problems.append("A senha precisa ter ao menos 10 caracteres.")
    if password.lower() == password or password.upper() == password:
        problems.append("Use letras maiúsculas e minúsculas.")
    if not any(c.isdigit() for c in password):
        problems.append("Inclua ao menos um número.")
    return problems


# --------------------------------------------------------------------------- tokens
def random_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def create_access_token(user_id: str, org_id: str, minutes: int | None = None, extra: dict | None = None) -> str:
    s = get_settings()
    now = utcnow()
    payload = {
        "sub": user_id,
        "org": org_id,
        "typ": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=minutes or s.access_token_minutes)).timestamp()),
        "jti": secrets.token_hex(8),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, s.secret_key, algorithm="HS256")


def decode_access_token(token: str) -> dict | None:
    try:
        data = jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return data if data.get("typ") == "access" else None


def sign_payload(payload: dict, ttl_seconds: int) -> str:
    """Token curto assinado (HMAC) — ex.: download de arquivo pelo gateway."""
    body = dict(payload, exp=int(time.time()) + ttl_seconds)
    raw = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode()).decode().rstrip("=")
    sig = hmac.new(get_settings().secret_key.encode(), raw.encode(), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def verify_signed(token: str) -> dict | None:
    try:
        raw, sig = token.rsplit(".", 1)
    except ValueError:
        return None
    expected = hmac.new(get_settings().secret_key.encode(), raw.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        return None
    pad = "=" * (-len(raw) % 4)
    try:
        body = json.loads(base64.urlsafe_b64decode(raw + pad))
    except Exception:
        return None
    if body.get("exp", 0) < time.time():
        return None
    return body


# --------------------------------------------------------------------------- criptografia de credenciais
# AES-256-GCM com nonce aleatório de 96 bits. Formato: "v1:" + base64url(nonce || ciphertext+tag)
_dev_key: bytes | None = None


def _key() -> bytes:
    global _dev_key
    key = get_settings().encryption_key
    if key:
        raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
        if len(raw) != 32:
            raise RuntimeError("ENCRYPTION_KEY deve ter 32 bytes em base64 (AES-256)")
        return raw
    if get_settings().is_production:
        raise RuntimeError("ENCRYPTION_KEY ausente")
    # Desenvolvimento: chave derivada do SECRET_KEY (produção exige ENCRYPTION_KEY — ver validate_production)
    if _dev_key is None:
        _dev_key = hashlib.sha256(("enc:" + get_settings().secret_key).encode()).digest()
    return _dev_key


def generate_encryption_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def encrypt_json(data: dict) -> str:
    nonce = os.urandom(12)
    ct = AESGCM(_key()).encrypt(nonce, json.dumps(data).encode(), b"m2m-v1")
    return "v1:" + base64.urlsafe_b64encode(nonce + ct).decode()


def decrypt_json(token: str | None) -> dict:
    if not token:
        return {}
    if not token.startswith("v1:"):
        raise RuntimeError("Formato de credencial desconhecido")
    blob = base64.urlsafe_b64decode(token[3:])
    try:
        return json.loads(AESGCM(_key()).decrypt(blob[:12], blob[12:], b"m2m-v1"))
    except InvalidTag:
        raise RuntimeError("Não foi possível descriptografar credenciais (ENCRYPTION_KEY mudou?)") from None


def mask_secret(value: str | None) -> str | None:
    if not value:
        return None
    return value[:2] + "•" * max(0, len(value) - 4) + value[-2:] if len(value) > 4 else "••••"


# --------------------------------------------------------------------------- limitação de tentativas
class RateLimiter:
    """Janela deslizante em memória; usa Redis quando disponível (multi-instância)."""

    def __init__(self):
        self._hits: dict[str, list[float]] = {}

    def hit(self, key: str, limit: int, window_s: int) -> bool:
        from .broker import redis_client

        r = redis_client()
        if r is not None:
            try:
                k = f"rl:{key}:{int(time.time() // window_s)}"
                n = r.incr(k)
                if n == 1:
                    r.expire(k, window_s)
                return n <= limit
            except Exception:
                pass
        now = time.time()
        hits = [t for t in self._hits.get(key, []) if now - t < window_s]
        hits.append(now)
        self._hits[key] = hits
        return len(hits) <= limit

    def reset(self):
        self._hits.clear()


rate_limiter = RateLimiter()
