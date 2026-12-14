"""MIND2MATTER 3D PRINT FARM OS — API."""
from __future__ import annotations

import asyncio
import contextlib
import logging

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text

from .broker import broker
from .config import get_settings, validate_production
from .db import SessionLocal, engine
from .models import User
from .routers import admin, ai, auth, cameras, finance, gateways, materials, printers, production, queue, reports
from .security import decode_access_token, hash_password
from .services.gateway_hub import hub

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("m2m")


def bootstrap():
    """Cria funções padrão e, opcionalmente, o admin inicial definido por variáveis de ambiente."""
    s = get_settings()
    db = SessionLocal()
    try:
        roles = auth.ensure_roles(db)
        if s.bootstrap_admin_email and s.bootstrap_admin_password and not db.scalar(select(User).limit(1)):
            org = auth.create_organization(db, s.bootstrap_org_name)
            db.add(User(organization_id=org.id, role_id=roles["admin"].id, email=s.bootstrap_admin_email.lower(),
                        name="Administrador", password_hash=hash_password(s.bootstrap_admin_password)))
            log.info("Administrador inicial criado: %s", s.bootstrap_admin_email)
        db.commit()
    finally:
        db.close()


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    problems = validate_production(get_settings())
    if problems:
        raise RuntimeError("Configuração inválida para produção: " + " | ".join(problems))
    broker.bind_loop(asyncio.get_running_loop())
    bootstrap()
    task = None
    if get_settings().environment != "test":
        from .services.background import run_forever

        task = asyncio.create_task(run_forever())
    yield
    if task:
        task.cancel()


app = FastAPI(title="MIND2MATTER 3D PRINT FARM OS", version="1.0.0", lifespan=lifespan,
              docs_url="/api/docs", openapi_url="/api/openapi.json")
app.add_middleware(CORSMiddleware, allow_origins=get_settings().cors_list, allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if get_settings().is_production:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):  # pragma: no cover
    log.exception("erro não tratado em %s", request.url.path)
    return JSONResponse({"detail": "Erro interno. O incidente foi registrado."}, status_code=500)


for r in (auth, gateways, printers, cameras, queue, materials, production, finance, ai, admin, reports):
    app.include_router(r.router)


@app.get("/api/health")
def health():
    db_ok = True
    try:
        with engine().connect() as c:
            c.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    from .broker import redis_client

    return {"status": "ok" if db_ok else "degraded", "database": db_ok, "redis": redis_client() is not None,
            "gateways_connected": len(hub.conns)}


@app.websocket("/ws/ui")
async def ui_ws(ws: WebSocket):
    """Eventos em tempo real para a interface (status, alertas, notificações)."""
    data = decode_access_token(ws.query_params.get("token", ""))
    if not data:
        await ws.close(code=4001)
        return
    await ws.accept()
    org_id = data["org"]
    q = broker.subscribe(org_id)
    try:
        while True:
            getter = asyncio.create_task(q.get())
            receiver = asyncio.create_task(ws.receive_text())
            done, pending = await asyncio.wait({getter, receiver}, timeout=25, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            if receiver in done:
                receiver.result()  # propaga desconexão
            if getter in done:
                await ws.send_json(getter.result())
            elif not done:
                await ws.send_json({"event": "ping"})
                if decode_access_token(ws.query_params.get("token", "")) is None:
                    await ws.close(code=4001)  # token expirado: o cliente reconecta com token novo
                    return
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        broker.unsubscribe(org_id, q)
