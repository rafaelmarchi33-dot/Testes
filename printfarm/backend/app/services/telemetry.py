"""Ingestão de telemetria vinda do gateway e máquina de estados das impressões.

A telemetria chega normalizada pelo adaptador do gateway (ver gateway/m2m_gateway/adapters/base.py).
Aqui ela é transformada em status operacional, histórico de execuções, consumo de material,
custos, eventos, alertas e gatilhos de automação.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..broker import broker
from ..db import as_utc, utcnow
from ..models import (
    Cost, FilamentSpool, Order, Organization, PrintFile, Printer, PrinterCommand, PrinterEvent,
    PrinterTelemetry, PrintHistory, PrintJob, PrintQueue, ProductionUnit, SpoolConsumption,
)
from . import anomaly, automation
from .alerts import create_alert
from .costing import cost_per_gram, org_params, run_costs
from .notify import notify

STATE_TO_STATUS = {
    "printing": "printing",
    "preparing": "printing",
    "paused": "paused",
    "finished": "finished",
    "failed": "error",
    "error": "error",
    "idle": "idle",
}
ACTIVE = {"printing", "paused"}
STATUS_PT = {
    "online": "Online", "offline": "Offline", "printing": "Imprimindo", "idle": "Ociosa", "paused": "Pausada",
    "finished": "Concluída", "error": "Erro", "maintenance": "Manutenção",
}

_last_stored: dict[str, datetime] = {}


def derive_status(printer: Printer, data: dict) -> str:
    if printer.maintenance_mode:
        return "maintenance"
    if data.get("connection") == "offline":
        return "offline"
    return STATE_TO_STATUS.get(data.get("state") or "", "online")


def event(db: Session, printer: Printer, kind: str, message: str, data: dict | None = None):
    db.add(PrinterEvent(organization_id=printer.organization_id, printer_id=printer.id, gateway_id=printer.gateway_id,
                        kind=kind, message=message, data=data or {}))


def process(db: Session, printer: Printer, data: dict, ts: datetime | None = None,
            store_interval_s: int = 30) -> dict:
    """Aplica uma amostra de telemetria. Retorna resumo das transições (útil para testes)."""
    ts = as_utc(ts) or utcnow()
    prev = printer.status
    status = derive_status(printer, data)
    raw_prev_state = (printer.state or {}).get("state")
    printer.state = {k: v for k, v in data.items()}
    printer.connection = "offline" if data.get("connection") == "offline" else "online"
    if printer.connection == "online":
        printer.last_seen_at = ts
    if data.get("filament_type"):
        printer.loaded_material = data["filament_type"]
    if data.get("filament_color"):
        printer.loaded_color = data["filament_color"]
    printer.status = status
    summary: dict = {"from": prev, "to": status, "transitions": []}

    history = _open_history(db, printer)
    # Uma impressão pode continuar enquanto a conexão está fora; só concluímos com evidência.
    effective_prev = prev
    if prev == "offline" and history is not None:
        effective_prev = "printing"

    if status in ACTIVE and history is None:
        history = _start_history(db, printer, data, ts)
        summary["transitions"].append("started")
    elif status in ACTIVE and history is not None:
        history.progress = float(data.get("progress") or history.progress or 0)
        if data.get("elapsed_s") is not None:
            history.print_seconds = float(data["elapsed_s"])
        if prev == "offline":
            event(db, printer, "reconnected", "Comunicação restabelecida; impressão em andamento.")
            summary["transitions"].append("resumed_after_disconnect")
    if status == "paused" and effective_prev == "printing":
        event(db, printer, "paused", "Impressão pausada", {"error_code": data.get("error_code")})
        summary["transitions"].append("paused")
    if status == "printing" and prev == "paused":
        event(db, printer, "resumed", "Impressão retomada")
        summary["transitions"].append("resumed")

    if history is not None and status not in ACTIVE and status != "offline":
        outcome = _outcome_for(db, printer, status, raw_prev_state, data, ts)
        _finish_history(db, printer, history, outcome, data, ts)
        summary["transitions"].append(outcome)
    elif history is not None and status == "offline" and prev != "offline":
        event(db, printer, "connection_lost", "Comunicação perdida durante a impressão")
        create_alert(db, printer, org_id=printer.organization_id, kind="connection_lost", level="alert",
                     source="gateway", title="Comunicação perdida durante a impressão",
                     evidence={"last_progress": history.progress, "file": history.file_name},
                     probable_cause="Wi-Fi da impressora, energia ou gateway sem internet.",
                     recommendation="A impressão pode continuar localmente. Verifique a máquina e a rede.",
                     confidence=1.0, job_id=history.job_id, history_id=history.id, event_type="printer_offline")
        summary["transitions"].append("connection_lost")
    elif status == "offline" and prev not in ("offline",):
        event(db, printer, "offline", "Impressora sem comunicação")
        notify(db, printer.organization_id, "printer_offline", f"{printer.name} está offline",
               "O gateway não recebe dados da impressora.", severity="attention",
               link=f"/impressoras/{printer.id}", dedupe_key=f"offline:{printer.id}", dedupe_minutes=60)
        summary["transitions"].append("offline")
    elif prev == "offline" and status != "offline" and history is None:
        event(db, printer, "online", f"Impressora online ({STATUS_PT.get(status, status)})")
        summary["transitions"].append("online")

    if status in ("idle", "finished") and prev not in ("idle", "finished", "online"):
        automation.fire(db, printer.organization_id, "printer_idle", {"printer_id": printer.id})

    job_id = history.job_id if history else None
    summary["alerts"] = anomaly.evaluate(db, printer, data, status, job_id=job_id,
                                         history_id=history.id if history else None)

    # amostragem do histórico de telemetria (evita gravar cada mensagem)
    last = _last_stored.get(printer.id)
    if last is None or status != prev or (ts - last).total_seconds() >= store_interval_s:
        _last_stored[printer.id] = ts
        db.add(PrinterTelemetry(
            organization_id=printer.organization_id, printer_id=printer.id, ts=ts, status=status,
            nozzle_temp=data.get("nozzle_temp"), nozzle_target=data.get("nozzle_target"),
            bed_temp=data.get("bed_temp"), bed_target=data.get("bed_target"), progress=data.get("progress"),
            data={k: data.get(k) for k in ("layer", "total_layers", "remaining_s", "elapsed_s", "file",
                                           "chamber_temp", "fan", "speed", "error_code", "wifi_signal")},
        ))

    broker.publish(printer.organization_id, "printer", {
        "id": printer.id, "status": status, "connection": printer.connection, "state": printer.state,
        "last_seen_at": printer.last_seen_at.isoformat() if printer.last_seen_at else None,
    })
    return summary


def _open_history(db: Session, printer: Printer) -> PrintHistory | None:
    return db.scalar(select(PrintHistory).where(PrintHistory.printer_id == printer.id,
                                                PrintHistory.outcome == "running").limit(1))


def _match_job(db: Session, printer: Printer, data: dict) -> PrintJob | None:
    """Associa a execução observada ao trabalho despachado pelo sistema, se houver."""
    if not printer.current_job_id:
        return None
    job = db.get(PrintJob, printer.current_job_id)
    if job is None or job.status not in ("sending", "assigned", "printing", "paused"):
        return None
    observed = (data.get("file") or data.get("job_name") or "").lower()
    if job.file_id and observed:
        f = db.get(PrintFile, job.file_id)
        stem = f.filename.rsplit(".", 2)[0].lower() if f else ""
        if stem and stem not in observed and observed not in stem:
            return None
    return job


def _start_history(db: Session, printer: Printer, data: dict, ts: datetime) -> PrintHistory:
    job = _match_job(db, printer, data)
    h = PrintHistory(
        organization_id=printer.organization_id, printer_id=printer.id, job_id=job.id if job else None,
        file_name=data.get("file") or data.get("job_name"), started_at=ts, outcome="running",
        progress=float(data.get("progress") or 0), material=(job.material if job else None) or printer.loaded_material,
        color=(job.color if job else None) or printer.loaded_color,
        grams_estimated=job.estimated_grams if job else data.get("estimated_grams"),
        units=job.units_per_plate if job else 0, source="dispatched" if job else "observed",
    )
    db.add(h)
    db.flush()
    if job:
        job.status = "printing"
        job.started_at = job.started_at or ts
    event(db, printer, "print_started", f"Impressão iniciada: {h.file_name or 'arquivo desconhecido'}",
          {"history_id": h.id, "job_id": h.job_id})
    return h


def _outcome_for(db: Session, printer: Printer, status: str, raw_prev: str | None, data: dict, ts: datetime) -> str:
    if status == "finished":
        return "success"
    if status == "error":
        # Bambu reporta FAILED também quando o trabalho é cancelado: verifica comando recente.
        recent = db.scalar(select(PrinterCommand).where(
            PrinterCommand.printer_id == printer.id, PrinterCommand.action == "cancel_print",
            PrinterCommand.created_at >= ts - timedelta(minutes=5)).limit(1))
        return "cancelled" if recent else "failed"
    if status == "idle":
        return "cancelled" if (data.get("progress") or 0) < 100 else "success"
    return "interrupted"


def _finish_history(db: Session, printer: Printer, h: PrintHistory, outcome: str, data: dict, ts: datetime):
    h.outcome = outcome
    h.ended_at = ts
    started = as_utc(h.started_at)
    if data.get("elapsed_s") is not None and outcome == "success":
        h.print_seconds = float(data["elapsed_s"])
    elif not h.print_seconds:
        h.print_seconds = max((ts - started).total_seconds(), 0) if started else 0
    if outcome == "success":
        h.progress = 100.0
    printer.total_print_seconds = (printer.total_print_seconds or 0) + h.print_seconds
    printer.total_cycles = (printer.total_cycles or 0) + 1
    fraction = 1.0 if outcome == "success" else min(max((h.progress or 0) / 100.0, 0), 1)
    grams = (h.grams_estimated or 0) * fraction if h.grams_estimated else None

    org = db.get(Organization, printer.organization_id)
    params = org_params(org)
    spool = _loaded_spool(db, printer, h.material, h.color)
    if spool is not None and grams:
        spool.remaining_grams = max(spool.remaining_grams - grams, 0)
        spool.reserved_grams = max((spool.reserved_grams or 0) - (h.grams_estimated or 0), 0)
        h.spool_id = spool.id
        db.add(SpoolConsumption(organization_id=printer.organization_id, spool_id=spool.id, history_id=h.id,
                                grams=round(grams, 2), kind="estimated",
                                note=f"{outcome} — {h.file_name or ''}"[:200]))
        if spool.remaining_grams <= (spool.material.low_stock_grams if spool.material else 0) * 0.25:
            notify(db, printer.organization_id, "low_filament", f"Bobina {spool.code or spool.id[:6]} quase vazia",
                   f"Restam {spool.remaining_grams:.0f} g de {spool.material.type} {spool.material.color}.",
                   severity="attention", link="/filamentos", dedupe_key=f"spool-low:{spool.id}", dedupe_minutes=720)

    cpg, _ = cost_per_gram(db, printer.organization_id, h.material, h.color)
    if spool is not None and spool.initial_grams:
        cpg = spool.price / spool.initial_grams
    costs = run_costs(printer, h.print_seconds, grams, cpg, params)
    job = db.get(PrintJob, h.job_id) if h.job_id else None
    for cat, amount in costs.items():
        if amount:
            db.add(Cost(organization_id=printer.organization_id, history_id=h.id, printer_id=printer.id,
                        order_id=job.order_id if job else None, product_id=job.product_id if job else None,
                        category=cat, amount=amount, basis="estimated", ts=ts,
                        details={"grams": grams, "seconds": h.print_seconds, "cost_per_gram": cpg}))

    if job is not None:
        job.progress = h.progress
        job.finished_at = ts
        job.status = {"success": "completed", "cancelled": "cancelled"}.get(outcome, "failed")
        q = db.scalar(select(PrintQueue).where(PrintQueue.job_id == job.id))
        if q is not None:
            db.delete(q)
        if outcome == "success" and job.order_id:
            order = db.get(Order, job.order_id)
            if order is not None:
                order.units_done = (order.units_done or 0) + (job.units_per_plate or 1)
                if order.units_done >= order.quantity and order.status in ("received", "waiting", "queued", "printing"):
                    order.status = "printed"
        if job.batch_id and outcome == "success":
            pending = db.scalars(select(ProductionUnit).where(ProductionUnit.batch_id == job.batch_id,
                                                              ProductionUnit.status == "pending")
                                 .limit(job.units_per_plate or 1)).all()
            for u in pending:
                u.status, u.history_id, u.printer_id, u.spool_id = "printed", h.id, printer.id, h.spool_id
        h.units = (job.units_per_plate or 1) if outcome == "success" else 0
    if printer.current_job_id and (job is None or printer.current_job_id == job.id):
        printer.current_job_id = None

    label = {"success": "concluída", "failed": "falhou", "cancelled": "cancelada", "interrupted": "interrompida"}[outcome]
    event(db, printer, f"print_{outcome}", f"Impressão {label}: {h.file_name or ''}", {"history_id": h.id})
    if outcome == "success":
        notify(db, printer.organization_id, "print_finished", f"{printer.name}: impressão concluída",
               h.file_name or "", severity="info", link=f"/impressoras/{printer.id}", dedupe_key=f"done:{h.id}")
        automation.fire(db, printer.organization_id, "print_finished", {"printer_id": printer.id, "history_id": h.id})
    elif outcome in ("failed", "interrupted"):
        create_alert(db, printer, org_id=printer.organization_id, kind="interruption", level="critical",
                     source="telemetry", title=f"Impressão {label}",
                     evidence={"progress": h.progress, "error_code": data.get("error_code"),
                               "error_message": data.get("error_message"), "file": h.file_name},
                     probable_cause=data.get("error_message") or "Estado de falha reportado pela impressora.",
                     recommendation="Inspecione a peça e a mesa antes de reiniciar.", confidence=1.0,
                     job_id=h.job_id, history_id=h.id, event_type="print_failed")
        automation.fire(db, printer.organization_id, "print_failed", {"printer_id": printer.id, "history_id": h.id})


def _loaded_spool(db: Session, printer: Printer, material: str | None, color: str | None) -> FilamentSpool | None:
    spools = db.scalars(select(FilamentSpool).where(FilamentSpool.printer_id == printer.id,
                                                    FilamentSpool.status == "loaded")).all()
    if not spools:
        return None
    if material:
        typed = [s for s in spools if s.material and s.material.type == material]
        if color:
            colored = [s for s in typed if s.material.color.lower() == color.lower()]
            if colored:
                return colored[0]
        if typed:
            return typed[0]
    return spools[0] if len(spools) == 1 else None
