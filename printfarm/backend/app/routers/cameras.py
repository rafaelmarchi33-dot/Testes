"""LIVE MONITOR — câmeras, snapshots e imagens protegidas."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import audit, get_owned, org_select, require
from ..models import AIAlert, Camera, Printer, User
from ..security import sign_payload, verify_signed
from ..services.gateway_hub import hub
from ..storage import storage
from .gateways import push_config

router = APIRouter(prefix="/api/cameras", tags=["cameras"])

KINDS = {
    "bambu_jpeg": "Bambu A1/A1 mini/P1 (JPEG via TLS porta 6000)",
    "bambu_rtsps": "Bambu X1 (RTSPS porta 322 — requer ffmpeg no gateway)",
    "snapshot_url": "URL de snapshot HTTP (Moonraker/OctoPrint/webcam IP)",
}


class CameraIn(BaseModel):
    printer_id: str | None = None
    name: str
    kind: str
    enabled: bool = True
    snapshot_interval_s: int = 60
    ai_monitoring: bool = False
    url: str | None = None  # para snapshot_url


class CameraPatch(BaseModel):
    name: str | None = None
    enabled: bool | None = None
    snapshot_interval_s: int | None = None
    ai_monitoring: bool | None = None


def image_url(kind: str, obj_id: str, user: User) -> str:
    token = sign_payload({"k": kind, "id": obj_id, "org": user.organization_id}, ttl_seconds=300)
    return f"/api/cameras/image/{kind}/{obj_id}?token={token}"


def camera_out(c: Camera, user: User, printer: Printer | None) -> dict:
    return {"id": c.id, "name": c.name, "kind": c.kind, "kind_label": KINDS.get(c.kind, c.kind), "enabled": c.enabled,
            "printer_id": c.printer_id, "printer_name": printer.name if printer else None,
            "printer_status": printer.status if printer else None, "progress": (printer.state or {}).get("progress") if printer else None,
            "snapshot_interval_s": c.snapshot_interval_s, "ai_monitoring": c.ai_monitoring,
            "last_snapshot_at": c.last_snapshot_at.isoformat() if c.last_snapshot_at else None,
            "last_error": c.last_error,
            "image_url": image_url("cam", c.id, user) if c.last_snapshot_key else None,
            "gateway_connected": hub.is_connected(printer.gateway_id) if printer else False}


@router.get("")
def list_cameras(user: User = Depends(require("cameras.view")), db: Session = Depends(get_db)):
    printers = {p.id: p for p in db.scalars(org_select(Printer, user))}
    return {"cameras": [camera_out(c, user, printers.get(c.printer_id)) for c in db.scalars(org_select(Camera, user))],
            "kinds": KINDS}


@router.post("")
async def create_camera(body: CameraIn, request: Request, user: User = Depends(require("printers.manage")),
                        db: Session = Depends(get_db)):
    if body.kind not in KINDS:
        raise HTTPException(422, "Tipo de câmera inválido.")
    printer = get_owned(db, Printer, body.printer_id, user) if body.printer_id else None
    if body.kind.startswith("bambu") and (printer is None or printer.adapter != "bambu_lan"):
        raise HTTPException(422, "Câmeras Bambu exigem uma impressora Bambu Lab vinculada.")
    if body.kind == "snapshot_url" and not body.url:
        raise HTTPException(422, "Informe a URL de snapshot.")
    c = Camera(organization_id=user.organization_id, printer_id=body.printer_id, name=body.name, kind=body.kind,
               enabled=body.enabled, snapshot_interval_s=max(body.snapshot_interval_s, 10), ai_monitoring=body.ai_monitoring)
    if body.url and printer is not None:
        printer.options = dict(printer.options or {}, camera_url=body.url)
    db.add(c)
    db.flush()
    audit(db, user.organization_id, "camera.created", user_id=user.id, entity="camera", entity_id=c.id, request=request)
    db.commit()
    await push_config(printer.gateway_id if printer else None)
    return camera_out(c, user, printer)


@router.patch("/{camera_id}")
async def update_camera(camera_id: str, body: CameraPatch, user: User = Depends(require("printers.manage")),
                        db: Session = Depends(get_db)):
    c = get_owned(db, Camera, camera_id, user)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(c, k, max(v, 10) if k == "snapshot_interval_s" else v)
    db.commit()
    printer = db.get(Printer, c.printer_id) if c.printer_id else None
    await push_config(printer.gateway_id if printer else None)
    return camera_out(c, user, printer)


@router.delete("/{camera_id}")
async def delete_camera(camera_id: str, user: User = Depends(require("printers.manage")), db: Session = Depends(get_db)):
    c = get_owned(db, Camera, camera_id, user)
    printer = db.get(Printer, c.printer_id) if c.printer_id else None
    db.delete(c)
    db.commit()
    await push_config(printer.gateway_id if printer else None)
    return {"ok": True}


@router.post("/{camera_id}/snapshot")
async def take_snapshot(camera_id: str, user: User = Depends(require("cameras.view")), db: Session = Depends(get_db)):
    """Solicita uma imagem atual ao gateway (somente via métodos autorizados do fabricante)."""
    c = get_owned(db, Camera, camera_id, user)
    printer = db.get(Printer, c.printer_id) if c.printer_id else None
    if printer is None or not hub.is_connected(printer.gateway_id):
        raise HTTPException(503, "Gateway da câmera desconectado.")
    try:
        res = await hub.request(printer.gateway_id, {"type": "snapshot", "camera_id": c.id, "printer_id": printer.id},
                                timeout=25)
    except asyncio.TimeoutError:
        raise HTTPException(504, "A câmera não respondeu.") from None
    if res.get("error"):
        raise HTTPException(502, f"Câmera indisponível: {res['error']}")
    await asyncio.sleep(0.2)  # o armazenamento ocorre na tarefa de recepção
    db.refresh(c)
    return camera_out(c, user, printer)


@router.get("/alert-image/{alert_id}")
def alert_image_url(alert_id: str, user: User = Depends(require("cameras.view")), db: Session = Depends(get_db)):
    a = get_owned(db, AIAlert, alert_id, user)
    if not (a.evidence or {}).get("image_key"):
        raise HTTPException(404, "Alerta sem imagem")
    return {"url": image_url("alert", a.id, user)}


@router.get("/image/{kind}/{obj_id}")
def image(kind: str, obj_id: str, token: str, db: Session = Depends(get_db)):
    data = verify_signed(token)
    if not data or data.get("id") != obj_id or data.get("k") != kind:
        raise HTTPException(401, "Link expirado")
    if kind == "cam":
        obj = db.get(Camera, obj_id)
        key = obj.last_snapshot_key if obj else None
    else:
        obj = db.get(AIAlert, obj_id)
        key = (obj.evidence or {}).get("image_key") if obj else None
    if obj is None or obj.organization_id != data.get("org") or not key:
        raise HTTPException(404, "Imagem não encontrada")
    return Response(storage().get(key), media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.get("/by-printer/{printer_id}")
def camera_for_printer(printer_id: str, user: User = Depends(require("cameras.view")), db: Session = Depends(get_db)):
    p = get_owned(db, Printer, printer_id, user)
    c = db.scalar(select(Camera).where(Camera.printer_id == p.id).limit(1))
    return camera_out(c, user, p) if c else None
