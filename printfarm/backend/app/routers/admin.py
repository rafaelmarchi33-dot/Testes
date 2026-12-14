"""Usuários, configurações, notificações, integrações, automações, auditoria e busca global."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..db import get_db, utcnow
from ..deps import audit, current_user, get_owned, org_select, require
from ..models import (
    AuditLog, AutomationRule, Integration, Notification, NotificationPreference, Order, Organization, Printer,
    PrintJob, Product, User, UserSession,
)
from ..security import PERMISSIONS, encrypt_json, has_permission, hash_password, password_problems
from ..services import automation
from ..services.notify import EVENT_TYPES
from .auth import ensure_roles, user_out

router = APIRouter(prefix="/api", tags=["admin"])


class UserIn(BaseModel):
    name: str
    email: EmailStr
    password: str
    role: str
    extra_permissions: list[str] = []


class UserPatch(BaseModel):
    name: str | None = None
    role: str | None = None
    active: bool | None = None
    extra_permissions: list[str] | None = None
    password: str | None = None


class OrgSettingsIn(BaseModel):
    name: str | None = None
    timezone: str | None = None
    auto_assign: bool | None = None
    auto_dispatch: bool | None = None
    telemetry_retention_days: int | None = None


class PrefIn(BaseModel):
    event_type: str
    channels: list[str]
    enabled: bool = True


class IntegrationIn(BaseModel):
    enabled: bool
    config: dict = {}
    secrets: dict[str, str] | None = None


class RuleIn(BaseModel):
    name: str
    trigger: str
    conditions: dict = {}
    action: str
    params: dict = {}
    enabled: bool = True


# --------------------------------------------------------------------------- usuários
@router.get("/users")
def list_users(user: User = Depends(require("users.manage")), db: Session = Depends(get_db)):
    roles = ensure_roles(db)
    db.commit()
    return {"users": [user_out(u) for u in db.scalars(org_select(User, user).order_by(User.name))],
            "roles": [{"key": r.key, "name": r.name, "permissions": r.permissions} for r in roles.values()],
            "permissions": PERMISSIONS}


@router.post("/users")
def create_user(body: UserIn, request: Request, user: User = Depends(require("users.manage")), db: Session = Depends(get_db)):
    roles = ensure_roles(db)
    if body.role not in roles:
        raise HTTPException(422, "Função inválida.")
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "E-mail já cadastrado.")
    problems = password_problems(body.password)
    if problems:
        raise HTTPException(422, " ".join(problems))
    u = User(organization_id=user.organization_id, role_id=roles[body.role].id, email=body.email.lower(), name=body.name,
             password_hash=hash_password(body.password), extra_permissions=[p for p in body.extra_permissions if p in PERMISSIONS])
    db.add(u)
    db.flush()
    db.refresh(u)
    audit(db, user.organization_id, "user.created", user_id=user.id, entity="user", entity_id=u.id,
          details={"email": u.email, "role": body.role}, request=request)
    db.commit()
    return user_out(u)


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserPatch, request: Request, user: User = Depends(require("users.manage")),
                db: Session = Depends(get_db)):
    u = get_owned(db, User, user_id, user)
    roles = ensure_roles(db)
    if u.id == user.id and (body.active is False or (body.role and body.role != "admin")):
        raise HTTPException(409, "Você não pode remover o próprio acesso de administrador.")
    if body.role:
        if body.role not in roles:
            raise HTTPException(422, "Função inválida.")
        u.role_id = roles[body.role].id
    if body.name:
        u.name = body.name
    if body.active is not None:
        u.active = body.active
        if not body.active:
            db.execute(update(UserSession).where(UserSession.user_id == u.id, UserSession.revoked_at.is_(None))
                       .values(revoked_at=utcnow()))
    if body.extra_permissions is not None:
        u.extra_permissions = [p for p in body.extra_permissions if p in PERMISSIONS]
    if body.password:
        problems = password_problems(body.password)
        if problems:
            raise HTTPException(422, " ".join(problems))
        u.password_hash = hash_password(body.password)
    audit(db, user.organization_id, "user.updated", user_id=user.id, entity="user", entity_id=u.id,
          details={k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "password"}, request=request)
    db.commit()
    db.refresh(u)
    return user_out(u)


# --------------------------------------------------------------------------- organização
@router.get("/settings")
def get_settings_org(user: User = Depends(current_user), db: Session = Depends(get_db)):
    org = db.get(Organization, user.organization_id)
    s = org.settings or {}
    from ..config import get_settings

    cfg = get_settings()
    return {"name": org.name, "timezone": org.timezone, "currency": org.currency,
            "auto_assign": bool(s.get("auto_assign")), "auto_dispatch": bool(s.get("auto_dispatch")),
            "telemetry_retention_days": s.get("telemetry_retention_days", 90),
            "system": {"ai_enabled": bool(cfg.anthropic_api_key), "storage": cfg.storage_backend,
                       "environment": cfg.environment, "redis": bool(cfg.redis_url)}}


@router.put("/settings")
def put_settings(body: OrgSettingsIn, request: Request, user: User = Depends(require("settings.manage")),
                 db: Session = Depends(get_db)):
    org = db.get(Organization, user.organization_id)
    data = body.model_dump(exclude_unset=True)
    if "name" in data and data["name"]:
        org.name = data.pop("name")
    if "timezone" in data and data["timezone"]:
        from zoneinfo import ZoneInfo

        try:
            ZoneInfo(data["timezone"])
        except Exception:
            raise HTTPException(422, "Fuso horário inválido.") from None
        org.timezone = data.pop("timezone")
    org.settings = dict(org.settings or {}, **{k: v for k, v in data.items() if v is not None})
    audit(db, org.id, "settings.updated", user_id=user.id, details=body.model_dump(exclude_unset=True), request=request)
    db.commit()
    return get_settings_org(user, db)


# --------------------------------------------------------------------------- notificações
@router.get("/notifications")
def list_notifications(unread: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Notification).where(Notification.user_id == user.id).order_by(Notification.created_at.desc()).limit(200)
    if unread:
        q = q.where(Notification.read_at.is_(None))
    rows = db.scalars(q).all()
    unread_count = len(db.scalars(select(Notification.id).where(Notification.user_id == user.id,
                                                                Notification.read_at.is_(None))).all())
    return {"unread": unread_count, "items": [
        {"id": n.id, "event_type": n.event_type, "severity": n.severity, "title": n.title, "body": n.body, "link": n.link,
         "delivered": n.delivered, "read": n.read_at is not None, "created_at": n.created_at.isoformat()} for n in rows]}


@router.post("/notifications/read")
def mark_read(ids: list[str] | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
    if ids:
        q = q.where(Notification.id.in_(ids))
    db.execute(q.values(read_at=utcnow()))
    db.commit()
    return {"ok": True}


@router.get("/notifications/preferences")
def get_prefs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    prefs = {p.event_type: p for p in db.scalars(select(NotificationPreference).where(NotificationPreference.user_id == user.id))}
    return [{"event_type": k, "label": v, "channels": prefs[k].channels if k in prefs else ["in_app"],
             "enabled": prefs[k].enabled if k in prefs else True} for k, v in EVENT_TYPES.items()]


@router.put("/notifications/preferences")
def set_pref(body: PrefIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.event_type not in EVENT_TYPES:
        raise HTTPException(422, "Evento inválido.")
    chans = [c for c in body.channels if c in ("in_app", "email", "telegram", "whatsapp", "webhook", "push")]
    p = db.scalar(select(NotificationPreference).where(NotificationPreference.user_id == user.id,
                                                       NotificationPreference.event_type == body.event_type))
    if p is None:
        p = NotificationPreference(user_id=user.id, event_type=body.event_type)
        db.add(p)
    p.channels, p.enabled = chans or ["in_app"], body.enabled
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- integrações
PROVIDERS = {
    "telegram": {"label": "Telegram", "secrets": ["bot_token"], "config": ["default_recipient"],
                 "help": "Crie um bot com @BotFather e informe o chat_id de destino."},
    "email": {"label": "E-mail (SMTP)", "secrets": ["password"], "config": ["host", "port", "user", "from", "default_recipient"],
              "help": "Qualquer servidor SMTP com STARTTLS."},
    "whatsapp": {"label": "WhatsApp Business (Cloud API)", "secrets": ["access_token"],
                 "config": ["phone_number_id", "default_recipient"],
                 "help": "Requer conta Meta Business verificada e número aprovado. Mensagens fora da janela de 24 h exigem template aprovado."},
    "webhook": {"label": "Webhook", "secrets": [], "config": ["url"], "help": "POST JSON para a URL informada."},
    "mercado_livre": {"label": "Mercado Livre (API oficial) — preparado", "secrets": ["client_secret"],
                      "config": ["client_id", "redirect_uri"],
                      "help": "Estrutura pronta para importar pedidos via OAuth oficial. Ativação requer app no DevCenter."},
}


@router.get("/integrations")
def list_integrations(user: User = Depends(require("integrations.manage")), db: Session = Depends(get_db)):
    current = {i.provider: i for i in db.scalars(org_select(Integration, user))}
    from ..config import get_settings

    out = []
    for key, meta in PROVIDERS.items():
        i = current.get(key)
        out.append({"provider": key, **meta, "enabled": bool(i and i.enabled), "config": i.config if i else {},
                    "has_secrets": bool(i and i.secrets_enc), "status": i.status if i else "not_configured",
                    "last_error": i.last_error if i else None})
    out.append({"provider": "anthropic", "label": "Anthropic Claude (IA)", "enabled": bool(get_settings().anthropic_api_key),
                "status": "configured" if get_settings().anthropic_api_key else "not_configured",
                "help": "Configurada por variável de ambiente ANTHROPIC_API_KEY no servidor.", "readonly": True})
    return out


@router.put("/integrations/{provider}")
def put_integration(provider: str, body: IntegrationIn, request: Request, user: User = Depends(require("integrations.manage")),
                    db: Session = Depends(get_db)):
    if provider not in PROVIDERS:
        raise HTTPException(404, "Integração desconhecida")
    i = db.scalar(org_select(Integration, user).where(Integration.provider == provider))
    if i is None:
        i = Integration(organization_id=user.organization_id, provider=provider)
        db.add(i)
    allowed = set(PROVIDERS[provider]["config"]) | {"recipients"}
    i.config = {k: v for k, v in body.config.items() if k in allowed}
    if body.secrets:
        from ..security import decrypt_json

        merged = decrypt_json(i.secrets_enc)
        merged.update({k: v for k, v in body.secrets.items() if v and k in PROVIDERS[provider]["secrets"]})
        i.secrets_enc = encrypt_json(merged)
    i.enabled = body.enabled
    i.status = "configured" if body.enabled else "disabled"
    audit(db, user.organization_id, "integration.updated", user_id=user.id, entity="integration",
          details={"provider": provider, "enabled": body.enabled}, request=request)
    db.commit()
    return {"ok": True}


@router.post("/integrations/{provider}/test")
def test_integration(provider: str, user: User = Depends(require("integrations.manage")), db: Session = Depends(get_db)):
    from ..services.notify import _dispatch_external

    i = db.scalar(org_select(Integration, user).where(Integration.provider == provider))
    status = _dispatch_external(provider, i, user, "Teste de notificação", "Mensagem de teste do M2M Print Farm OS.", None)
    return {"status": status}


# --------------------------------------------------------------------------- automações
@router.get("/automations")
def list_rules(user: User = Depends(require("automations.manage")), db: Session = Depends(get_db)):
    return {"rules": [{"id": r.id, "name": r.name, "trigger": r.trigger, "conditions": r.conditions, "action": r.action,
                       "params": r.params, "enabled": r.enabled, "run_count": r.run_count,
                       "last_run_at": r.last_run_at.isoformat() if r.last_run_at else None}
                      for r in db.scalars(org_select(AutomationRule, user).order_by(AutomationRule.created_at))],
            "triggers": automation.TRIGGERS, "actions": automation.ACTIONS}


def _check_rule(body: RuleIn):
    if body.trigger not in automation.TRIGGERS or body.action not in automation.ACTIONS:
        raise HTTPException(422, "Gatilho ou ação inválidos.")


@router.post("/automations")
def create_rule(body: RuleIn, user: User = Depends(require("automations.manage")), db: Session = Depends(get_db)):
    _check_rule(body)
    r = AutomationRule(organization_id=user.organization_id, **body.model_dump())
    db.add(r)
    db.commit()
    return {"id": r.id}


@router.put("/automations/{rule_id}")
def update_rule(rule_id: str, body: RuleIn, user: User = Depends(require("automations.manage")), db: Session = Depends(get_db)):
    _check_rule(body)
    r = get_owned(db, AutomationRule, rule_id, user)
    for k, v in body.model_dump().items():
        setattr(r, k, v)
    db.commit()
    return {"ok": True}


@router.delete("/automations/{rule_id}")
def delete_rule(rule_id: str, user: User = Depends(require("automations.manage")), db: Session = Depends(get_db)):
    db.delete(get_owned(db, AutomationRule, rule_id, user))
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- auditoria e busca
@router.get("/audit")
def audit_logs(limit: int = 200, action: str | None = None, user: User = Depends(require("audit.view")),
               db: Session = Depends(get_db)):
    q = select(AuditLog).where(AuditLog.organization_id == user.organization_id).order_by(AuditLog.ts.desc()).limit(min(limit, 2000))
    if action:
        q = q.where(AuditLog.action.ilike(f"%{action}%"))
    names = {u.id: u.name for u in db.scalars(org_select(User, user))}
    return [{"ts": a.ts.isoformat(), "user": names.get(a.user_id), "actor": a.actor, "action": a.action, "entity": a.entity,
             "entity_id": a.entity_id, "details": a.details, "ip": a.ip} for a in db.scalars(q)]


@router.get("/search")
def search(q: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if len(q.strip()) < 2:
        return []
    like = f"%{q.strip()}%"
    out = []
    if has_permission(user, "printers.view"):
        out += [{"type": "Impressora", "label": p.name, "sub": f"{p.brand} {p.model}", "link": f"/impressoras/{p.id}"}
                for p in db.scalars(org_select(Printer, user).where(Printer.name.ilike(like) | Printer.serial.ilike(like)).limit(5))]
    if has_permission(user, "orders.view"):
        out += [{"type": "Pedido", "label": o.code, "sub": o.customer, "link": f"/pedidos?id={o.id}"}
                for o in db.scalars(org_select(Order, user).where(Order.code.ilike(like) | Order.customer.ilike(like)).limit(5))]
    if has_permission(user, "products.view"):
        out += [{"type": "Produto", "label": p.name, "sub": p.sku or "", "link": f"/produtos?id={p.id}"}
                for p in db.scalars(org_select(Product, user).where(Product.name.ilike(like) | Product.sku.ilike(like)).limit(5))]
    if has_permission(user, "queue.view"):
        out += [{"type": "Trabalho", "label": j.name, "sub": j.status, "link": "/fila"}
                for j in db.scalars(org_select(PrintJob, user).where(PrintJob.name.ilike(like)).limit(5))]
    return out


