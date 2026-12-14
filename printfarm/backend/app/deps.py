from __future__ import annotations

from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuditLog, User
from .security import decode_access_token, has_permission

bearer = HTTPBearer(auto_error=False)


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Autenticação necessária")
    data = decode_access_token(creds.credentials)
    if not data:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessão inválida ou expirada")
    user = db.get(User, data["sub"])
    if not user or not user.active or user.organization_id != data.get("org"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuário inativo")
    return user


def require(perm: str):
    def dep(user: User = Depends(current_user)) -> User:
        if not has_permission(user, perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Permissão necessária: {perm}")
        return user

    return dep


def get_owned(db: Session, model, obj_id: str, user: User):
    """Busca um registro garantindo que pertence à organização do usuário."""
    obj = db.get(model, obj_id)
    if obj is None or getattr(obj, "organization_id", None) != user.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Registro não encontrado")
    return obj


def org_select(model, user: User):
    return select(model).where(model.organization_id == user.organization_id)


def audit(
    db: Session,
    org_id: str | None,
    action: str,
    *,
    user_id: str | None = None,
    actor: str = "user",
    entity: str | None = None,
    entity_id: str | None = None,
    details: dict[str, Any] | None = None,
    request: Request | None = None,
):
    ip = None
    if request is not None:
        ip = request.headers.get("x-forwarded-for", request.client.host if request.client else None)
    db.add(AuditLog(
        organization_id=org_id, user_id=user_id, actor=actor, action=action, entity=entity,
        entity_id=entity_id, details=details or {}, ip=(ip or "")[:64] or None,
    ))
