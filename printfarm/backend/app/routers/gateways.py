"""Cadastro, pareamento e canal WebSocket dos M2M Edge Gateways."""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..broker import broker
from ..config import get_settings
from ..db import SessionLocal, as_utc, get_db, utcnow
from ..deps import audit, get_owned, org_select, require
from ..models import Camera, Gateway, PrintFile, Printer, PrinterCapability, PrinterEvent, User
from ..security import decrypt_json, random_token, rate_limiter, sha256, verify_signed
from ..services import ai_assistant, telemetry, vision
from ..services.gateway_hub import GatewayConn, hub
from ..storage import storage

log = logging.getLogger("m2m.gateway")
router = APIRouter(tags=["gateways"])

PAIRING_TTL_MIN = 30


class GatewayIn(BaseModel):
    name: str


class EnrollIn(BaseModel):
    code: str
    hostname: str | None = None
    version: str | None = None
    platform: str | None = None


def gateway_out(g: Gateway, printers: int = 0) -> dict:
    return {"id": g.id, "name": g.name, "status": g.status, "connected": hub.is_connected(g.id),
            "hostname": g.hostname, "version": g.version, "platform": g.platform, "local_ip": g.local_ip,
            "last_seen_at": g.last_seen_at.isoformat() if g.last_seen_at else None, "host_metrics": g.host_metrics,
            "discovered": g.discovered, "printers": printers,
            "pairing_pending": bool(g.pairing_code_hash and g.pairing_expires_at and as_utc(g.pairing_expires_at) > utcnow())}


@router.get("/api/gateways")
def list_gateways(user: User = Depends(require("printers.view")), db: Session = Depends(get_db)):
    gws = db.scalars(org_select(Gateway, user).where(Gateway.status != "revoked").order_by(Gateway.created_at)).all()
    counts = {}
    for p in db.scalars(org_select(Printer, user)):
        counts[p.gateway_id] = counts.get(p.gateway_id, 0) + 1
    return [gateway_out(g, counts.get(g.id, 0)) for g in gws]


def _pairing_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(4)) + "-" + "".join(secrets.choice(alphabet) for _ in range(4))


@router.post("/api/gateways")
def create_gateway(body: GatewayIn, request: Request, user: User = Depends(require("gateways.manage")),
                   db: Session = Depends(get_db)):
    code = _pairing_code()
    g = Gateway(organization_id=user.organization_id, name=body.name, status="pending",
                pairing_code_hash=sha256(code.replace("-", "")),
                pairing_expires_at=utcnow() + timedelta(minutes=PAIRING_TTL_MIN))
    db.add(g)
    db.flush()
    audit(db, user.organization_id, "gateway.created", user_id=user.id, entity="gateway", entity_id=g.id, request=request)
    db.commit()
    return {"gateway": gateway_out(g), "pairing_code": code, "expires_in_minutes": PAIRING_TTL_MIN,
            "cloud_url": get_settings().api_public_url,
            "command": f"sudo m2m-gateway enroll --cloud {get_settings().api_public_url} --code {code}"}


@router.post("/api/gateways/{gateway_id}/pairing-code")
def new_pairing_code(gateway_id: str, request: Request, user: User = Depends(require("gateways.manage")),
                     db: Session = Depends(get_db)):
    """Gera novo código (ex.: reinstalação). O token anterior continua válido até o novo pareamento."""
    g = get_owned(db, Gateway, gateway_id, user)
    code = _pairing_code()
    g.pairing_code_hash = sha256(code.replace("-", ""))
    g.pairing_expires_at = utcnow() + timedelta(minutes=PAIRING_TTL_MIN)
    audit(db, user.organization_id, "gateway.pairing_code", user_id=user.id, entity="gateway", entity_id=g.id, request=request)
    db.commit()
    return {"pairing_code": code, "expires_in_minutes": PAIRING_TTL_MIN,
            "command": f"sudo m2m-gateway enroll --cloud {get_settings().api_public_url} --code {code}"}


@router.patch("/api/gateways/{gateway_id}")
def rename_gateway(gateway_id: str, body: GatewayIn, user: User = Depends(require("gateways.manage")),
                   db: Session = Depends(get_db)):
    g = get_owned(db, Gateway, gateway_id, user)
    g.name = body.name
    db.commit()
    return gateway_out(g)


@router.delete("/api/gateways/{gateway_id}")
async def revoke_gateway(gateway_id: str, request: Request, user: User = Depends(require("gateways.manage")),
                         db: Session = Depends(get_db)):
    g = get_owned(db, Gateway, gateway_id, user)
    g.status = "revoked"
    g.token_hash = None
    g.pairing_code_hash = None
    for p in db.scalars(select(Printer).where(Printer.gateway_id == g.id)):
        p.gateway_id = None
        p.connection = "unknown"
        p.status = "offline"
    audit(db, user.organization_id, "gateway.revoked", user_id=user.id, entity="gateway", entity_id=g.id, request=request)
    db.commit()
    conn = hub.conns.get(g.id)
    if conn:
        await conn.ws.close(code=4003)
    return {"ok": True}


@router.post("/api/gateways/{gateway_id}/discover")
async def discover(gateway_id: str, user: User = Depends(require("printers.manage")), db: Session = Depends(get_db)):
    g = get_owned(db, Gateway, gateway_id, user)
    if not hub.is_connected(g.id):
        raise HTTPException(503, "Gateway desconectado.")
    try:
        res = await hub.request(g.id, {"type": "discover", "timeout": 8}, timeout=20)
    except asyncio.TimeoutError:
        raise HTTPException(504, "Gateway não respondeu.") from None
    g.discovered = res.get("devices", [])
    db.commit()
    return {"devices": g.discovered}


@router.post("/api/gateways/{gateway_id}/update")
async def request_update(gateway_id: str, body: dict, request: Request, user: User = Depends(require("gateways.manage")),
                         db: Session = Depends(get_db)):
    """Envia oferta de atualização assinada; o gateway verifica a assinatura Ed25519 antes de instalar."""
    g = get_owned(db, Gateway, gateway_id, user)
    for k in ("version", "url", "sha256", "signature"):
        if not body.get(k):
            raise HTTPException(422, f"Campo obrigatório: {k}")
    if not hub.is_connected(g.id):
        raise HTTPException(503, "Gateway desconectado.")
    res = await hub.request(g.id, {"type": "update", **{k: body[k] for k in ("version", "url", "sha256", "signature")}},
                            timeout=600)
    audit(db, user.organization_id, "gateway.update", user_id=user.id, entity="gateway", entity_id=g.id,
          details={"version": body["version"], "result": res.get("ok")}, request=request)
    db.commit()
    return res


@router.get("/api/gateways/{gateway_id}/logs")
def gateway_logs(gateway_id: str, user: User = Depends(require("printers.view")), db: Session = Depends(get_db)):
    g = get_owned(db, Gateway, gateway_id, user)
    rows = db.scalars(select(PrinterEvent).where(PrinterEvent.gateway_id == g.id)
                      .order_by(PrinterEvent.ts.desc()).limit(200)).all()
    return [{"ts": e.ts.isoformat(), "kind": e.kind, "message": e.message, "data": e.data} for e in rows]


@router.post("/api/gateways/enroll")
def enroll(body: EnrollIn, request: Request, db: Session = Depends(get_db)):
    """Chamado pelo gateway com o código de pareamento. Devolve um token individual (exibido uma única vez)."""
    ip = request.client.host if request.client else "?"
    if not rate_limiter.hit(f"enroll:{ip}", 10, 600):
        raise HTTPException(429, "Muitas tentativas de pareamento.")
    code = body.code.strip().upper().replace("-", "")
    g = db.scalar(select(Gateway).where(Gateway.pairing_code_hash == sha256(code)))
    if not g or g.status == "revoked" or not g.pairing_expires_at or as_utc(g.pairing_expires_at) < utcnow():
        raise HTTPException(401, "Código de pareamento inválido ou expirado.")
    token = random_token(48)
    g.token_hash = sha256(token)
    g.pairing_code_hash = None
    g.pairing_expires_at = None
    g.hostname, g.version, g.platform = body.hostname, body.version, body.platform
    g.status = "offline"
    audit(db, g.organization_id, "gateway.enrolled", actor="gateway", entity="gateway", entity_id=g.id,
          details={"hostname": body.hostname, "version": body.version}, request=request)
    db.commit()
    return {"gateway_id": g.id, "token": token, "ws_path": "/ws/gateway"}


@router.get("/api/gateway-files/{file_id}")
def gateway_file(file_id: str, token: str, db: Session = Depends(get_db)):
    """Download do arquivo de impressão pelo gateway com token assinado e de curta duração."""
    data = verify_signed(token)
    if not data or data.get("file_id") != file_id:
        raise HTTPException(401, "Token inválido ou expirado")
    f = db.get(PrintFile, file_id)
    if f is None:
        raise HTTPException(404, "Arquivo não encontrado")
    g = db.get(Gateway, data.get("gw"))
    if g is None or g.organization_id != f.organization_id or g.status == "revoked":
        raise HTTPException(403, "Gateway não autorizado")
    return Response(storage().get(f.storage_key), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{f.filename}"', "X-SHA256": f.sha256})


# --------------------------------------------------------------------------- WebSocket do gateway
def printer_config(p: Printer) -> dict:
    return {"id": p.id, "name": p.name, "adapter": p.adapter, "brand": p.brand, "model": p.model, "serial": p.serial,
            "host": p.host, "port": p.port, "options": p.options or {}, "credentials": decrypt_json(p.credentials_enc)}


def gateway_config(db: Session, gateway_id: str) -> dict:
    printers = db.scalars(select(Printer).where(Printer.gateway_id == gateway_id)).all()
    cams = db.scalars(select(Camera).where(Camera.printer_id.in_([p.id for p in printers]) if printers else False)).all()
    return {"type": "config", "printers": [printer_config(p) for p in printers],
            "cameras": [{"id": c.id, "printer_id": c.printer_id, "kind": c.kind, "enabled": c.enabled,
                         "interval_s": c.snapshot_interval_s} for c in cams],
            "telemetry_interval_s": 5}


async def push_config(gateway_id: str | None):
    if not gateway_id or not hub.is_connected(gateway_id):
        return
    db = SessionLocal()
    try:
        cfg = gateway_config(db, gateway_id)
    finally:
        db.close()
    try:
        await hub.send(gateway_id, cfg)
    except Exception as exc:  # pragma: no cover
        log.warning("falha ao enviar configuração: %s", exc)


def _set_capabilities(db: Session, printer: Printer, caps: dict):
    current = {c.capability: c for c in printer.capabilities}
    for name, info in caps.items():
        c = current.get(name)
        if c is None:
            c = PrinterCapability(printer_id=printer.id, capability=name)
            printer.capabilities.append(c)
        c.supported = bool(info.get("supported"))
        c.verified = bool(info.get("verified")) or (c.verified and c.supported)
        c.note = (info.get("note") or None)
        if c.note:
            c.note = c.note[:300]


async def _handle_snapshot(gw: Gateway, msg: dict):
    import base64

    db = SessionLocal()
    try:
        cam = db.get(Camera, msg.get("camera_id")) if msg.get("camera_id") else db.scalar(
            select(Camera).where(Camera.printer_id == msg.get("printer_id")).limit(1))
        if cam is None or cam.organization_id != gw.organization_id:
            return
        if msg.get("error"):
            cam.last_error = str(msg["error"])[:300]
            db.commit()
            return
        jpeg = base64.b64decode(msg.get("jpeg_b64") or "")
        if not jpeg.startswith(b"\xff\xd8"):
            cam.last_error = "imagem inválida recebida do gateway"
            db.commit()
            return
        vision.store_snapshot(db, cam, jpeg)
        db.commit()
        printer = db.get(Printer, cam.printer_id) if cam.printer_id else None
        if cam.ai_monitoring and printer and printer.status == "printing" and ai_assistant.ai_enabled():
            st = printer.state or {}
            ctx = f"impressora {printer.brand} {printer.model}, progresso {st.get('progress')}%, camada {st.get('layer')}/{st.get('total_layers')}"
            try:
                result = await ai_assistant.analyze_image(jpeg, ctx)
                vision.register_analysis(db, cam, printer, result, jpeg)
                db.commit()
            except Exception as exc:
                log.warning("análise visual falhou: %s", exc)
    finally:
        db.close()


@router.websocket("/ws/gateway")
async def gateway_ws(ws: WebSocket):
    auth = ws.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else ws.query_params.get("token", "")
    db = SessionLocal()
    gw = db.scalar(select(Gateway).where(Gateway.token_hash == sha256(token))) if token else None
    if gw is None or gw.status == "revoked":
        db.close()
        await ws.close(code=4001)
        return
    await ws.accept()
    conn = GatewayConn(gateway_id=gw.id, organization_id=gw.organization_id, ws=ws)
    old = hub.register(conn)
    if old is not None:
        try:
            await old.ws.close(code=4009)
        except Exception:
            pass
    was_offline = gw.status != "online"
    gw.status = "online"
    gw.last_seen_at = utcnow()
    gw.public_ip = ws.headers.get("x-forwarded-for", ws.client.host if ws.client else None)
    db.add(PrinterEvent(organization_id=gw.organization_id, gateway_id=gw.id, kind="gateway_connected",
                        message=f"Gateway {gw.name} conectado"))
    db.commit()
    org_id, gw_id = gw.organization_id, gw.id
    db.close()
    broker.publish(org_id, "gateway", {"id": gw_id, "status": "online"})
    await push_config(gw_id)
    try:
        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            await _handle_message(gw_id, org_id, msg, ws)
    except WebSocketDisconnect:
        pass
    finally:
        hub.unregister(gw_id, conn)
        if gw_id not in hub.conns:
            # o status só vira "offline" após o limite sem comunicação (evita oscilação em reconexões rápidas)
            db = SessionLocal()
            try:
                db.add(PrinterEvent(organization_id=org_id, gateway_id=gw_id, kind="gateway_disconnected",
                                    message="Conexão do gateway encerrada"))
                db.commit()
            finally:
                db.close()
        _ = was_offline


BUFFERED_TYPES = {"telemetry", "capabilities", "event"}


async def _handle_message(gw_id: str, org_id: str, msg: dict, ws: WebSocket):
    mtype = msg.get("type")
    if mtype in ("response", "command_result", "validation_result", "discovery_result", "snapshot_result", "update_result"):
        hub.resolve(msg.get("request_id"), msg)
        if mtype != "snapshot_result":
            return
    db = SessionLocal()
    try:
        gw = db.get(Gateway, gw_id)
        if gw is None or gw.status == "revoked":
            await ws.close(code=4003)
            return
        gw.last_seen_at = utcnow()
        seq = int(msg.get("seq") or 0)
        if seq and mtype in BUFFERED_TYPES:
            # mensagens com entrega garantida: deduplica reenvios após quedas e confirma
            if seq <= (gw.last_seq or 0):
                db.commit()
                await ws.send_json({"type": "ack", "seq": seq})
                return
        if mtype == "hello":
            gw.version = msg.get("version") or gw.version
            gw.hostname = msg.get("hostname") or gw.hostname
            gw.platform = msg.get("platform") or gw.platform
            gw.local_ip = msg.get("local_ip") or gw.local_ip
            # buffer local recriado (ex.: reinstalação): reinicia a numeração esperada
            if msg.get("last_seq") is not None and int(msg["last_seq"]) < (gw.last_seq or 0):
                gw.last_seq = 0
        elif mtype == "metrics":
            gw.host_metrics = msg.get("metrics") or {}
        elif mtype == "telemetry":
            printer = db.get(Printer, msg.get("printer_id"))
            if printer is not None and printer.gateway_id == gw_id:
                from datetime import datetime

                ts = datetime.fromisoformat(msg["ts"]) if msg.get("ts") else None
                telemetry.process(db, printer, msg.get("data") or {}, ts,
                                  store_interval_s=get_settings().telemetry_store_interval_seconds)
        elif mtype == "capabilities":
            printer = db.get(Printer, msg.get("printer_id"))
            if printer is not None and printer.gateway_id == gw_id:
                _set_capabilities(db, printer, msg.get("capabilities") or {})
                if msg.get("validation"):
                    printer.validation_report = msg["validation"]
                broker.publish(org_id, "printer", {"id": printer.id, "capabilities_updated": True})
        elif mtype == "event":
            printer = db.get(Printer, msg.get("printer_id")) if msg.get("printer_id") else None
            db.add(PrinterEvent(organization_id=org_id, printer_id=printer.id if printer and printer.gateway_id == gw_id else None,
                                gateway_id=gw_id, kind=str(msg.get("kind", "event"))[:40],
                                message=str(msg.get("message", ""))[:500], data=msg.get("data") or {}))
        elif mtype == "log":
            if msg.get("level") in ("warning", "error"):
                db.add(PrinterEvent(organization_id=org_id, gateway_id=gw_id, kind=f"gateway_{msg['level']}",
                                    message=str(msg.get("message", ""))[:500]))
        elif mtype in ("snapshot", "snapshot_result"):
            db.commit()
            db.close()
            db = None
            g = Gateway(id=gw_id, organization_id=org_id)
            asyncio.create_task(_handle_snapshot(g, msg))
            return
        elif mtype == "ping":
            await ws.send_json({"type": "pong", "ts": utcnow().isoformat()})
        if seq and mtype in BUFFERED_TYPES:
            gw.last_seq = seq
        db.commit()
        if seq and mtype in BUFFERED_TYPES:
            await ws.send_json({"type": "ack", "seq": seq})
    finally:
        if db is not None:
            db.close()


def mark_stale_gateways(db: Session) -> list[str]:
    """Gateways sem mensagens além do limite: marca offline e as impressoras como sem comunicação."""
    limit = utcnow() - timedelta(seconds=get_settings().gateway_offline_seconds)
    out = []
    for g in db.scalars(select(Gateway).where(Gateway.status == "online")):
        if g.last_seen_at and as_utc(g.last_seen_at) >= limit:
            continue  # mensagem recente (gateways enviam ping a cada 20 s)
        g.status = "offline"
        out.append(g.id)
    for g in db.scalars(select(Gateway).where(Gateway.status == "offline")):
        printers = db.scalars(select(Printer).where(Printer.gateway_id == g.id, Printer.connection == "online")).all()
        for p in printers:
            telemetry.process(db, p, {**(p.state or {}), "connection": "offline"})
        if g.id in out:
            from ..services import automation

            db.add(PrinterEvent(organization_id=g.organization_id, gateway_id=g.id, kind="gateway_offline",
                                message=f"Gateway {g.name} sem comunicação"))
            broker.publish(g.organization_id, "gateway", {"id": g.id, "status": "offline"})
            automation.fire(db, g.organization_id, "gateway_offline",
                            {"gateway_id": g.id, "message": f"{g.name}: sem comunicação com a nuvem. Verifique energia e internet.",
                             "link": "/printers?tab=gateways"})
    return out
