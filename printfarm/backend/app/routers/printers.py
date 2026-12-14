"""FLEET MANAGER — cadastro, estado, comandos, validação e histórico das impressoras."""
from __future__ import annotations

import asyncio
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, utcnow
from ..deps import audit, get_owned, org_select, require
from ..models import (
    AIAlert, Camera, Gateway, Printer, PrinterCapability, PrinterCommand, PrinterEvent, PrinterTelemetry,
    PrintHistory, User,
)
from ..security import decrypt_json, encrypt_json, has_permission, mask_secret
from ..services import commands as cmdsvc
from ..services import telemetry
from ..services.catalog import ADAPTERS, ALL_CAPABILITIES, CAPABILITY_PT, MODELS
from ..services.gateway_hub import hub
from .gateways import push_config

router = APIRouter(prefix="/api/printers", tags=["printers"])


class PrinterIn(BaseModel):
    name: str
    brand: str
    model: str
    adapter: str
    gateway_id: str | None = None
    serial: str | None = None
    host: str | None = None
    port: int | None = None
    credentials: dict[str, str] | None = None  # ex.: {"access_code": "..."} / {"api_key": "..."}
    options: dict | None = None
    build_volume: dict | None = None
    features: list[str] | None = None
    power_watts: float | None = None
    purchase_price: float | None = None
    lifetime_hours: float | None = None
    maintenance_cost_per_hour: float | None = None
    loaded_material: str | None = None
    loaded_color: str | None = None


class PrinterPatch(BaseModel):
    name: str | None = None
    gateway_id: str | None = None
    serial: str | None = None
    host: str | None = None
    port: int | None = None
    credentials: dict[str, str] | None = None
    options: dict | None = None
    build_volume: dict | None = None
    features: list[str] | None = None
    power_watts: float | None = None
    purchase_price: float | None = None
    lifetime_hours: float | None = None
    maintenance_cost_per_hour: float | None = None
    loaded_material: str | None = None
    loaded_color: str | None = None


class CommandIn(BaseModel):
    action: str
    params: dict = Field(default_factory=dict)
    confirm: bool = False
    idempotency_key: str | None = None


class EnableCommandsIn(BaseModel):
    confirm_prerequisites: bool


def printer_out(p: Printer, user: User | None = None, detail: bool = False) -> dict:
    out = {
        "id": p.id, "name": p.name, "brand": p.brand, "model": p.model, "adapter": p.adapter,
        "serial": p.serial, "host": p.host, "port": p.port, "gateway_id": p.gateway_id,
        "gateway_connected": hub.is_connected(p.gateway_id), "connection": p.connection, "status": p.status,
        "maintenance_mode": p.maintenance_mode, "commands_validated": p.commands_validated,
        "loaded_material": p.loaded_material, "loaded_color": p.loaded_color, "current_job_id": p.current_job_id,
        "state": p.state or {}, "last_seen_at": p.last_seen_at.isoformat() if p.last_seen_at else None,
        "features": p.features or [], "build_volume": p.build_volume or {},
        "capabilities": {c.capability: {"supported": c.supported, "verified": c.verified, "note": c.note}
                         for c in p.capabilities},
        "total_hours": round((p.total_print_seconds or 0) / 3600, 1), "total_cycles": p.total_cycles,
    }
    if detail:
        creds = decrypt_json(p.credentials_enc)
        out.update({
            "options": p.options or {}, "validation_report": p.validation_report or {},
            "power_watts": p.power_watts, "purchase_price": p.purchase_price, "lifetime_hours": p.lifetime_hours,
            "maintenance_cost_per_hour": p.maintenance_cost_per_hour,
            "credentials_masked": {k: mask_secret(v) for k, v in creds.items()},
            "adapter_info": ADAPTERS.get(p.adapter, {}),
        })
    return out


@router.get("/catalog")
def catalog(user: User = Depends(require("printers.view"))):
    return {"models": MODELS, "adapters": ADAPTERS, "capabilities": ALL_CAPABILITIES, "capability_labels": CAPABILITY_PT}


@router.get("")
def list_printers(status: str | None = None, q: str | None = None, user: User = Depends(require("printers.view")),
                  db: Session = Depends(get_db)):
    query = org_select(Printer, user).order_by(Printer.name)
    if status:
        query = query.where(Printer.status == status)
    if q:
        query = query.where(Printer.name.ilike(f"%{q}%"))
    return [printer_out(p, user) for p in db.scalars(query)]


def _validate_gateway(db: Session, user: User, gateway_id: str | None):
    if gateway_id:
        g = db.get(Gateway, gateway_id)
        if g is None or g.organization_id != user.organization_id or g.status == "revoked":
            raise HTTPException(422, "Gateway inválido.")


@router.post("")
async def create_printer(body: PrinterIn, request: Request, user: User = Depends(require("printers.manage")),
                         db: Session = Depends(get_db)):
    if body.adapter not in ADAPTERS:
        raise HTTPException(422, "Adaptador desconhecido.")
    if ADAPTERS[body.adapter]["requires_serial"] and not body.serial:
        raise HTTPException(422, "Número de série obrigatório para este adaptador.")
    _validate_gateway(db, user, body.gateway_id)
    if body.serial and db.scalar(org_select(Printer, user).where(Printer.serial == body.serial)):
        raise HTTPException(409, "Já existe uma impressora com este número de série.")
    model = MODELS.get(body.model, {})
    p = Printer(
        organization_id=user.organization_id, name=body.name, brand=body.brand, model=body.model, adapter=body.adapter,
        gateway_id=body.gateway_id, serial=body.serial, host=body.host, port=body.port,
        credentials_enc=encrypt_json(body.credentials) if body.credentials else None,
        options=body.options or {}, build_volume=body.build_volume or model.get("build_volume", {}),
        features=body.features if body.features is not None else model.get("features", []),
        power_watts=body.power_watts or model.get("power_watts", 150), purchase_price=body.purchase_price or 0,
        lifetime_hours=body.lifetime_hours or 5000, maintenance_cost_per_hour=body.maintenance_cost_per_hour or 0,
        loaded_material=body.loaded_material, loaded_color=body.loaded_color, connection="unknown", status="offline",
    )
    # capacidades começam como NÃO suportadas/não verificadas até o gateway confirmar
    for cap in ALL_CAPABILITIES:
        p.capabilities.append(PrinterCapability(capability=cap, supported=False, verified=False,
                                                note="aguardando confirmação do gateway"))
    db.add(p)
    db.flush()
    audit(db, user.organization_id, "printer.created", user_id=user.id, entity="printer", entity_id=p.id,
          details={"name": p.name, "adapter": p.adapter}, request=request)
    db.commit()
    await push_config(p.gateway_id)
    return printer_out(p, user, detail=True)


@router.get("/{printer_id}")
def get_printer(printer_id: str, user: User = Depends(require("printers.view")), db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    out = printer_out(p, user, detail=has_permission(user, "printers.manage"))
    out["cameras"] = [{"id": c.id, "name": c.name, "kind": c.kind, "enabled": c.enabled,
                       "last_snapshot_at": c.last_snapshot_at.isoformat() if c.last_snapshot_at else None}
                      for c in db.scalars(select(Camera).where(Camera.printer_id == p.id))]
    out["open_alerts"] = [{"id": a.id, "title": a.title, "level": a.level, "kind": a.kind, "confidence": a.confidence,
                           "created_at": a.created_at.isoformat()}
                          for a in db.scalars(select(AIAlert).where(AIAlert.printer_id == p.id, AIAlert.status == "open"))]
    return out


@router.patch("/{printer_id}")
async def update_printer(printer_id: str, body: PrinterPatch, request: Request,
                         user: User = Depends(require("printers.manage")), db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    data = body.model_dump(exclude_unset=True)
    old_gw = p.gateway_id
    if "gateway_id" in data:
        _validate_gateway(db, user, data["gateway_id"])
    connection_changed = any(k in data for k in ("host", "port", "serial", "credentials", "gateway_id", "options"))
    if "credentials" in data:
        creds = data.pop("credentials")
        if creds:
            merged = decrypt_json(p.credentials_enc)
            merged.update({k: v for k, v in creds.items() if v})
            p.credentials_enc = encrypt_json(merged)
    for k, v in data.items():
        setattr(p, k, v)
    if connection_changed:
        p.commands_validated = False  # mudança de conexão exige nova validação
    audit(db, user.organization_id, "printer.updated", user_id=user.id, entity="printer", entity_id=p.id,
          details={"fields": sorted(body.model_dump(exclude_unset=True).keys())}, request=request)
    db.commit()
    await push_config(p.gateway_id)
    if old_gw != p.gateway_id:
        await push_config(old_gw)
    return printer_out(p, user, detail=True)


@router.delete("/{printer_id}")
async def delete_printer(printer_id: str, request: Request, confirm: bool = False,
                         user: User = Depends(require("printers.manage")), db: Session = Depends(get_db)):
    if not confirm:
        raise HTTPException(428, "Confirme a remoção (confirm=true). O histórico da máquina será apagado.")
    p = get_owned(db, Printer, printer_id, user)
    gw = p.gateway_id
    audit(db, user.organization_id, "printer.deleted", user_id=user.id, entity="printer", entity_id=p.id,
          details={"name": p.name}, request=request)
    db.delete(p)
    db.commit()
    await push_config(gw)
    return {"ok": True}


@router.post("/{printer_id}/maintenance")
def toggle_maintenance(printer_id: str, enabled: bool, request: Request,
                       user: User = Depends(require("maintenance.manage")), db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    if enabled and p.status in ("printing", "paused"):
        raise HTTPException(409, "Não é possível entrar em manutenção durante uma impressão.")
    p.maintenance_mode = enabled
    p.status = "maintenance" if enabled else telemetry.derive_status(p, p.state or {"connection": "offline"})
    telemetry.event(db, p, "maintenance", "Entrou em manutenção" if enabled else "Saiu da manutenção")
    audit(db, user.organization_id, "printer.maintenance", user_id=user.id, entity="printer", entity_id=p.id,
          details={"enabled": enabled}, request=request)
    db.commit()
    return printer_out(p, user)


@router.post("/{printer_id}/commands")
async def send_command(printer_id: str, body: CommandIn, user: User = Depends(require("printers.control")),
                       db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    key = body.idempotency_key or f"{user.id}:{secrets.token_hex(8)}"
    try:
        cmd = await cmdsvc.execute(db, p, body.action, body.params, user_id=user.id, idempotency_key=key,
                                   confirm=body.confirm)
    except cmdsvc.CommandError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    return {"id": cmd.id, "status": cmd.status, "result": cmd.result, "action": cmd.action}


@router.post("/{printer_id}/validate")
async def validate_printer(printer_id: str, request: Request, user: User = Depends(require("printers.manage")),
                           db: Session = Depends(get_db)):
    """Pede ao gateway que teste a conexão real e informe as capacidades efetivas."""
    p = get_owned(db, Printer, printer_id, user)
    if not p.gateway_id or not hub.is_connected(p.gateway_id):
        raise HTTPException(503, "O gateway responsável não está conectado.")
    try:
        res = await hub.request(p.gateway_id, {"type": "validate", "printer_id": p.id}, timeout=60)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Gateway não respondeu à validação.") from None
    from .gateways import _set_capabilities

    report = {k: v for k, v in res.items() if k not in ("type", "request_id", "capabilities")}
    report["validated_at"] = utcnow().isoformat()
    p.validation_report = report
    if res.get("capabilities"):
        _set_capabilities(db, p, res["capabilities"])
    if not res.get("ok"):
        p.commands_validated = False
    telemetry.event(db, p, "validation", "Validação " + ("aprovada" if res.get("ok") else "reprovada"),
                    {"checks": res.get("checks")})
    audit(db, user.organization_id, "printer.validated", user_id=user.id, entity="printer", entity_id=p.id,
          details={"ok": res.get("ok")}, request=request)
    db.commit()
    db.refresh(p)
    return printer_out(p, user, detail=True)


@router.post("/{printer_id}/enable-commands")
def enable_commands(printer_id: str, body: EnableCommandsIn, request: Request,
                    user: User = Depends(require("printers.manage")), db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    rep = p.validation_report or {}
    if not rep.get("ok"):
        raise HTTPException(409, "Execute a validação com sucesso antes de liberar comandos.")
    if not body.confirm_prerequisites:
        raise HTTPException(428, "Confirme os pré-requisitos do fabricante (ex.: LAN Only + Developer Mode).")
    control = [c for c in p.capabilities if c.capability in ("pause_print", "resume_print", "cancel_print", "start_print")]
    if not any(c.supported for c in control):
        raise HTTPException(409, "O gateway não confirmou nenhum comando de controle para esta impressora.")
    p.commands_validated = True
    telemetry.event(db, p, "commands_enabled", "Comandos liberados pelo administrador")
    audit(db, user.organization_id, "printer.commands_enabled", user_id=user.id, entity="printer", entity_id=p.id,
          request=request)
    db.commit()
    return printer_out(p, user, detail=True)


@router.post("/{printer_id}/disable-commands")
def disable_commands(printer_id: str, request: Request, user: User = Depends(require("printers.manage")),
                     db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    p.commands_validated = False
    audit(db, user.organization_id, "printer.commands_disabled", user_id=user.id, entity="printer", entity_id=p.id,
          request=request)
    db.commit()
    return printer_out(p, user, detail=True)


@router.get("/{printer_id}/telemetry")
def telemetry_history(printer_id: str, hours: int = Query(6, le=24 * 30), user: User = Depends(require("printers.view")),
                      db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    since = utcnow() - timedelta(hours=hours)
    rows = db.scalars(select(PrinterTelemetry).where(PrinterTelemetry.printer_id == p.id, PrinterTelemetry.ts >= since)
                      .order_by(PrinterTelemetry.ts)).all()
    return [{"ts": r.ts.isoformat(), "status": r.status, "nozzle_temp": r.nozzle_temp, "nozzle_target": r.nozzle_target,
             "bed_temp": r.bed_temp, "bed_target": r.bed_target, "progress": r.progress} for r in rows]


@router.get("/{printer_id}/history")
def print_history(printer_id: str, limit: int = Query(50, le=500), user: User = Depends(require("printers.view")),
                  db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    rows = db.scalars(select(PrintHistory).where(PrintHistory.printer_id == p.id)
                      .order_by(PrintHistory.started_at.desc()).limit(limit)).all()
    return [{"id": h.id, "file_name": h.file_name, "started_at": h.started_at.isoformat(),
             "ended_at": h.ended_at.isoformat() if h.ended_at else None, "outcome": h.outcome,
             "hours": round((h.print_seconds or 0) / 3600, 2), "progress": h.progress, "grams_estimated": h.grams_estimated,
             "material": h.material, "color": h.color, "job_id": h.job_id, "source": h.source, "units": h.units}
            for h in rows]


@router.get("/{printer_id}/events")
def printer_events(printer_id: str, limit: int = Query(100, le=500), user: User = Depends(require("printers.view")),
                   db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    rows = db.scalars(select(PrinterEvent).where(PrinterEvent.printer_id == p.id)
                      .order_by(PrinterEvent.ts.desc()).limit(limit)).all()
    return [{"ts": e.ts.isoformat(), "kind": e.kind, "message": e.message, "data": e.data} for e in rows]


@router.get("/{printer_id}/commands")
def command_log(printer_id: str, user: User = Depends(require("printers.view")), db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    rows = db.scalars(select(PrinterCommand).where(PrinterCommand.printer_id == p.id)
                      .order_by(PrinterCommand.created_at.desc()).limit(100)).all()
    return [{"id": c.id, "action": c.action, "status": c.status, "source": c.source, "user_id": c.user_id,
             "created_at": c.created_at.isoformat(), "error": (c.result or {}).get("error")} for c in rows]
