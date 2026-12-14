"""Núcleo do M2M Edge Gateway: conexão com a nuvem, supervisão das impressoras e comandos."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import platform
import random
import re
import socket
import tempfile
import time
from datetime import datetime, timezone

import httpx
import websockets

from . import __version__, discovery, updater
from .adapters import AdapterError, NotSupported, PrinterAdapter, create_adapter
from .store import LocalConfig, Outbox

log = logging.getLogger("m2m.gateway")

ACTIONS = {
    "pause_print": "pause_print", "resume_print": "resume_print", "cancel_print": "cancel_print",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class PrinterWorker:
    """Supervisiona uma impressora: conexão, reconexão e leitura periódica."""

    def __init__(self, agent: "Agent", config: dict):
        self.agent = agent
        self.config = config
        self.id = config["id"]
        self.adapter: PrinterAdapter | None = None
        self.task: asyncio.Task | None = None
        self.last_sent: dict | None = None
        self.last_sent_at = 0.0
        self.connected = False
        self.lock = asyncio.Lock()  # serializa comandos por impressora

    def fingerprint_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.config, sort_keys=True).encode()).hexdigest()

    def start(self):
        self.task = asyncio.create_task(self.run(), name=f"printer-{self.id[:8]}")

    async def stop(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
        if self.adapter:
            try:
                await self.adapter.disconnect()
            except Exception:
                pass

    def _make_adapter(self) -> PrinterAdapter:
        cfg = json.loads(json.dumps(self.config))
        pins = self.agent.local.get("fingerprints", {})
        if pins.get(self.id):
            cfg.setdefault("options", {})["tls_fingerprint"] = pins[self.id]
        adapter = create_adapter(cfg, self.agent.adapter_event)
        if hasattr(adapter, "fingerprint_store"):
            adapter.fingerprint_store = self.agent.store_fingerprint
        return adapter

    async def run(self):
        backoff = 2
        while True:
            self.adapter = self._make_adapter()
            try:
                await self.adapter.connect()
                self.connected = True
                backoff = 2
                self.agent.adapter_event(self.id, "adapter_connected", f"Conectado via {self.adapter.adapter_name}", {})
                await self.agent.send_capabilities(self)
                await self.poll_loop()
            except asyncio.CancelledError:
                raise
            except (AdapterError, NotSupported) as exc:
                self.connected = False
                await self.publish({"connection": "offline", "error_message": str(exc)})
                self.agent.adapter_event(self.id, "adapter_error", str(exc), {})
            except Exception as exc:  # erro inesperado: registra e tenta de novo
                self.connected = False
                log.exception("falha no adaptador %s", self.id)
                await self.publish({"connection": "offline", "error_message": f"erro interno: {exc}"})
            try:
                await self.adapter.disconnect()
            except Exception:
                pass
            await asyncio.sleep(backoff + random.random())
            backoff = min(backoff * 2, 60)

    async def poll_loop(self):
        interval = self.agent.telemetry_interval
        failures = 0
        while True:
            status = await self.adapter.get_status()
            await self.publish(status)
            if status.get("connection") == "offline":
                failures += 1
                if failures >= 6:
                    raise AdapterError(status.get("error_message") or "sem comunicação")
            else:
                failures = 0
            await asyncio.sleep(interval)

    async def publish(self, status: dict):
        """Envia telemetria quando muda de forma relevante ou a cada 30 s (heartbeat)."""
        now = time.time()
        relevant = {k: status.get(k) for k in ("connection", "state", "error_code", "file", "layer")}
        prev = {k: (self.last_sent or {}).get(k) for k in relevant}
        changed = relevant != prev
        temps_changed = self.last_sent is None or any(
            abs((status.get(k) or 0) - ((self.last_sent or {}).get(k) or 0)) >= 2
            for k in ("nozzle_temp", "bed_temp")) or abs((status.get("progress") or 0) - ((self.last_sent or {}).get("progress") or 0)) >= 1
        heartbeat = 30 if self.agent.cloud_connected else 120
        if changed or (temps_changed and now - self.last_sent_at >= 5) or now - self.last_sent_at >= heartbeat:
            self.last_sent, self.last_sent_at = status, now
            await self.agent.enqueue("telemetry", {"type": "telemetry", "printer_id": self.id, "ts": now_iso(), "data": status})


class Agent:
    def __init__(self, local: LocalConfig, outbox: Outbox | None = None, telemetry_interval: float = 5.0):
        self.local = local
        self.cloud_url = local.get("cloud_url", "").rstrip("/")
        self.token = local.get("token")
        self.outbox = outbox or Outbox(local.dir / "outbox.db")
        self.telemetry_interval = telemetry_interval
        self.workers: dict[str, PrinterWorker] = {}
        self.cameras: dict[str, dict] = {}
        self.camera_tasks: dict[str, asyncio.Task] = {}
        self.ws = None
        self.cloud_connected = False
        self.started = time.time()
        self._send_lock = asyncio.Lock()
        self._stop = asyncio.Event()
        self.restart_requested = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._flushing = False

    # ------------------------------------------------------------------ nuvem
    def ws_url(self) -> str:
        url = self.cloud_url.replace("https://", "wss://").replace("http://", "ws://")
        return f"{url}/ws/gateway"

    async def run(self):
        if not self.token:
            raise SystemExit("Gateway não pareado. Execute: m2m-gateway enroll --cloud <url> --code <código>")
        self._loop = asyncio.get_running_loop()
        tasks = [asyncio.create_task(self.cloud_loop()), asyncio.create_task(self.metrics_loop())]
        await self._stop.wait()
        for t in tasks + list(self.camera_tasks.values()):
            t.cancel()
        await asyncio.gather(*tasks, *self.camera_tasks.values(), return_exceptions=True)
        for w in list(self.workers.values()):
            await w.stop()
        self.outbox.close()

    def stop(self):
        self._stop.set()

    async def cloud_loop(self):
        backoff = 1
        while not self._stop.is_set():
            try:
                async with websockets.connect(self.ws_url(), additional_headers={"Authorization": f"Bearer {self.token}"},
                                              ping_interval=20, ping_timeout=20, max_size=32 * 1024 * 1024) as ws:
                    self.ws = ws
                    self.cloud_connected = True
                    backoff = 1
                    log.info("conectado à nuvem %s", self.cloud_url)
                    await self.send({"type": "hello", "version": __version__, "hostname": socket.gethostname(),
                                     "platform": f"{platform.system()} {platform.machine()} py{platform.python_version()}",
                                     "local_ip": discovery.local_ip(), "buffered": self.outbox.count(),
                                     "last_seq": self.outbox.last_seq()})
                    flusher = asyncio.create_task(self.flush_outbox())
                    pinger = asyncio.create_task(self.ping_loop())
                    try:
                        async for raw in ws:
                            try:
                                msg = json.loads(raw)
                            except ValueError:
                                continue
                            asyncio.create_task(self.handle(msg))
                    finally:
                        flusher.cancel()
                        pinger.cancel()
                    if ws.close_code in (4001, 4003):
                        log.error("a nuvem encerrou a sessão (código %s): token revogado ou inválido; refaça o pareamento",
                                  ws.close_code)
            except websockets.exceptions.InvalidStatus as exc:
                log.error("nuvem recusou a conexão: %s", exc)
            except (OSError, websockets.exceptions.WebSocketException, asyncio.TimeoutError) as exc:
                log.warning("sem conexão com a nuvem (%s); dados ficam no buffer local", exc)
            finally:
                self.ws = None
                self.cloud_connected = False
            await asyncio.sleep(min(backoff, 60) + random.random())
            backoff = min(backoff * 2, 60)

    async def ping_loop(self):
        while True:
            await asyncio.sleep(20)
            await self.send({"type": "ping"})

    async def send(self, msg: dict) -> bool:
        ws = self.ws
        if ws is None:
            return False
        try:
            async with self._send_lock:
                await ws.send(json.dumps(msg, default=str))
            return True
        except websockets.exceptions.ConnectionClosed:
            return False

    async def enqueue(self, kind: str, msg: dict):
        """Mensagens com garantia de entrega: gravadas no buffer e confirmadas pela nuvem."""
        seq = self.outbox.put(kind, msg)
        if self.cloud_connected and not self._flushing:
            await self.send(dict(msg, seq=seq))

    async def flush_outbox(self):
        self._flushing = True
        try:
            last = 0
            while True:
                rows = self.outbox.pending(after=last, limit=200)
                if not rows:
                    break
                for seq, _, payload in rows:
                    if not await self.send(dict(payload, seq=seq)):
                        return
                    last = seq
                await asyncio.sleep(0.05)
        finally:
            self._flushing = False

    # ------------------------------------------------------------------ mensagens da nuvem
    async def handle(self, msg: dict):
        t = msg.get("type")
        try:
            if t == "ack":
                self.outbox.ack(int(msg["seq"]))
            elif t == "config":
                await self.apply_config(msg)
            elif t == "command":
                await self.handle_command(msg)
            elif t == "validate":
                await self.handle_validate(msg)
            elif t == "discover":
                devices = await discovery.discover(float(msg.get("timeout", 8)))
                await self.send({"type": "discovery_result", "request_id": msg.get("request_id"), "devices": devices})
            elif t == "snapshot":
                await self.handle_snapshot(msg)
            elif t == "update":
                await self.handle_update(msg)
        except Exception as exc:
            log.exception("erro ao tratar %s", t)
            if msg.get("request_id"):
                await self.send({"type": "response", "request_id": msg["request_id"], "ok": False, "error": str(exc)})

    async def apply_config(self, cfg: dict):
        self.telemetry_interval = float(cfg.get("telemetry_interval_s", self.telemetry_interval))
        wanted = {p["id"]: p for p in cfg.get("printers", [])}
        for pid in list(self.workers):
            if pid not in wanted:
                await self.workers.pop(pid).stop()
        for pid, pcfg in wanted.items():
            w = self.workers.get(pid)
            if w is not None:
                new = PrinterWorker(self, pcfg)
                if new.fingerprint_hash() == w.fingerprint_hash():
                    continue
                await w.stop()
            w = PrinterWorker(self, pcfg)
            self.workers[pid] = w
            w.start()
        self.cameras = {c["id"]: c for c in cfg.get("cameras", [])}
        for cid in list(self.camera_tasks):
            if cid not in self.cameras:
                self.camera_tasks.pop(cid).cancel()
        for cid, cam in self.cameras.items():
            if cid not in self.camera_tasks and cam.get("enabled"):
                self.camera_tasks[cid] = asyncio.create_task(self.camera_loop(cid))
        log.info("configuração aplicada: %d impressora(s), %d câmera(s)", len(self.workers), len(self.cameras))

    async def send_capabilities(self, worker: PrinterWorker, validation: dict | None = None):
        caps = {k: v.as_dict() for k, v in worker.adapter.capabilities().items()}
        await self.enqueue("event", {"type": "capabilities", "printer_id": worker.id, "capabilities": caps,
                                     **({"validation": validation} if validation else {})})

    def adapter_event(self, printer_id: str, kind: str, message: str, data: dict):
        log.info("[%s] %s: %s", printer_id[:8], kind, message)
        payload = {"type": "event", "printer_id": printer_id, "kind": kind, "message": message, "data": data, "ts": now_iso()}
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None  # chamado de uma thread do adaptador (ex.: cliente MQTT)
        if running is not None:
            running.create_task(self.enqueue("event", payload))
        elif self._loop is not None and not self._loop.is_closed():
            asyncio.run_coroutine_threadsafe(self.enqueue("event", payload), self._loop)

    def store_fingerprint(self, printer_id: str, fp: str):
        pins = dict(self.local.get("fingerprints", {}))
        pins[printer_id] = fp
        self.local.set("fingerprints", pins)

    async def handle_command(self, msg: dict):
        rid, pid, action, params = msg.get("request_id"), msg.get("printer_id"), msg.get("action"), msg.get("params") or {}
        w = self.workers.get(pid)
        result: dict
        if w is None or w.adapter is None or not w.connected:
            result = {"ok": False, "error": "Impressora não conectada ao gateway."}
        else:
            async with w.lock:
                try:
                    if action in ACTIONS:
                        res = await getattr(w.adapter, ACTIONS[action])()
                    elif action in ("light_on", "light_off"):
                        res = await w.adapter.set_light(action == "light_on")
                    elif action == "refresh_status":
                        res = {"ok": True, "status": await w.adapter.get_status()}
                    elif action == "start_print":
                        res = await self.start_print(w, params)
                    else:
                        raise NotSupported(f"Ação desconhecida: {action}")
                    result = {"ok": True, **res}
                    if res.get("verified"):
                        await self.send_capabilities(w)
                except (AdapterError, NotSupported) as exc:
                    result = {"ok": False, "error": str(exc)}
            status = await w.adapter.get_status()
            await w.publish(status)
        self.adapter_event(pid or "-", "command", f"{action}: {'ok' if result.get('ok') else result.get('error')}", {})
        await self.send({"type": "command_result", "request_id": rid, "command_id": msg.get("command_id"), **result})

    async def start_print(self, w: PrinterWorker, params: dict) -> dict:
        url, expected = params.get("file_url"), params.get("sha256")
        if not url or not expected:
            raise AdapterError("Parâmetros de arquivo ausentes.")
        name = re.sub(r"[^A-Za-z0-9._-]", "_", params.get("filename") or "job")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, name)
            h = hashlib.sha256()
            async with httpx.AsyncClient(timeout=120) as c:
                async with c.stream("GET", url) as r:
                    if r.status_code != 200:
                        raise AdapterError(f"Falha ao baixar o arquivo da nuvem (HTTP {r.status_code}).")
                    with open(path, "wb") as fh:
                        async for chunk in r.aiter_bytes():
                            h.update(chunk)
                            fh.write(chunk)
            if h.hexdigest() != expected:
                raise AdapterError("Arquivo corrompido no download (SHA-256 não confere).")
            md5 = hashlib.md5(open(path, "rb").read(), usedforsecurity=False).hexdigest()
            self.adapter_event(w.id, "upload", f"Enviando {name} para a impressora", {})
            await w.adapter.upload_file(path, name)
        res = await w.adapter.start_print(name, dict(params, md5=md5))
        return {"uploaded": name, **res}

    async def handle_validate(self, msg: dict):
        w = self.workers.get(msg.get("printer_id"))
        if w is None or w.adapter is None:
            await self.send({"type": "validation_result", "request_id": msg.get("request_id"), "ok": False,
                             "checks": [{"name": "gateway", "ok": False, "detail": "Impressora não configurada neste gateway."}]})
            return
        async with w.lock:
            rep = await w.adapter.validate()
        caps = {k: v.as_dict() for k, v in w.adapter.capabilities().items()}
        await self.send({"type": "validation_result", "request_id": msg.get("request_id"), **rep.as_dict(), "capabilities": caps})

    async def capture(self, cam: dict) -> bytes:
        w = self.workers.get(cam.get("printer_id"))
        if w is None or w.adapter is None or not w.connected:
            raise AdapterError("Impressora da câmera não conectada.")
        return await asyncio.wait_for(w.adapter.get_camera_stream(), 25)

    async def handle_snapshot(self, msg: dict):
        cam = self.cameras.get(msg.get("camera_id")) or {"id": msg.get("camera_id"), "printer_id": msg.get("printer_id")}
        try:
            jpeg = await self.capture(cam)
            await self.send({"type": "snapshot_result", "request_id": msg.get("request_id"), "camera_id": cam["id"],
                             "printer_id": cam.get("printer_id"), "jpeg_b64": base64.b64encode(jpeg).decode()})
        except (AdapterError, NotSupported, asyncio.TimeoutError) as exc:
            await self.send({"type": "snapshot_result", "request_id": msg.get("request_id"), "camera_id": cam["id"],
                             "printer_id": cam.get("printer_id"), "error": str(exc) or "tempo esgotado"})

    async def camera_loop(self, camera_id: str):
        """Snapshots periódicos enquanto a impressora imprime (monitoramento e IA)."""
        while True:
            cam = self.cameras.get(camera_id)
            if cam is None:
                return
            interval = max(int(cam.get("interval_s", 60)), 10)
            w = self.workers.get(cam.get("printer_id"))
            printing = bool(w and w.last_sent and w.last_sent.get("state") in ("printing", "preparing"))
            if printing and self.cloud_connected:
                try:
                    jpeg = await self.capture(cam)
                    await self.send({"type": "snapshot", "camera_id": camera_id, "printer_id": cam.get("printer_id"),
                                     "jpeg_b64": base64.b64encode(jpeg).decode()})
                except Exception as exc:
                    await self.send({"type": "snapshot", "camera_id": camera_id, "printer_id": cam.get("printer_id"),
                                     "error": str(exc)[:200]})
            await asyncio.sleep(interval)

    async def handle_update(self, msg: dict):
        try:
            res = await asyncio.to_thread(updater.download_and_install, msg["version"], msg["url"], msg["sha256"], msg["signature"])
            await self.send({"type": "update_result", "request_id": msg.get("request_id"), **res})
            self.restart_requested = True
            self.stop()  # systemd reinicia o serviço com a nova versão
        except (updater.UpdateError, KeyError, httpx.HTTPError) as exc:
            await self.send({"type": "update_result", "request_id": msg.get("request_id"), "ok": False, "error": str(exc)})

    # ------------------------------------------------------------------ métricas do host
    async def metrics_loop(self):
        while True:
            await asyncio.sleep(60)
            await self.send({"type": "metrics", "metrics": host_metrics(self)})


def host_metrics(agent: Agent | None = None) -> dict:
    m: dict = {"uptime_s": int(time.time() - agent.started) if agent else None}
    try:
        m["load"] = os.getloadavg()[0]
    except OSError:
        pass
    try:
        with open("/sys/class/thermal/thermal_zone0/temp") as fh:
            m["cpu_temp"] = int(fh.read().strip()) / 1000
    except OSError:
        pass
    try:
        st = os.statvfs("/")
        m["disk_free_gb"] = round(st.f_bavail * st.f_frsize / 1e9, 2)
    except OSError:
        pass
    try:
        with open("/proc/meminfo") as fh:
            info = dict(line.split(":", 1) for line in fh)
        m["mem_available_mb"] = int(info["MemAvailable"].split()[0]) // 1024
    except (OSError, KeyError):
        pass
    if agent:
        m["buffered_messages"] = agent.outbox.count()
        m["printers_connected"] = sum(1 for w in agent.workers.values() if w.connected)
    return m


def enroll(cloud_url: str, code: str, local: LocalConfig) -> dict:
    r = httpx.post(f"{cloud_url.rstrip('/')}/api/gateways/enroll", json={
        "code": code, "hostname": socket.gethostname(), "version": __version__,
        "platform": f"{platform.system()} {platform.machine()}"}, timeout=20)
    if r.status_code != 200:
        raise SystemExit(f"Pareamento recusado: {r.json().get('detail', r.text)}")
    data = r.json()
    local.data.update({"cloud_url": cloud_url.rstrip("/"), "gateway_id": data["gateway_id"], "token": data["token"]})
    local.save()
    return data
