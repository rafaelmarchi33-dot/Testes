"""Criação de alertas de falha (telemetria, visão, gateway) com deduplicação."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..broker import broker
from ..db import utcnow
from ..models import AIAlert, Printer
from .notify import notify

LEVELS = ["info", "attention", "alert", "critical"]
LEVEL_PT = {"info": "Informação", "attention": "Atenção", "alert": "Alerta", "critical": "Crítico"}


def create_alert(
    db: Session,
    printer: Printer | None,
    *,
    org_id: str,
    kind: str,
    level: str,
    source: str,
    title: str,
    evidence: dict | None = None,
    probable_cause: str | None = None,
    recommendation: str | None = None,
    confidence: float | None = None,
    job_id: str | None = None,
    history_id: str | None = None,
    event_type: str = "failure_detected",
    dedupe_minutes: int = 30,
) -> AIAlert:
    since = utcnow() - timedelta(minutes=dedupe_minutes)
    existing = db.scalar(select(AIAlert).where(
        AIAlert.organization_id == org_id,
        AIAlert.printer_id == (printer.id if printer else None),
        AIAlert.kind == kind, AIAlert.status == "open", AIAlert.created_at >= since,
    ).limit(1))
    if existing:
        # mesma ocorrência: atualiza evidência e eleva nível se necessário (sem nova notificação)
        ev = dict(existing.evidence or {})
        ev["occurrences"] = int(ev.get("occurrences", 1)) + 1
        ev["last"] = evidence or {}
        existing.evidence = ev
        if LEVELS.index(level) > LEVELS.index(existing.level):
            existing.level = level
            _notify(db, existing, printer, event_type)
        return existing
    alert = AIAlert(
        organization_id=org_id, printer_id=printer.id if printer else None, job_id=job_id, history_id=history_id,
        kind=kind, level=level, source=source, confidence=confidence, title=title,
        evidence=dict(evidence or {}, occurrences=1), probable_cause=probable_cause, recommendation=recommendation,
    )
    db.add(alert)
    db.flush()
    broker.publish(org_id, "alert", {"id": alert.id, "kind": kind, "level": level, "title": title,
                                     "printer_id": alert.printer_id})
    if level in ("alert", "critical") or event_type in ("thermal_anomaly", "print_failed", "printer_offline"):
        _notify(db, alert, printer, event_type)
    return alert


def _notify(db: Session, alert: AIAlert, printer: Printer | None, event_type: str):
    name = printer.name if printer else "Sistema"
    body = alert.recommendation or ""
    if alert.confidence is not None:
        body = f"Confiança {alert.confidence:.0%}. " + body
    notify(db, alert.organization_id, event_type, f"[{LEVEL_PT[alert.level]}] {name}: {alert.title}", body,
           severity=alert.level, link=f"/ia?tab=alerts&id={alert.id}", dedupe_key=f"alert:{alert.id}:{alert.level}")
