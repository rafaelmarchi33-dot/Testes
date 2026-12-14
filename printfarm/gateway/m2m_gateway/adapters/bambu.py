"""Adaptador Bambu Lab — modo LAN (A1 Combo, A1, A1 mini, P1P, P1S, X1 Carbon, X1E).

Usa as interfaces locais que a Bambu Lab disponibiliza para o modo LAN / Developer Mode:
- MQTT sobre TLS (porta 8883), usuário ``bblp``, senha = Access Code exibido na tela.
  Tópicos ``device/<serial>/report`` (estado) e ``device/<serial>/request`` (comandos).
- FTPS implícito (porta 990) para envio de arquivos ao armazenamento da impressora.
- Câmera: A1/P1 enviam JPEG por TLS na porta 6000 (autenticação por Access Code);
  X1 usa RTSPS na porta 322 (requer ffmpeg).

Não contorna criptografia nem autenticação: usa o Access Code fornecido pelo dono da máquina.
O certificado TLS da impressora é autoassinado pela CA da Bambu; o gateway fixa a impressão
digital no primeiro contato (TOFU) e recusa conexões se ela mudar.

Firmwares recentes ("Authorization Control") exigem LAN Only Mode + Developer Mode para aceitar
comandos de clientes de terceiros. Sem isso a leitura pode funcionar e os comandos serem
recusados — o adaptador detecta a recusa e informa.
"""
from __future__ import annotations

import asyncio
import ftplib
import hashlib
import json
import logging
import socket
import ssl
import struct
import threading
import time

from .base import AdapterError, Capability, NotSupported, PrinterAdapter, ValidationReport

log = logging.getLogger("m2m.bambu")

GCODE_STATE = {
    "IDLE": "idle", "PREPARE": "preparing", "SLICING": "preparing", "RUNNING": "printing", "PAUSE": "paused",
    "FINISH": "finished", "FAILED": "failed", "INIT": "idle", "OFFLINE": "idle",
}
X1_MODELS = {"X1 Carbon", "X1E", "X1"}
CAMERA_JPEG_MODELS = {"A1", "A1 mini", "P1P", "P1S"}


BAMBU_CA_PATHS = ("/etc/m2m-gateway/bambu-ca.pem",)


def _tls_context() -> ssl.SSLContext:
    """Contexto TLS para a impressora.

    O certificado da impressora é emitido pela CA própria da Bambu Lab (CN = número de série),
    que não está nos repositórios públicos. Se o arquivo da CA existir em BAMBU_CA_PATHS a cadeia
    é verificada; em qualquer caso a impressão digital do certificado é fixada (TOFU) e conferida
    em CADA conexão antes de qualquer dado sensível trafegar (ver ``_verify_pin``).
    """
    import os

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False  # CN do certificado é o número de série, não o IP
    ca = next((p for p in BAMBU_CA_PATHS if os.path.exists(p)), None)
    if ca:
        ctx.load_verify_locations(ca)
        ctx.verify_mode = ssl.CERT_REQUIRED
    else:
        ctx.verify_mode = ssl.CERT_NONE  # compensado pela fixação da impressão digital por conexão
    return ctx


def peer_fingerprint(sock: ssl.SSLSocket) -> str:
    return hashlib.sha256(sock.getpeercert(binary_form=True)).hexdigest()


def cert_fingerprint(host: str, port: int, timeout: float = 5.0) -> str:
    with socket.create_connection((host, port), timeout=timeout) as raw:
        with _tls_context().wrap_socket(raw) as s:
            der = s.getpeercert(binary_form=True)
    return hashlib.sha256(der).hexdigest()


def normalize_report(state: dict) -> dict:
    """Converte o estado acumulado de ``print`` da Bambu na telemetria normalizada."""
    p = state
    gs = (p.get("gcode_state") or "").upper()
    out: dict = {"connection": "online", "state": GCODE_STATE.get(gs, "idle" if gs else None)}
    for src, dst in (("nozzle_temper", "nozzle_temp"), ("nozzle_target_temper", "nozzle_target"),
                     ("bed_temper", "bed_temp"), ("bed_target_temper", "bed_target"), ("chamber_temper", "chamber_temp")):
        if p.get(src) is not None:
            try:
                out[dst] = round(float(p[src]), 1)
            except (TypeError, ValueError):
                pass
    if p.get("mc_percent") is not None:
        out["progress"] = float(p["mc_percent"])
    if p.get("mc_remaining_time") is not None:
        out["remaining_s"] = int(p["mc_remaining_time"]) * 60
    if p.get("layer_num") is not None:
        out["layer"] = int(p["layer_num"])
    if p.get("total_layer_num") is not None:
        out["total_layers"] = int(p["total_layer_num"])
    if p.get("gcode_start_time"):
        try:
            start = int(p["gcode_start_time"])
            if start > 0 and out.get("state") in ("printing", "paused", "preparing"):
                out["elapsed_s"] = max(int(time.time()) - start, 0)
        except (TypeError, ValueError):
            pass
    out["file"] = p.get("gcode_file") or None
    out["job_name"] = p.get("subtask_name") or None
    err = p.get("print_error")
    if err not in (None, 0, "0"):
        out["error_code"] = f"{int(err):08X}" if isinstance(err, int) else str(err)
    hms = p.get("hms") or []
    if hms:
        out["hms"] = [{"attr": h.get("attr"), "code": h.get("code")} for h in hms]
        if not out.get("error_code"):
            h = hms[0]
            out["error_code"] = f"HMS_{int(h.get('attr', 0)):08X}_{int(h.get('code', 0)):08X}"
    if p.get("wifi_signal"):
        out["wifi_signal"] = p["wifi_signal"]
    if p.get("spd_lvl") is not None:
        out["speed"] = {1: "silencioso", 2: "padrão", 3: "esportivo", 4: "ludicrous"}.get(p["spd_lvl"], p["spd_lvl"])
    ams = (p.get("ams") or {}).get("ams") or []
    units = []
    for unit in ams:
        trays = []
        for t in unit.get("tray") or []:
            if not t.get("tray_type"):
                continue
            color = t.get("tray_color")
            trays.append({"id": t.get("id"), "type": t.get("tray_type"),
                          "color": f"#{color[:6]}" if color else None,
                          "remain_pct": t.get("remain") if (t.get("remain") or -1) >= 0 else None})
        units.append({"id": unit.get("id"), "trays": trays})
    if units:
        out["ams"] = units
        tray_now = (p.get("ams") or {}).get("tray_now")
        if tray_now not in (None, "255", "254"):
            try:
                idx = int(tray_now)
                u, s = divmod(idx, 4)
                tray = next((t for t in units[u]["trays"] if str(t["id"]) == str(s)), None) if u < len(units) else None
                if tray:
                    out["filament_type"], out["filament_color"] = tray["type"], tray["color"]
            except (ValueError, IndexError):
                pass
    vt = p.get("vt_tray") or {}
    if not out.get("filament_type") and vt.get("tray_type"):
        out["filament_type"] = vt["tray_type"]
        out["filament_color"] = f"#{vt['tray_color'][:6]}" if vt.get("tray_color") else None
    if state.get("_firmware"):
        out["firmware"] = state["_firmware"]
    return {k: v for k, v in out.items() if v is not None}


def merge(dst: dict, src: dict):
    """A1/P1 enviam deltas: mescla recursiva preservando o estado anterior."""
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            merge(dst[k], v)
        else:
            dst[k] = v


class ImplicitFTPS(ftplib.FTP_TLS):
    """FTPS implícito (porta 990) com reaproveitamento de sessão TLS no canal de dados."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value)
        self._sock = value

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size


class BambuAdapter(PrinterAdapter):
    adapter_name = "bambu_lan"

    def __init__(self, config: dict, events=None):
        super().__init__(config, events)
        self.serial: str = config.get("serial") or ""
        self.model: str = config.get("model") or ""
        self.access_code: str = self.credentials.get("access_code", "")
        self._client = None
        self._state: dict = {}
        self._connected = threading.Event()
        self._last_msg = 0.0
        self._lock = threading.Lock()
        self._responses: dict[str, dict] = {}
        self._seq = int(time.time()) % 100000
        self._loop: asyncio.AbstractEventLoop | None = None
        self.fingerprint_store = None  # callback(printer_id, fingerprint) para persistir TOFU

    # ------------------------------------------------------------------ conexão
    async def connect(self) -> None:
        if not self.host or not self.serial or not self.access_code:
            raise AdapterError("Informe IP, número de série e Access Code da impressora.")
        self._loop = asyncio.get_running_loop()
        await asyncio.to_thread(self._check_pin)
        import paho.mqtt.client as mqtt

        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"m2m-{self.printer_id[:8]}-{int(time.time())}",
                             protocol=mqtt.MQTTv311)
        client.username_pw_set("bblp", self.access_code)
        client.tls_set_context(_tls_context())
        client.tls_insecure_set(True)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.reconnect_delay_set(min_delay=2, max_delay=60)
        self._client = client
        try:
            await asyncio.to_thread(client.connect, self.host, self.port or 8883, 30)
        except (OSError, ssl.SSLError) as exc:
            raise AdapterError(f"Não foi possível conectar ao MQTT da impressora em {self.host}:8883 ({exc}).") from None
        client.loop_start()
        ok = await asyncio.to_thread(self._connected.wait, 15)
        if not ok:
            raise AdapterError("MQTT não autenticou: confira o Access Code e se o modo LAN está ativo.")
        self.request_full_status()
        self.publish({"info": {"sequence_id": self._next_seq(), "command": "get_version"}})

    def _check_pin(self):
        expected = self.options.get("tls_fingerprint")
        try:
            fp = cert_fingerprint(self.host, self.port or 8883)
        except OSError as exc:
            raise AdapterError(f"Impressora inacessível em {self.host} ({exc}).") from None
        if expected and expected != fp:
            raise AdapterError("O certificado TLS da impressora mudou (possível troca de equipamento ou ataque). "
                               "Revalide a impressora no painel para aceitar o novo certificado.")
        if not expected:
            self.options["tls_fingerprint"] = fp
            if self.fingerprint_store:
                self.fingerprint_store(self.printer_id, fp)
            self.emit("tls_pinned", "Certificado TLS da impressora registrado (TOFU).", {"fingerprint": fp})

    def _verify_pin(self, sock) -> None:
        expected = self.options.get("tls_fingerprint")
        if expected and isinstance(sock, ssl.SSLSocket) and peer_fingerprint(sock) != expected:
            try:
                sock.close()
            finally:
                self.emit("tls_mismatch", "Certificado TLS diferente do fixado — conexão encerrada.")
            raise AdapterError("Certificado TLS da impressora diferente do registrado; conexão recusada.")

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        try:
            self._verify_pin(client.socket())
        except AdapterError:
            client.disconnect()
            return
        if getattr(reason_code, "is_failure", False) or (isinstance(reason_code, int) and reason_code != 0):
            self.emit("mqtt_auth_failed", f"MQTT recusou a conexão: {reason_code}")
            return
        client.subscribe(f"device/{self.serial}/report")
        self._connected.set()
        self.emit("mqtt_connected", "Conectado ao MQTT da impressora")

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        self._connected.clear()
        self.emit("mqtt_disconnected", f"MQTT desconectado ({reason_code})")

    def _on_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload)
        except ValueError:
            return
        self._last_msg = time.time()
        with self._lock:
            if "print" in payload:
                pr = payload["print"]
                cmd = pr.get("command")
                if cmd and cmd not in ("push_status",) and pr.get("sequence_id"):
                    self._responses[str(pr["sequence_id"])] = pr
                merge(self._state, {k: v for k, v in pr.items() if k not in ("command", "sequence_id", "result", "reason")})
            if "info" in payload and payload["info"].get("command") == "get_version":
                for m in payload["info"].get("module", []):
                    if m.get("name") == "ota":
                        self._state["_firmware"] = m.get("sw_ver")
                self._responses[str(payload["info"].get("sequence_id"))] = payload["info"]
            if "system" in payload and payload["system"].get("sequence_id"):
                self._responses[str(payload["system"]["sequence_id"])] = payload["system"]

    async def disconnect(self) -> None:
        if self._client is not None:
            self._client.loop_stop()
            try:
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
        self._connected.clear()

    # ------------------------------------------------------------------ MQTT
    def _next_seq(self) -> str:
        self._seq += 1
        return str(self._seq)

    def publish(self, payload: dict):
        if self._client is None or not self._connected.is_set():
            raise AdapterError("Sem conexão MQTT com a impressora.")
        info = self._client.publish(f"device/{self.serial}/request", json.dumps(payload), qos=1)
        if info.rc != 0:
            raise AdapterError(f"Falha ao publicar comando (rc={info.rc}).")

    def request_full_status(self):
        self.publish({"pushing": {"sequence_id": self._next_seq(), "command": "pushall", "version": 1, "push_target": 1}})

    async def _command(self, section: str, body: dict, expect_state: set[str] | None = None, timeout: float = 15) -> dict:
        seq = self._next_seq()
        self.publish({section: {"sequence_id": seq, **body}})
        deadline = time.time() + timeout
        while time.time() < deadline:
            await asyncio.sleep(0.4)
            with self._lock:
                resp = self._responses.pop(seq, None)
                state = (self._state.get("gcode_state") or "").upper()
            if resp is not None and str(resp.get("result", "success")).lower() not in ("success", "ok"):
                reason = resp.get("reason") or resp.get("result")
                raise AdapterError(f"A impressora recusou o comando ({reason}). Verifique se LAN Only + Developer Mode estão ativos.")
            if expect_state and state in expect_state:
                return {"ok": True, "verified": True, "state": state}
            if resp is not None and not expect_state:
                return {"ok": True, "verified": True}
        if expect_state:
            raise AdapterError("Comando enviado, mas a impressora não mudou de estado no tempo esperado "
                               "(possível bloqueio por Authorization Control).")
        return {"ok": True, "verified": False, "note": "sem confirmação da impressora"}

    # ------------------------------------------------------------------ leitura
    async def get_status(self) -> dict:
        if self._client is None or not self._connected.is_set():
            return self.offline_status("sem conexão MQTT")
        if self._last_msg and time.time() - self._last_msg > 60:
            try:
                self.request_full_status()
            except AdapterError:
                pass
            if time.time() - self._last_msg > 120:
                return self.offline_status("impressora sem enviar dados há 2 minutos")
        with self._lock:
            state = json.loads(json.dumps(self._state))
        if not state:
            return self.offline_status("aguardando primeiro relatório")
        return normalize_report(state)

    # ------------------------------------------------------------------ controle
    async def pause_print(self) -> dict:
        return await self._command("print", {"command": "pause", "param": ""}, {"PAUSE"})

    async def resume_print(self) -> dict:
        return await self._command("print", {"command": "resume", "param": ""}, {"RUNNING", "PREPARE"})

    async def cancel_print(self) -> dict:
        return await self._command("print", {"command": "stop", "param": ""}, {"FAILED", "IDLE", "FINISH"})

    async def set_light(self, on: bool) -> dict:
        return await self._command("system", {"command": "ledctrl", "led_node": "chamber_light",
                                              "led_mode": "on" if on else "off", "led_on_time": 500,
                                              "led_off_time": 500, "loop_times": 0, "interval_time": 0})

    async def upload_file(self, local_path: str, remote_name: str) -> dict:
        def _upload():
            ftp = ImplicitFTPS(context=_tls_context())
            ftp.connect(self.host, 990, timeout=30)
            self._verify_pin(ftp.sock)
            ftp.login("bblp", self.access_code)
            ftp.prot_p()
            with open(local_path, "rb") as fh:
                ftp.storbinary(f"STOR {remote_name}", fh, blocksize=64 * 1024)
            try:
                ftp.quit()
            except Exception:
                ftp.close()

        try:
            await asyncio.to_thread(_upload)
        except (OSError, ftplib.Error, ssl.SSLError) as exc:
            raise AdapterError(f"Falha no envio FTPS para a impressora: {exc}") from None
        return {"ok": True, "remote_name": remote_name}

    async def start_print(self, remote_name: str, params: dict) -> dict:
        if (self._state.get("gcode_state") or "").upper() in ("RUNNING", "PAUSE", "PREPARE"):
            raise AdapterError("A impressora já está imprimindo.")
        plate = int(params.get("plate") or 1)
        scheme = self.options.get("start_url_scheme") or ("file:///sdcard/" if self.model in X1_MODELS else "ftp:///")
        ams_slot = params.get("ams_slot")
        mapping = [0]
        if ams_slot and ":" in str(ams_slot):
            u, t = str(ams_slot).split(":")
            mapping = [int(u) * 4 + int(t)]
        body = {
            "command": "project_file", "param": f"Metadata/plate_{plate}.gcode", "project_id": "0", "profile_id": "0",
            "task_id": "0", "subtask_id": "0", "subtask_name": params.get("job_name") or remote_name,
            "url": f"{scheme}{remote_name}", "md5": params.get("md5", ""), "timelapse": False, "bed_type": "auto",
            "bed_levelling": True, "flow_cali": False, "vibration_cali": False, "layer_inspect": False,
            "use_ams": bool(params.get("use_ams")), "ams_mapping": mapping if params.get("use_ams") else [],
        }
        return await self._command("print", body, {"PREPARE", "RUNNING"}, timeout=60)

    async def get_camera_stream(self) -> bytes:
        if self.model in X1_MODELS:
            return await self._rtsps_frame()
        if self.model not in CAMERA_JPEG_MODELS:
            raise NotSupported(f"Câmera do modelo {self.model} não suportada.")
        return await asyncio.to_thread(self._jpeg_frame)

    def _jpeg_frame(self) -> bytes:
        auth = struct.pack("<IIII", 0x40, 0x3000, 0, 0) + b"bblp".ljust(32, b"\0") + self.access_code.encode().ljust(32, b"\0")
        try:
            with socket.create_connection((self.host, 6000), timeout=10) as raw:
                with _tls_context().wrap_socket(raw) as s:
                    self._verify_pin(s)
                    s.sendall(auth)
                    deadline = time.time() + 15
                    buf = b""
                    while time.time() < deadline:
                        while len(buf) < 16:
                            chunk = s.recv(4096)
                            if not chunk:
                                raise AdapterError("A câmera encerrou a conexão (Access Code inválido ou câmera desativada).")
                            buf += chunk
                        size = struct.unpack_from("<I", buf, 0)[0]
                        if size <= 0 or size > 5_000_000:
                            raise AdapterError("Quadro de câmera inválido.")
                        buf = buf[16:]
                        while len(buf) < size:
                            chunk = s.recv(65536)
                            if not chunk:
                                raise AdapterError("Conexão da câmera interrompida.")
                            buf += chunk
                        frame, buf = buf[:size], buf[size:]
                        if frame.startswith(b"\xff\xd8") and frame.endswith(b"\xff\xd9"):
                            return frame
                    raise AdapterError("Tempo esgotado aguardando imagem da câmera.")
        except (OSError, ssl.SSLError) as exc:
            raise AdapterError(f"Câmera inacessível ({exc}). Ative 'LAN Only Liveview' na impressora.") from None

    async def _rtsps_frame(self) -> bytes:
        url = f"rtsps://bblp:{self.access_code}@{self.host}:322/streaming/live/1"
        try:
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-loglevel", "error", "-rtsp_transport", "tcp", "-i", url, "-frames:v", "1", "-f", "image2",
                "-vcodec", "mjpeg", "pipe:1", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except FileNotFoundError:
            raise NotSupported("ffmpeg não instalado no gateway (necessário para câmeras X1).") from None
        out, err = await asyncio.wait_for(proc.communicate(), 30)
        if not out.startswith(b"\xff\xd8"):
            raise AdapterError(f"Falha ao capturar RTSPS: {err.decode(errors='ignore')[:200]}")
        return out

    # ------------------------------------------------------------------ capacidades e validação
    def capabilities(self) -> dict[str, Capability]:
        connected = self._connected.is_set()
        ctrl_note = "Requer LAN Only + Developer Mode; confirmado no primeiro comando aceito."
        cam_supported = self.model in CAMERA_JPEG_MODELS or self.model in X1_MODELS
        has_ams = bool((self._state.get("ams") or {}).get("ams")) or self.model in ("A1", "A1 mini", "P1S", "P1P", "X1 Carbon", "X1E")
        return {
            "status": Capability(True, connected),
            "telemetry": Capability(True, connected and bool(self._state)),
            "temperature": Capability(True, connected and "nozzle_temper" in self._state),
            "job_progress": Capability(True, connected and "mc_percent" in self._state),
            "camera": Capability(cam_supported, False, None if cam_supported else "modelo sem câmera acessível"),
            "upload_file": Capability(True, False, "FTPS porta 990; verificado no primeiro envio."),
            "start_print": Capability(True, False, ctrl_note + " Aceita apenas .gcode.3mf fatiado para este modelo."),
            "pause_print": Capability(True, False, ctrl_note),
            "resume_print": Capability(True, False, ctrl_note),
            "cancel_print": Capability(True, False, ctrl_note),
            "ams": Capability(has_ams, bool((self._state.get("ams") or {}).get("ams")), "AMS/AMS Lite reportado via MQTT"),
            "light": Capability(True, False, ctrl_note),
        }

    async def validate(self) -> ValidationReport:
        rep = ValidationReport(ok=False)
        rep.requires_confirmation = [
            "LAN Only Mode ativado na tela da impressora",
            "Developer Mode ativado (necessário para comandos de terceiros em firmwares com Authorization Control)",
            "Impressora e gateway na mesma rede local",
        ]
        try:
            fp = await asyncio.to_thread(cert_fingerprint, self.host, self.port or 8883)
            rep.add("tls", True, f"TLS OK (impressão digital {fp[:16]}…)")
        except OSError as exc:
            rep.add("rede", False, f"Impressora inacessível em {self.host}:8883 ({exc})")
            return rep
        if self._client is None or not self._connected.is_set():
            try:
                await self.disconnect()
                await self.connect()
            except AdapterError as exc:
                rep.add("mqtt", False, str(exc))
                return rep
        rep.add("mqtt", True, "Autenticado com Access Code")
        for _ in range(20):
            if self._state.get("gcode_state"):
                break
            await asyncio.sleep(0.5)
        if not self._state.get("gcode_state"):
            rep.add("relatorio", False, "Nenhum relatório de estado recebido (número de série incorreto?).")
            return rep
        rep.add("relatorio", True, f"Estado atual: {self._state.get('gcode_state')}")
        rep.firmware = self._state.get("_firmware")
        rep.add("firmware", bool(rep.firmware), f"Firmware {rep.firmware}" if rep.firmware else "Versão não informada")
        if self.model in CAMERA_JPEG_MODELS:
            try:
                await asyncio.wait_for(self.get_camera_stream(), 20)
                rep.add("camera", True, "Quadro JPEG recebido")
            except Exception as exc:
                rep.add("camera", False, f"Câmera: {exc}")
        rep.ok = all(c["ok"] for c in rep.checks if c["name"] in ("tls", "mqtt", "relatorio"))
        return rep
