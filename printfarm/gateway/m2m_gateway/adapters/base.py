"""Interface padronizada PrinterAdapter.

Cada adaptador declara as capacidades que REALMENTE suporta para o equipamento e entrega
telemetria normalizada. Nada de status presumido: se não há comunicação, ``connection`` é
"offline".

Telemetria normalizada (todas as chaves opcionais exceto ``connection``):
    connection: "online" | "offline"
    state: "idle" | "preparing" | "printing" | "paused" | "finished" | "failed" | "error"
    nozzle_temp, nozzle_target, bed_temp, bed_target, chamber_temp: float (°C)
    progress: 0-100, elapsed_s, remaining_s, layer, total_layers
    file, job_name, error_code, error_message
    filament_type, filament_color, ams: [{id, trays: [{id, type, color, remain_pct}]}]
    wifi_signal, speed, firmware
"""
from __future__ import annotations

import abc
from dataclasses import dataclass, field

CAPABILITIES = [
    "status", "telemetry", "temperature", "job_progress", "camera", "upload_file",
    "start_print", "pause_print", "resume_print", "cancel_print", "ams", "light",
]


class AdapterError(Exception):
    """Erro com mensagem legível para o usuário."""


class NotSupported(AdapterError):
    pass


@dataclass
class Capability:
    supported: bool
    verified: bool = False
    note: str | None = None

    def as_dict(self) -> dict:
        return {"supported": self.supported, "verified": self.verified, "note": self.note}


@dataclass
class ValidationReport:
    ok: bool
    checks: list[dict] = field(default_factory=list)
    firmware: str | None = None
    model_detected: str | None = None
    requires_confirmation: list[str] = field(default_factory=list)

    def add(self, name: str, ok: bool, detail: str = ""):
        self.checks.append({"name": name, "ok": ok, "detail": detail})

    def as_dict(self) -> dict:
        return {"ok": self.ok, "checks": self.checks, "firmware": self.firmware,
                "model_detected": self.model_detected, "requires_confirmation": self.requires_confirmation}


class PrinterAdapter(abc.ABC):
    """Contrato comum a todas as marcas."""

    adapter_name = "base"

    def __init__(self, config: dict, events=None):
        self.config = config
        self.printer_id: str = config["id"]
        self.host: str | None = config.get("host")
        self.port: int | None = config.get("port")
        self.credentials: dict = config.get("credentials") or {}
        self.options: dict = config.get("options") or {}
        self.events = events  # callback(kind, message, data) para logs/eventos

    def emit(self, kind: str, message: str, data: dict | None = None):
        if self.events:
            self.events(self.printer_id, kind, message, data or {})

    # ciclo de vida
    @abc.abstractmethod
    async def connect(self) -> None: ...

    @abc.abstractmethod
    async def disconnect(self) -> None: ...

    # leitura
    @abc.abstractmethod
    async def get_status(self) -> dict:
        """Telemetria normalizada completa (ver docstring do módulo)."""

    async def get_telemetry(self) -> dict:
        return await self.get_status()

    async def get_temperature(self) -> dict:
        st = await self.get_status()
        return {k: st.get(k) for k in ("nozzle_temp", "nozzle_target", "bed_temp", "bed_target", "chamber_temp")}

    async def get_job_progress(self) -> dict:
        st = await self.get_status()
        return {k: st.get(k) for k in ("state", "progress", "elapsed_s", "remaining_s", "layer", "total_layers", "file")}

    async def get_camera_stream(self) -> bytes:
        """Retorna um quadro JPEG atual (a nuvem monta a visualização ao vivo por quadros)."""
        raise NotSupported("Câmera não disponível por API autorizada para este equipamento.")

    # controle
    async def upload_file(self, local_path: str, remote_name: str) -> dict:
        raise NotSupported("Envio de arquivo não suportado por este adaptador.")

    async def start_print(self, remote_name: str, params: dict) -> dict:
        raise NotSupported("Início remoto não suportado por este adaptador.")

    async def pause_print(self) -> dict:
        raise NotSupported("Pausa remota não suportada por este adaptador.")

    async def resume_print(self) -> dict:
        raise NotSupported("Retomada remota não suportada por este adaptador.")

    async def cancel_print(self) -> dict:
        raise NotSupported("Cancelamento remoto não suportado por este adaptador.")

    async def set_light(self, on: bool) -> dict:
        raise NotSupported("Controle de luz não suportado.")

    # metadados
    @abc.abstractmethod
    def capabilities(self) -> dict[str, Capability]: ...

    @abc.abstractmethod
    async def validate(self) -> ValidationReport: ...

    def offline_status(self, reason: str) -> dict:
        return {"connection": "offline", "error_message": reason}
