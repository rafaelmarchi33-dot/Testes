from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import as_utc, get_db, utcnow
from ..deps import audit, current_user
from ..models import Organization, Role, User, UserSession
from ..security import (
    ROLE_DEFAULTS, create_access_token, hash_password, password_problems, random_token, rate_limiter, sha256,
    verify_password,
)
from ..services import automation, maintenance

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class SetupIn(BaseModel):
    organization: str
    name: str
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


def ensure_roles(db: Session) -> dict[str, Role]:
    roles = {r.key: r for r in db.scalars(select(Role))}
    for key, (name, perms) in ROLE_DEFAULTS.items():
        if key not in roles:
            roles[key] = Role(key=key, name=name, permissions=perms)
            db.add(roles[key])
        else:
            roles[key].permissions = perms  # mantém permissões padrão atualizadas
    db.flush()
    return roles


def create_organization(db: Session, name: str) -> Organization:
    s = get_settings()
    org = Organization(name=name, timezone=s.timezone, currency=s.currency, settings={})
    db.add(org)
    db.flush()
    automation.seed_defaults(db, org.id)
    maintenance.seed_default_plans(db, org.id)
    return org


def user_out(u: User) -> dict:
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role.key, "role_name": u.role.name,
            "permissions": sorted(set(u.role.permissions or []) | set(u.extra_permissions or [])),
            "organization_id": u.organization_id, "active": u.active,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None}


def issue_tokens(db: Session, user: User, request: Request) -> dict:
    refresh = random_token(48)
    s = get_settings()
    db.add(UserSession(user_id=user.id, refresh_hash=sha256(refresh),
                       user_agent=(request.headers.get("user-agent") or "")[:300],
                       ip=(request.client.host if request.client else None),
                       expires_at=utcnow() + timedelta(days=s.refresh_token_days)))
    return {"access_token": create_access_token(user.id, user.organization_id), "refresh_token": refresh,
            "token_type": "bearer", "expires_in": s.access_token_minutes * 60, "user": user_out(user)}


@router.get("/status")
def setup_status(db: Session = Depends(get_db)):
    has_users = (db.scalar(select(func.count()).select_from(User)) or 0) > 0
    return {"needs_setup": not has_users, "app": get_settings().app_name}


@router.post("/setup")
def setup(body: SetupIn, request: Request, db: Session = Depends(get_db)):
    """Primeiro acesso: cria a organização e o administrador. Bloqueado depois que existir um usuário."""
    if db.scalar(select(func.count()).select_from(User)):
        raise HTTPException(409, "O sistema já foi configurado.")
    problems = password_problems(body.password)
    if problems:
        raise HTTPException(422, " ".join(problems))
    roles = ensure_roles(db)
    org = create_organization(db, body.organization)
    user = User(organization_id=org.id, role_id=roles["admin"].id, email=body.email.lower(), name=body.name,
                password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    db.refresh(user)
    audit(db, org.id, "setup", user_id=user.id, entity="organization", entity_id=org.id, request=request)
    out = issue_tokens(db, user, request)
    db.commit()
    return out


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "?"
    if not rate_limiter.hit(f"login-ip:{ip}", 20, 300):
        raise HTTPException(429, "Muitas tentativas. Aguarde alguns minutos.")
    s = get_settings()
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    now = utcnow()
    if user and user.locked_until and as_utc(user.locked_until) > now:
        raise HTTPException(423, "Conta temporariamente bloqueada por tentativas inválidas.")
    if not user or not user.active or not verify_password(body.password, user.password_hash):
        if user:
            user.failed_logins = (user.failed_logins or 0) + 1
            audit(db, user.organization_id, "auth.login_failed", user_id=user.id, request=request)
            if user.failed_logins >= s.login_max_attempts:
                user.locked_until = now + timedelta(minutes=s.login_lockout_minutes)
                user.failed_logins = 0
                audit(db, user.organization_id, "auth.locked", user_id=user.id, request=request)
            db.commit()
        raise HTTPException(401, "E-mail ou senha inválidos.")
    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    audit(db, user.organization_id, "auth.login", user_id=user.id, request=request)
    out = issue_tokens(db, user, request)
    db.commit()
    return out


@router.post("/refresh")
def refresh(body: RefreshIn, request: Request, db: Session = Depends(get_db)):
    sess = db.scalar(select(UserSession).where(UserSession.refresh_hash == sha256(body.refresh_token)))
    if not sess or sess.revoked_at or as_utc(sess.expires_at) < utcnow():
        raise HTTPException(401, "Sessão expirada. Faça login novamente.")
    user = db.get(User, sess.user_id)
    if not user or not user.active:
        raise HTTPException(401, "Usuário inativo.")
    sess.revoked_at = utcnow()  # rotação de refresh token
    out = issue_tokens(db, user, request)
    db.commit()
    return out


@router.post("/logout")
def logout(body: RefreshIn, db: Session = Depends(get_db)):
    sess = db.scalar(select(UserSession).where(UserSession.refresh_hash == sha256(body.refresh_token)))
    if sess and not sess.revoked_at:
        sess.revoked_at = utcnow()
        db.commit()
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    org = db.get(Organization, user.organization_id)
    return {"user": user_out(user), "organization": {"id": org.id, "name": org.name, "timezone": org.timezone,
                                                      "currency": org.currency}}


@router.post("/password")
def change_password(body: PasswordIn, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Senha atual incorreta.")
    problems = password_problems(body.new_password)
    if problems:
        raise HTTPException(422, " ".join(problems))
    user.password_hash = hash_password(body.new_password)
    for s in db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))):
        s.revoked_at = utcnow()
    audit(db, user.organization_id, "auth.password_changed", user_id=user.id, request=request)
    db.commit()
    return {"ok": True}


@router.get("/sessions")
def sessions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None),
                                                UserSession.expires_at > utcnow())
                      .order_by(UserSession.created_at.desc())).all()
    return [{"id": s.id, "user_agent": s.user_agent, "ip": s.ip, "created_at": s.created_at.isoformat(),
             "expires_at": s.expires_at.isoformat()} for s in rows]


@router.delete("/sessions/{session_id}")
def revoke_session(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = db.get(UserSession, session_id)
    if not s or s.user_id != user.id:
        raise HTTPException(404, "Sessão não encontrada")
    s.revoked_at = utcnow()
    db.commit()
    return {"ok": True}
