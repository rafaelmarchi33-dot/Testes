"""Adaptador Klipper/Moonraker (API HTTP documentada: https://moonraker.readthedocs.io).

Atende Voron, Creality K1/K2 (com root/Klipper), Elegoo Neptune 4, Anycubic Kobra com Klipper etc.
"""
from __future__ import annotations

import os

import httpx

from .base import AdapterError, Capability, NotSupported, PrinterAdapter, ValidationReport

STATE = {"standby": "idle", "printing": "printing", "paused": "paused", "complete": "finished",
         "cancelled": "idle", "error": "error"}


class MoonrakerAdapter(PrinterAdapter):
    adapter_name = "moonraker"

    def __init__(self, config: dict, events=None):
        super().__init__(config, events)
        port = self.port or 7125
        scheme = "https" if self.options.get("https") else "http"
        self.base = f"{scheme}://{self.host}:{port}"
        headers = {"X-Api-Key": self.credentials["api_key"]} if self.credentials.get("api_key") else {}
        self.client = httpx.AsyncClient(base_url=self.base, headers=headers, timeout=15)
        self._webcam: str | None = None
        self._online = False

    async def connect(self) -> None:
        try:
            r = await self.client.get("/server/info")
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise AdapterError(f"Moonraker inacessível em {self.base} ({exc}).") from None
        self._online = True
        try:
            cams = (await self.client.get("/server/webcams/list")).json()["result"]["webcams"]
            if cams:
                snap = cams[0].get("snapshot_url") or ""
                self._webcam = snap if snap.startswith("http") else f"http://{self.host}{snap}"
        except (httpx.HTTPError, KeyError, ValueError):
            self._webcam = None

    async def disconnect(self) -> None:
        await self.client.aclose()

    async def _post(self, path: str, **kw) -> dict:
        try:
            r = await self.client.post(path, **kw)
        except httpx.HTTPError as exc:
            raise AdapterError(f"Falha de comunicação com Moonraker: {exc}") from None
        if r.status_code >= 400:
            raise AdapterError(f"Moonraker recusou ({r.status_code}): {r.text[:200]}")
        return r.json() if r.content else {}

    async def get_status(self) -> dict:
        try:
            r = await self.client.get("/printer/objects/query", params={
                "print_stats": "", "extruder": "", "heater_bed": "", "virtual_sdcard": "", "display_status": "", "webhooks": ""})
            r.raise_for_status()
            st = r.json()["result"]["status"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            self._online = False
            return self.offline_status(f"Moonraker sem resposta ({exc})")
        self._online = True
        ps, ex, bed = st.get("print_stats", {}), st.get("extruder", {}), st.get("heater_bed", {})
        hooks = st.get("webhooks", {})
        progress = (st.get("display_status", {}).get("progress") or st.get("virtual_sdcard", {}).get("progress") or 0) * 100
        state = STATE.get(ps.get("state", ""), "idle")
        if hooks.get("state") in ("shutdown", "error"):
            state = "error"
        out = {"connection": "online", "state": state, "nozzle_temp": ex.get("temperature"), "nozzle_target": ex.get("target"),
               "bed_temp": bed.get("temperature"), "bed_target": bed.get("target"), "progress": round(progress, 1),
               "elapsed_s": ps.get("print_duration"), "file": ps.get("filename") or None}
        info = ps.get("info") or {}
        if info.get("current_layer") is not None:
            out["layer"], out["total_layers"] = info.get("current_layer"), info.get("total_layer")
        if ps.get("print_duration") and progress > 1:
            out["remaining_s"] = int(ps["print_duration"] / (progress / 100) - ps["print_duration"])
        if hooks.get("state") in ("shutdown", "error") or ps.get("state") == "error":
            out["error_code"] = "KLIPPER"
            out["error_message"] = hooks.get("state_message") or ps.get("message")
        return {k: v for k, v in out.items() if v is not None}

    async def upload_file(self, local_path: str, remote_name: str) -> dict:
        with open(local_path, "rb") as fh:
            await self._post("/server/files/upload", files={"file": (os.path.basename(remote_name), fh)}, data={"root": "gcodes"})
        return {"ok": True, "remote_name": remote_name}

    async def start_print(self, remote_name: str, params: dict) -> dict:
        await self._post("/printer/print/start", params={"filename": remote_name})
        return {"ok": True, "verified": True}

    async def pause_print(self) -> dict:
        await self._post("/printer/print/pause")
        return {"ok": True, "verified": True}

    async def resume_print(self) -> dict:
        await self._post("/printer/print/resume")
        return {"ok": True, "verified": True}

    async def cancel_print(self) -> dict:
        await self._post("/printer/print/cancel")
        return {"ok": True, "verified": True}

    async def get_camera_stream(self) -> bytes:
        url = self.options.get("camera_url") or self._webcam
        if not url:
            raise NotSupported("Nenhuma webcam configurada no Moonraker.")
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(url)
        if r.status_code != 200 or not r.content.startswith(b"\xff\xd8"):
            raise AdapterError("Snapshot da webcam indisponível.")
        return r.content

    def capabilities(self) -> dict[str, Capability]:
        v = self._online
        cam = bool(self.options.get("camera_url") or self._webcam)
        return {
            "status": Capability(True, v), "telemetry": Capability(True, v), "temperature": Capability(True, v),
            "job_progress": Capability(True, v), "camera": Capability(cam, False, None if cam else "sem webcam configurada"),
            "upload_file": Capability(True, False), "start_print": Capability(True, False, "aceita G-code fatiado para esta máquina"),
            "pause_print": Capability(True, False), "resume_print": Capability(True, False), "cancel_print": Capability(True, False),
            "ams": Capability(False, False, "sem sistema multimaterial padrão"), "light": Capability(False, False),
        }

    async def validate(self) -> ValidationReport:
        rep = ValidationReport(ok=False)
        try:
            info = (await self.client.get("/server/info")).json()["result"]
            rep.add("moonraker", True, f"Moonraker {info.get('moonraker_version', '?')}, Klipper {info.get('klippy_state')}")
            rep.firmware = info.get("moonraker_version")
            if info.get("klippy_state") != "ready":
                rep.add("klipper", False, f"Klipper não está pronto ({info.get('klippy_state')})")
                return rep
            rep.add("klipper", True, "Klipper pronto")
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            rep.add("moonraker", False, f"Sem resposta: {exc}")
            return rep
        st = await self.get_status()
        rep.add("status", st.get("connection") == "online", f"Estado: {st.get('state')}")
        rep.ok = all(c["ok"] for c in rep.checks)
        return rep
