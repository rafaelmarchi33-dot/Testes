"""Tarefas periódicas: gateways sem comunicação, fila automática, estoque, prazos, manutenção e retenção."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal, as_utc, utcnow
from ..models import AuditLog, Order, Organization, Printer, PrinterTelemetry, PrintJob, PrintQueue
from . import analytics, automation
from .maintenance import due_items
from .scheduler import assign_queue

log = logging.getLogger("m2m.background")


def _once_per(db: Session, org_id: str, key: str, entity_id: str, hours: float) -> bool:
    """True se o gatilho ainda não foi disparado para a entidade na janela (registra o disparo)."""
    since = utcnow() - timedelta(hours=hours)
    exists = db.scalar(select(AuditLog.id).where(AuditLog.organization_id == org_id, AuditLog.action == key,
                                                 AuditLog.entity_id == entity_id, AuditLog.ts >= since).limit(1))
    if exists:
        return False
    db.add(AuditLog(organization_id=org_id, actor="automation", action=key, entity_id=entity_id))
    return True


def periodic_checks(db: Session) -> dict:
    """Estoque baixo, pedidos atrasados e manutenção vencida → gatilhos de automação."""
    fired = {"low_stock": 0, "order_overdue": 0, "maintenance_due": 0}
    now = utcnow()
    for org in db.scalars(select(Organization)):
        for item in analytics.stock_summary(db, org.id):
            if item["low"] and _once_per(db, org.id, "trigger.low_stock", item["material_id"], 24):
                automation.fire(db, org.id, "low_stock", {
                    "material_id": item["material_id"], "link": "/filamentos",
                    "message": f"{item['type']} {item['color']}: {item['available_grams']:.0f} g disponíveis (limite {item['low_stock_grams']:.0f} g)."})
                fired["low_stock"] += 1
        for o in db.scalars(select(Order).where(Order.organization_id == org.id, Order.status.in_(analytics.OPEN_ORDER),
                                                Order.due_at.is_not(None))):
            if as_utc(o.due_at) < now and _once_per(db, org.id, "trigger.order_overdue", o.id, 24):
                automation.fire(db, org.id, "order_overdue", {"order_id": o.id, "link": f"/pedidos?id={o.id}",
                                                              "message": f"Pedido {o.code} ({o.customer}) passou do prazo."})
                fired["order_overdue"] += 1
        for d in due_items(db, org.id):
            if d["due"] and _once_per(db, org.id, "trigger.maintenance_due", f"{d['printer_id'][:16]}{d['plan_id'][:16]}", 24):
                automation.fire(db, org.id, "maintenance_due", {
                    "printer_id": d["printer_id"], "plan_id": d["plan_id"], "task_type": d["task_type"], "link": "/manutencao",
                    "message": f"{d['printer']}: {d['plan']} — " + "; ".join(d["reasons"])})
                fired["maintenance_due"] += 1
    return fired


async def queue_automation():
    """Atribuição/envio automático apenas para organizações que habilitaram essas opções."""
    from . import commands

    db = SessionLocal()
    try:
        for org in db.scalars(select(Organization)):
            s = org.settings or {}
            if s.get("auto_assign"):
                assign_queue(db, org.id)
                db.commit()
            if not s.get("auto_dispatch"):
                continue
            rows = db.execute(select(PrintQueue, PrintJob).join(PrintJob, PrintJob.id == PrintQueue.job_id).where(
                PrintQueue.organization_id == org.id, PrintJob.status == "assigned",
                PrintQueue.assignment_mode == "auto")).all()
            for q, job in rows:
                printer = db.get(Printer, q.assigned_printer_id)
                if printer is None or not printer.commands_validated or printer.status not in ("idle", "finished"):
                    continue
                try:
                    await commands.dispatch_job(db, job, printer, user_id=None, confirm=True, source="queue")
                except commands.CommandError as exc:
                    log.info("despacho automático não realizado (%s): %s", job.id, exc)
                    db.rollback()
    finally:
        db.close()


def retention(db: Session):
    for org in db.scalars(select(Organization)):
        days = int((org.settings or {}).get("telemetry_retention_days", 90))
        db.execute(delete(PrinterTelemetry).where(PrinterTelemetry.organization_id == org.id,
                                                  PrinterTelemetry.ts < utcnow() - timedelta(days=days)))


async def run_forever():
    from ..routers.gateways import mark_stale_gateways

    interval = get_settings().background_interval_seconds
    tick = 0
    while True:
        try:
            db = SessionLocal()
            try:
                mark_stale_gateways(db)
                if tick % 10 == 0:
                    periodic_checks(db)
                if tick % 2880 == 0:
                    retention(db)
                db.commit()
            finally:
                db.close()
            await queue_automation()
        except Exception:
            log.exception("falha na rotina periódica")
        tick += 1
        await asyncio.sleep(interval)
