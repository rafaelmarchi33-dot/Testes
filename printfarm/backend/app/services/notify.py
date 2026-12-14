"""Notificações em tempo real e canais externos (Telegram, e-mail, WhatsApp Business, webhook).

Canais externos só são usados quando configurados em Integrações; caso contrário a
notificação fica registrada como "canal não configurado" — nunca como enviada.
"""
from __future__ import annotations

import logging
import smtplib
import threading
from datetime import timedelta
from email.message import EmailMessage

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..broker import broker
from ..config import get_settings
from ..db import utcnow
from ..models import Integration, Notification, NotificationPreference, User
from ..security import decrypt_json

log = logging.getLogger("m2m.notify")

EVENT_TYPES = {
    "print_finished": "Impressão concluída",
    "print_failed": "Impressão interrompida / falha",
    "printer_offline": "Impressora offline",
    "failure_detected": "Falha identificada",
    "thermal_anomaly": "Temperatura anormal",
    "low_filament": "Filamento baixo",
    "order_overdue": "Pedido atrasado",
    "maintenance_due": "Manutenção pendente",
    "gateway_offline": "Gateway desconectado",
    "ai_action_pending": "Ação aguardando aprovação",
    "queue": "Fila de impressão",
    "automation": "Automação",
}

# quais permissões recebem cada tipo de evento
EVENT_AUDIENCE = {
    "order_overdue": "orders.view",
    "low_filament": "materials.view",
    "maintenance_due": "maintenance.view",
    "ai_action_pending": "ai.approve",
}


def notify(
    db: Session,
    org_id: str,
    event_type: str,
    title: str,
    body: str = "",
    *,
    severity: str = "info",
    link: str | None = None,
    dedupe_key: str | None = None,
    dedupe_minutes: int = 30,
) -> int:
    """Cria notificações para os usuários da organização respeitando preferências. Retorna quantas."""
    from ..security import has_permission

    if dedupe_key:
        since = utcnow() - timedelta(minutes=dedupe_minutes)
        exists = db.scalar(select(Notification.id).where(
            Notification.organization_id == org_id, Notification.dedupe_key == dedupe_key,
            Notification.created_at >= since).limit(1))
        if exists:
            return 0
    perm = EVENT_AUDIENCE.get(event_type, "printers.view")
    users = db.scalars(select(User).where(User.organization_id == org_id, User.active.is_(True))).all()
    prefs = {
        (p.user_id): p for p in db.scalars(select(NotificationPreference).where(
            NotificationPreference.event_type == event_type,
            NotificationPreference.user_id.in_([u.id for u in users]) if users else False)).all()
    }
    created = 0
    external: list[tuple[User, list[str], Notification]] = []
    for u in users:
        if not has_permission(u, perm):
            continue
        pref = prefs.get(u.id)
        if pref is not None and not pref.enabled:
            continue
        channels = (pref.channels if pref else ["in_app"]) or ["in_app"]
        n = Notification(organization_id=org_id, user_id=u.id, event_type=event_type, severity=severity,
                         title=title[:200], body=body[:1000], link=link, dedupe_key=dedupe_key,
                         delivered={"in_app": "ok"})
        db.add(n)
        created += 1
        ext = [c for c in channels if c != "in_app"]
        if ext:
            external.append((u, ext, n))
    db.flush()
    broker.publish(org_id, "notification", {"event_type": event_type, "title": title, "body": body,
                                            "severity": severity, "link": link})
    if external:
        integrations = {i.provider: i for i in db.scalars(select(Integration).where(
            Integration.organization_id == org_id)).all()}
        for u, chans, n in external:
            for ch in chans:
                n.delivered = dict(n.delivered, **{ch: _dispatch_external(ch, integrations.get(ch), u, title, body, link)})
    return created


def _dispatch_external(channel: str, integ: Integration | None, user: User, title: str, body: str, link: str | None) -> str:
    if integ is None or not integ.enabled:
        return "canal não configurado"
    cfg = dict(integ.config or {})
    secrets = decrypt_json(integ.secrets_enc)
    text = f"{title}\n{body}" + (f"\n{get_settings().public_url}{link}" if link else "")
    target = (cfg.get("recipients") or {}).get(user.id) or cfg.get("default_recipient")
    if channel in ("telegram", "whatsapp") and not target:
        return "destinatário não configurado"
    threading.Thread(target=_send, args=(channel, cfg, secrets, user.email, target, title, text), daemon=True).start()
    return "enviando"


def _send(channel, cfg, secrets, email, target, title, text):  # pragma: no cover - rede externa
    try:
        if channel == "telegram":
            token = secrets.get("bot_token") or get_settings().telegram_bot_token
            httpx.post(f"https://api.telegram.org/bot{token}/sendMessage", json={"chat_id": target, "text": text}, timeout=10).raise_for_status()
        elif channel == "whatsapp":
            token = secrets.get("access_token") or get_settings().whatsapp_token
            phone_id = cfg.get("phone_number_id") or get_settings().whatsapp_phone_number_id
            httpx.post(f"https://graph.facebook.com/v21.0/{phone_id}/messages",
                       headers={"Authorization": f"Bearer {token}"},
                       json={"messaging_product": "whatsapp", "to": target, "type": "text", "text": {"body": text}},
                       timeout=10).raise_for_status()
        elif channel == "email":
            s = get_settings()
            msg = EmailMessage()
            msg["Subject"] = f"[M2M] {title}"
            msg["From"] = cfg.get("from") or s.smtp_from
            msg["To"] = email
            msg.set_content(text)
            with smtplib.SMTP(cfg.get("host") or s.smtp_host, int(cfg.get("port") or s.smtp_port), timeout=15) as smtp:
                smtp.starttls()
                user = cfg.get("user") or s.smtp_user
                if user:
                    smtp.login(user, secrets.get("password") or s.smtp_password)
                smtp.send_message(msg)
        elif channel == "webhook":
            httpx.post(cfg["url"], json={"title": title, "text": text}, timeout=10).raise_for_status()
    except Exception as exc:
        log.warning("falha ao enviar notificação via %s: %s", channel, exc)
