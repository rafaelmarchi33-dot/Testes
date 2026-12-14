"""Motor de automação com regras configuráveis (gatilho → condições → ação).

Ações nunca executam comandos físicos diretamente: despachar trabalhos só ocorre se a
organização habilitou o despacho automático e a impressora tiver comandos validados;
caso contrário a automação cria uma ação pendente de aprovação.
"""
from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import AIAction, AutomationRule, MaintenanceRecord, Order, PrintJob

log = logging.getLogger("m2m.automation")

TRIGGERS = {
    "print_finished": "Impressão concluída",
    "print_failed": "Impressão falhou/interrompida",
    "printer_idle": "Máquina ficou disponível",
    "low_stock": "Filamento abaixo do limite",
    "gateway_offline": "Gateway perdeu conexão",
    "order_overdue": "Pedido atrasado",
    "maintenance_due": "Manutenção atingiu o limite",
}
ACTIONS = {
    "notify": "Notificar usuários",
    "check_queue": "Verificar fila e atribuir próximo trabalho",
    "raise_priority": "Aumentar prioridade do pedido",
    "create_maintenance_task": "Gerar tarefa de manutenção",
    "suggest_dispatch": "Sugerir envio do próximo trabalho (requer aprovação)",
}

DEFAULT_RULES = [
    ("Notificar ao concluir impressão", "print_finished", "notify",
     {"event_type": "print_finished", "title": "Impressão concluída", "severity": "info"}),
    ("Verificar fila quando máquina ficar livre", "printer_idle", "check_queue", {}),
    ("Alertar filamento baixo", "low_stock", "notify",
     {"event_type": "low_filament", "title": "Filamento abaixo do limite", "severity": "attention"}),
    ("Alertar gateway desconectado", "gateway_offline", "notify",
     {"event_type": "gateway_offline", "title": "Gateway desconectado", "severity": "alert"}),
    ("Elevar prioridade de pedidos atrasados", "order_overdue", "raise_priority", {}),
    ("Criar tarefa ao atingir limite de manutenção", "maintenance_due", "create_maintenance_task", {}),
]

_depth = 0


def seed_defaults(db: Session, org_id: str):
    exists = db.scalar(select(AutomationRule.id).where(AutomationRule.organization_id == org_id).limit(1))
    if exists:
        return
    for name, trig, action, params in DEFAULT_RULES:
        db.add(AutomationRule(organization_id=org_id, name=name, trigger=trig, action=action, params=params))


def _matches(conditions: dict, ctx: dict) -> bool:
    for k, v in (conditions or {}).items():
        if k not in ctx:
            return False
        if isinstance(v, list):
            if ctx[k] not in v:
                return False
        elif ctx[k] != v:
            return False
    return True


def fire(db: Session, org_id: str, trigger: str, ctx: dict) -> list[str]:
    """Executa as regras do gatilho. Retorna as ações executadas."""
    global _depth
    if _depth > 2:  # proteção contra laços entre regras
        return []
    _depth += 1
    done: list[str] = []
    try:
        rules = db.scalars(select(AutomationRule).where(
            AutomationRule.organization_id == org_id, AutomationRule.trigger == trigger,
            AutomationRule.enabled.is_(True))).all()
        for rule in rules:
            if not _matches(rule.conditions, ctx):
                continue
            try:
                _run(db, org_id, rule, ctx)
                rule.last_run_at = utcnow()
                rule.run_count = (rule.run_count or 0) + 1
                done.append(rule.action)
            except Exception as exc:  # uma regra com erro não interrompe as demais
                log.exception("regra %s falhou: %s", rule.id, exc)
    finally:
        _depth -= 1
    return done


def _run(db: Session, org_id: str, rule: AutomationRule, ctx: dict):
    from .notify import notify

    p = rule.params or {}
    if rule.action == "notify":
        body = p.get("body") or ctx.get("message") or ""
        key = p.get("dedupe") or f"rule:{rule.id}:{ctx.get('printer_id') or ctx.get('gateway_id') or ctx.get('order_id') or ctx.get('spool_id') or ''}"
        notify(db, org_id, p.get("event_type", "automation"), p.get("title", rule.name), body,
               severity=p.get("severity", "info"), link=ctx.get("link"), dedupe_key=key,
               dedupe_minutes=int(p.get("dedupe_minutes", 30)))
    elif rule.action == "check_queue":
        from .scheduler import assign_queue

        assign_queue(db, org_id, only_printer_id=ctx.get("printer_id"))
    elif rule.action == "raise_priority":
        order = db.get(Order, ctx.get("order_id")) if ctx.get("order_id") else None
        if order and order.priority > 1:
            order.priority -= 1
            for job in db.scalars(select(PrintJob).where(PrintJob.order_id == order.id,
                                                         PrintJob.status.in_(["draft", "queued", "assigned"]))):
                job.priority = min(job.priority, order.priority)
    elif rule.action == "create_maintenance_task":
        if ctx.get("printer_id"):
            exists = db.scalar(select(MaintenanceRecord.id).where(
                MaintenanceRecord.printer_id == ctx["printer_id"], MaintenanceRecord.plan_id == ctx.get("plan_id"),
                MaintenanceRecord.status == "pending").limit(1))
            if not exists:
                db.add(MaintenanceRecord(organization_id=org_id, printer_id=ctx["printer_id"], plan_id=ctx.get("plan_id"),
                                         task_type=ctx.get("task_type", "revisao"), status="pending",
                                         description=ctx.get("message", "Manutenção programada")[:300]))
    elif rule.action == "suggest_dispatch":
        from .scheduler import assign_queue

        for a in assign_queue(db, org_id, only_printer_id=ctx.get("printer_id")):
            db.add(AIAction(organization_id=org_id, action="dispatch_job", requested_by="automation",
                            params={"job_id": a["job_id"], "printer_id": a["printer_id"]},
                            rationale=f"Regra '{rule.name}': {a['reason_text']}"))
