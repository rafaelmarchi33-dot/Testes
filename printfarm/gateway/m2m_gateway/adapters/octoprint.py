"""Adaptador OctoPrint (REST API documentada: https://docs.octoprint.org/en/master/api/)."""
from __future__ import annotations

import os

import httpx

from .base import AdapterError, Capability, NotSupported, PrinterAdapter, ValidationReport


def map_state(flags: dict, text: str) -> str:
    if flags.get("error") or flags.get("closedOrError"):
        return "error"
    if flags.get("paused") or flags.get("pausing"):
        return "paused"
    if flags.get("printing") or flags.get("cancelling"):
        return "printing"
    if flags.get("ready") or flags.get("operational"):
        return "idle"
    return "idle"


class OctoPrintAdapter(PrinterAdapter):
    adapter_name = "octoprint"

    def __init__(self, config: dict, events=None):
        super().__init__(config, events)
        scheme = "https" if self.options.get("https") else "http"
        self.base = f"{scheme}://{self.host}:{self.port or 80}"
        self.client = httpx.AsyncClient(base_url=self.base, headers={"X-Api-Key": self.credentials.get("api_key", "")}, timeout=15)
        self._online = False
        self._was_printing = False

    async def connect(self) -> None:
        try:
            r = await self.client.get("/api/version")
        except httpx.HTTPError as exc:
            raise AdapterError(f"OctoPrint inacessível em {self.base} ({exc}).") from None
        if r.status_code in (401, 403):
            raise AdapterError("API Key do OctoPrint inválida.")
        r.raise_for_status()
        self._online = True

    async def disconnect(self) -> None:
        await self.client.aclose()

    async def _post(self, path: str, **kw):
        try:
            r = await self.client.post(path, **kw)
        except httpx.HTTPError as exc:
            raise AdapterError(f"Falha de comunicação com OctoPrint: {exc}") from None
        if r.status_code >= 400:
            raise AdapterError(f"OctoPrint recusou ({r.status_code}): {r.text[:200]}")
        return r

    async def get_status(self) -> dict:
        try:
            pr = await self.client.get("/api/printer")
            job = await self.client.get("/api/job")
        except httpx.HTTPError as exc:
            self._online = False
            return self.offline_status(f"OctoPrint sem resposta ({exc})")
        if pr.status_code == 409:  # OctoPrint ativo, mas impressora desconectada da serial
            return self.offline_status("OctoPrint sem conexão serial com a impressora")
        if pr.status_code != 200:
            return self.offline_status(f"OctoPrint HTTP {pr.status_code}")
        self._online = True
        p, j = pr.json(), job.json() if job.status_code == 200 else {}
        temps = p.get("temperature", {})
        flags = p.get("state", {}).get("flags", {})
        state = map_state(flags, p.get("state", {}).get("text", ""))
        prog = (j.get("progress") or {})
        if state == "idle" and self._was_printing and (prog.get("completion") or 0) >= 99.9:
            state = "finished"
        self._was_printing = state in ("printing", "paused")
        out = {"connection": "online", "state": state,
               "nozzle_temp": temps.get("tool0", {}).get("actual"), "nozzle_target": temps.get("tool0", {}).get("target"),
               "bed_temp": temps.get("bed", {}).get("actual"), "bed_target": temps.get("bed", {}).get("target"),
               "progress": round(prog.get("completion") or 0, 1), "elapsed_s": prog.get("printTime"),
               "remaining_s": prog.get("printTimeLeft"), "file": ((j.get("job") or {}).get("file") or {}).get("name")}
        if state == "error":
            out["error_code"] = "OCTOPRINT"
            out["error_message"] = p.get("state", {}).get("text")
        return {k: v for k, v in out.items() if v is not None}

    async def upload_file(self, local_path: str, remote_name: str) -> dict:
        with open(local_path, "rb") as fh:
            await self._post("/api/files/local", files={"file": (os.path.basename(remote_name), fh)},
                             data={"select": "false", "print": "false"})
        return {"ok": True, "remote_name": remote_name}

    async def start_print(self, remote_name: str, params: dict) -> dict:
        await self._post(f"/api/files/local/{remote_name}", json={"command": "select", "print": True})
        return {"ok": True, "verified": True}

    async def pause_print(self) -> dict:
        await self._post("/api/job", json={"command": "pause", "action": "pause"})
        return {"ok": True, "verified": True}

    async def resume_print(self) -> dict:
        await self._post("/api/job", json={"command": "pause", "action": "resume"})
        return {"ok": True, "verified": True}

    async def cancel_print(self) -> dict:
        await self._post("/api/job", json={"command": "cancel"})
        return {"ok": True, "verified": True}

    async def get_camera_stream(self) -> bytes:
        url = self.options.get("camera_url") or f"{self.base}/webcam/?action=snapshot"
        async with httpx.AsyncClient(timeout=10) as c:
            try:
                r = await c.get(url)
            except httpx.HTTPError as exc:
                raise NotSupported(f"Webcam indisponível ({exc}).") from None
        if r.status_code != 200 or not r.content.startswith(b"\xff\xd8"):
            raise NotSupported("Webcam do OctoPrint não configurada.")
        return r.content

    def capabilities(self) -> dict[str, Capability]:
        v = self._online
        return {
            "status": Capability(True, v), "telemetry": Capability(True, v), "temperature": Capability(True, v),
            "job_progress": Capability(True, v), "camera": Capability(True, False, "depende da webcam configurada no OctoPrint"),
            "upload_file": Capability(True, False), "start_print": Capability(True, False, "aceita G-code fatiado para esta máquina"),
            "pause_print": Capability(True, False), "resume_print": Capability(True, False), "cancel_print": Capability(True, False),
            "ams": Capability(False, False), "light": Capability(False, False),
        }

    async def validate(self) -> ValidationReport:
        rep = ValidationReport(ok=False)
        try:
            await self.connect()
            v = (await self.client.get("/api/version")).json()
            rep.firmware = v.get("server")
            rep.add("api", True, f"OctoPrint {v.get('server')}")
        except AdapterError as exc:
            rep.add("api", False, str(exc))
            return rep
        st = await self.get_status()
        rep.add("serial", st.get("connection") == "online", st.get("error_message") or f"Estado: {st.get('state')}")
        rep.ok = all(c["ok"] for c in rep.checks)
        return rep
