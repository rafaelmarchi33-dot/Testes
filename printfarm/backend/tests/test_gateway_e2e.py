"""Teste ponta a ponta: API real (uvicorn) + agente real do gateway + adaptador Moonraker real
falando com um servidor HTTP que implementa a API Moonraker (impressora de bancada de teste).

Valida: pareamento, conexão de saída do gateway, capacidades confirmadas pelo gateway, telemetria,
histórico de impressão, comandos (bloqueados até validação), detecção de interrupção e buffer offline.
"""
from __future__ import annotations

import asyncio
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import FastAPI

from conftest import STRONG

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "gateway"))

from m2m_gateway.agent import Agent, enroll  # noqa: E402
from m2m_gateway.store import LocalConfig  # noqa: E402


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Server(uvicorn.Server):
    def install_signal_handlers(self):  # executa em thread
        pass


def serve(app, port):
    srv = Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", ws="websockets-sansio"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    return srv, t


def bench_moonraker():
    """Servidor com a API HTTP do Moonraker; o estado é controlado pelo teste."""
    st = {"state": "standby", "progress": 0.0, "filename": "", "duration": 0.0, "calls": []}
    app = FastAPI()

    @app.get("/server/info")
    def info():
        return {"result": {"klippy_state": "ready", "moonraker_version": "v0.9-bancada"}}

    @app.get("/server/webcams/list")
    def cams():
        return {"result": {"webcams": []}}

    @app.get("/printer/objects/query")
    def query():
        return {"result": {"status": {
            "print_stats": {"state": st["state"], "filename": st["filename"], "print_duration": st["duration"], "info": {}},
            "extruder": {"temperature": 215.0 if st["state"] == "printing" else 25.0, "target": 215.0 if st["state"] == "printing" else 0},
            "heater_bed": {"temperature": 60.0 if st["state"] == "printing" else 25.0, "target": 60.0 if st["state"] == "printing" else 0},
            "display_status": {"progress": st["progress"]}, "virtual_sdcard": {}, "webhooks": {"state": "ready"}}}}

    for action in ("pause", "resume", "cancel"):
        def handler(a=action):
            st["calls"].append(a)
            st["state"] = {"pause": "paused", "resume": "printing", "cancel": "cancelled"}[a]
            return {"result": "ok"}
        app.post(f"/printer/print/{action}")(handler)
    return app, st


def wait_for(fn, timeout=20.0, interval=0.2):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"condição não atingida em {timeout}s (último valor: {last!r})")


def test_gateway_end_to_end(tmp_path, monkeypatch):
    from app.config import get_settings
    from app.main import app

    monkeypatch.setattr(get_settings(), "gateway_offline_seconds", 3)
    api_port, printer_port = free_port(), free_port()
    api_srv, _ = serve(app, api_port)
    bench_app, bench = bench_moonraker()
    bench_srv, bench_thread = serve(bench_app, printer_port)
    base = f"http://127.0.0.1:{api_port}"
    c = httpx.Client(base_url=base, timeout=30)
    agent = None
    loop = asyncio.new_event_loop()
    try:
        tok = c.post("/api/auth/setup", json={"organization": "Fazenda", "name": "Admin", "email": "adm@t.com",
                                              "password": STRONG}).json()["access_token"]
        c.headers["Authorization"] = f"Bearer {tok}"

        # 1) pareamento com código de uso único
        g = c.post("/api/gateways", json={"name": "Raspberry Pi"}).json()
        local = LocalConfig(tmp_path / "gw")
        enroll(base, g["pairing_code"], local)
        assert local.get("token")
        with pytest.raises(SystemExit):  # código não pode ser reutilizado
            enroll(base, g["pairing_code"], LocalConfig(tmp_path / "gw2"))

        # 2) impressora cadastrada no gateway; ainda sem gateway conectado => não pode ser "online"
        p = c.post("/api/printers", json={"name": "Voron 1", "brand": "Voron", "model": "Voron 2.4", "adapter": "moonraker",
                                          "gateway_id": g["gateway"]["id"], "host": "127.0.0.1", "port": printer_port}).json()
        pid = p["id"]
        assert c.get(f"/api/printers/{pid}").json()["connection"] != "online"

        # 3) gateway inicia: conexão de saída WSS com token individual
        agent = Agent(local, telemetry_interval=0.3)
        th = threading.Thread(target=lambda: loop.run_until_complete(agent.run()), daemon=True)
        th.start()
        wait_for(lambda: c.get("/api/gateways").json()[0]["connected"])
        wait_for(lambda: c.get(f"/api/printers/{pid}").json()["connection"] == "online")
        printer = c.get(f"/api/printers/{pid}").json()
        caps = printer["capabilities"]
        assert caps["telemetry"]["supported"] and caps["pause_print"]["supported"]
        assert caps["ams"]["supported"] is False

        # 4) comandos bloqueados até validação + confirmação do administrador
        r = c.post(f"/api/printers/{pid}/commands", json={"action": "pause_print"})
        assert r.status_code in (403, 409), r.text
        assert c.post(f"/api/printers/{pid}/enable-commands", json={"confirm_prerequisites": True}).status_code == 409
        v = c.post(f"/api/printers/{pid}/validate").json()
        assert v["validation_report"]["ok"] is True
        assert c.post(f"/api/printers/{pid}/enable-commands", json={"confirm_prerequisites": True}).status_code == 200

        # 5) impressão observada: histórico aberto e telemetria real
        bench.update(state="printing", progress=0.25, filename="suporte.gcode", duration=600)
        wait_for(lambda: c.get(f"/api/printers/{pid}").json()["status"] == "printing")
        st = c.get(f"/api/printers/{pid}").json()["state"]
        assert st["nozzle_temp"] == 215.0 and st["progress"] == 25.0
        wait_for(lambda: any(h["outcome"] == "running" for h in c.get(f"/api/printers/{pid}/history").json()))

        # 6) pausa remota: idempotente e auditada
        key = "pausa-unica-1"
        r1 = c.post(f"/api/printers/{pid}/commands", json={"action": "pause_print", "idempotency_key": key})
        assert r1.status_code == 200 and r1.json()["status"] == "ok", r1.text
        r2 = c.post(f"/api/printers/{pid}/commands", json={"action": "pause_print", "idempotency_key": key})
        assert r2.json()["id"] == r1.json()["id"]
        assert bench["calls"] == ["pause"]  # não reenviado
        wait_for(lambda: c.get(f"/api/printers/{pid}").json()["status"] == "paused")

        # cancelamento exige confirmação explícita
        assert c.post(f"/api/printers/{pid}/commands", json={"action": "cancel_print"}).status_code == 428

        # 7) conclusão
        c.post(f"/api/printers/{pid}/commands", json={"action": "resume_print"})
        bench.update(state="complete", progress=1.0)
        wait_for(lambda: any(h["outcome"] == "success" for h in c.get(f"/api/printers/{pid}/history").json()))

        # 8) impressora some da rede durante uma impressão => offline + alerta de interrupção
        bench.update(state="printing", progress=0.1, filename="peca2.gcode", duration=60)
        wait_for(lambda: c.get(f"/api/printers/{pid}").json()["status"] == "printing")
        bench_srv.should_exit = True
        bench_thread.join(5)
        wait_for(lambda: c.get(f"/api/printers/{pid}").json()["connection"] == "offline", timeout=30)
        alerts = c.get("/api/alerts").json()
        assert any("interromp" in (a.get("title", "") + a.get("message", "")).lower() or a.get("kind") == "connection_lost"
                   for a in alerts), alerts
    finally:
        if agent:
            loop.call_soon_threadsafe(agent.stop)
            time.sleep(0.5)
        api_srv.should_exit = True
        bench_srv.should_exit = True
