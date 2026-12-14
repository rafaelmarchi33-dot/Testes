"""Execução de comandos em impressoras via gateway, com verificação de capacidade,
idempotência, confirmação de ações destrutivas e auditoria."""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..broker import broker
from ..config import get_settings
from ..db import utcnow
from ..deps import audit
from ..models import PrintFile, Printer, PrinterCapability, PrinterCommand, PrintJob, PrintQueue
from ..security import sign_payload
from .gateway_hub import GatewayUnavailable, hub
from .scheduler import check_compat, validate_job
from .telemetry import event

log = logging.getLogger("m2m.commands")

ACTION_CAPABILITY = {
    "pause_print": "pause_print",
    "resume_print": "resume_print",
    "cancel_print": "cancel_print",
    "start_print": "start_print",
    "refresh_status": "status",
    "light_on": "light",
    "light_off": "light",
}
DESTRUCTIVE = {"cancel_print", "start_print"}
CONTROL = {"pause_print", "resume_print", "cancel_print", "start_print", "light_on", "light_off"}


class CommandError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def capability(printer: Printer, name: str) -> PrinterCapability | None:
    for c in printer.capabilities:
        if c.capability == name:
            return c
    return None


def ensure_allowed(printer: Printer, action: str, confirm: bool):
    cap_name = ACTION_CAPABILITY.get(action)
    if cap_name is None:
        raise CommandError(f"Ação desconhecida: {action}")
    cap = capability(printer, cap_name)
    if cap is None or not cap.supported:
        note = f" ({cap.note})" if cap and cap.note else ""
        raise CommandError(f"A impressora {printer.name} não suporta '{action}' com o adaptador {printer.adapter}{note}.")
    if action in CONTROL and not printer.commands_validated:
        raise CommandError("Comandos ainda não liberados para esta impressora: execute a validação de compatibilidade "
                           "e confirme os pré-requisitos (ex.: Bambu LAN Only + Developer Mode).", 409)
    if action in DESTRUCTIVE and not confirm:
        raise CommandError("Ação destrutiva: confirmação explícita necessária (confirm=true).", 428)
    if not printer.gateway_id or not hub.is_connected(printer.gateway_id):
        raise CommandError("Gateway responsável está desconectado — comando não enviado.", 503)


async def execute(db: Session, printer: Printer, action: str, params: dict | None, *, user_id: str | None,
                  idempotency_key: str, confirm: bool = False, source: str = "user", timeout: float = 45.0) -> PrinterCommand:
    existing = db.scalar(select(PrinterCommand).where(PrinterCommand.idempotency_key == idempotency_key))
    if existing is not None:
        if existing.printer_id != printer.id or existing.action != action:
            raise CommandError("Chave de idempotência já usada para outro comando.", 409)
        return existing  # comando duplicado: devolve o resultado original, não reenvia
    ensure_allowed(printer, action, confirm)
    cmd = PrinterCommand(organization_id=printer.organization_id, printer_id=printer.id, user_id=user_id,
                         action=action, params=params or {}, idempotency_key=idempotency_key, status="sent",
                         source=source)
    db.add(cmd)
    audit(db, printer.organization_id, f"printer.command.{action}", user_id=user_id, actor=source,
          entity="printer", entity_id=printer.id, details={"params": _safe(params or {}), "key": idempotency_key})
    db.commit()
    try:
        res = await hub.request(printer.gateway_id, {
            "type": "command", "command_id": cmd.id, "printer_id": printer.id, "action": action,
            "params": params or {}}, timeout=timeout)
        cmd.status = "ok" if res.get("ok") else "failed"
        cmd.result = {k: v for k, v in res.items() if k not in ("type",)}
    except asyncio.TimeoutError:
        cmd.status = "timeout"
        cmd.result = {"error": "Gateway não respondeu no tempo limite"}
    except GatewayUnavailable as exc:
        cmd.status = "failed"
        cmd.result = {"error": str(exc)}
    cmd.completed_at = utcnow()
    if cmd.status == "ok":
        cap = capability(printer, ACTION_CAPABILITY[action])
        if cap is not None and not cap.verified and cmd.result.get("verified"):
            cap.verified = True
    event(db, printer, "command", f"Comando {action}: {cmd.status}", {"command_id": cmd.id, "source": source,
                                                                        "error": cmd.result.get("error")})
    db.commit()
    broker.publish(printer.organization_id, "command", {"id": cmd.id, "printer_id": printer.id, "action": action,
                                                        "status": cmd.status, "error": cmd.result.get("error")})
    return cmd


def _safe(params: dict) -> dict:
    return {k: ("***" if "token" in k or "url" in k else v) for k, v in params.items()}


async def dispatch_job(db: Session, job: PrintJob, printer: Printer, *, user_id: str | None, confirm: bool,
                       source: str = "user") -> PrinterCommand:
    """Envia um trabalho validado para a impressora (upload pelo gateway + início)."""
    job.validation = validate_job(db, job)
    if not job.validation["ok"]:
        raise CommandError("Trabalho não validado: " + " ".join(job.validation["errors"]))
    ok, reasons, info = check_compat(db, job, printer)
    if not ok:
        raise CommandError("Impressora incompatível ou indisponível: " + "; ".join(reasons), 409)
    for cap_name in ("upload_file", "start_print"):
        cap = capability(printer, cap_name)
        if cap is None or not cap.supported:
            raise CommandError(f"O adaptador {printer.adapter} não suporta '{cap_name}' nesta impressora.")
    f = db.get(PrintFile, job.file_id)
    token = sign_payload({"file_id": f.id, "gw": printer.gateway_id}, ttl_seconds=1800)
    api = get_settings().api_public_url.rstrip("/")
    ams_slots = [m.get("slot") for m in info.get("materials", []) if m.get("source") == "ams"]
    params = {
        "file_url": f"{api}/api/gateway-files/{f.id}?token={token}",
        "filename": f.filename, "sha256": f.sha256, "kind": f.kind, "plate": job.plate or 1,
        "job_id": job.id, "job_name": job.name, "use_ams": bool(ams_slots), "ams_slot": ams_slots[0] if ams_slots else None,
    }
    previous = job.status
    job.status = "sending"
    job.printer_id = printer.id
    printer.current_job_id = job.id
    q = db.scalar(select(PrintQueue).where(PrintQueue.job_id == job.id))
    if q is not None:
        q.assigned_printer_id = printer.id
        q.assignment_mode = q.assignment_mode or "manual"
    db.commit()
    cmd = await execute(db, printer, "start_print", params, user_id=user_id, confirm=confirm, source=source,
                        idempotency_key=f"dispatch:{job.id}:{printer.id}:{int(utcnow().timestamp() // 60)}",
                        timeout=600.0)
    if cmd.status != "ok":
        job.status = "queued" if previous in ("queued", "assigned") else previous
        printer.current_job_id = None
        if q is not None:
            q.assigned_printer_id = None
        job.validation = dict(job.validation, last_dispatch_error=cmd.result.get("error"))
        db.commit()
    return cmd
