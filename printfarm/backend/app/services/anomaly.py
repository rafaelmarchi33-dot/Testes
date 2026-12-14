"""Detecção de anomalias por telemetria (temperatura, travamento, erros reportados).

Regras conservadoras para evitar alarmes falsos: o desvio precisa persistir por uma janela
mínima e só é avaliado durante impressão com alvo de temperatura definido.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from ..models import Printer
from .alerts import create_alert

NOZZLE_DEV_ATTENTION = 15.0
NOZZLE_DEV_ALERT = 30.0
BED_DEV_ATTENTION = 8.0
THERMAL_WINDOW_S = 90.0
STALL_MINUTES = 20.0
HEATUP_GRACE_S = 300.0


@dataclass
class Tracker:
    nozzle_since: float | None = None
    bed_since: float | None = None
    printing_since: float | None = None
    last_progress: float | None = None
    last_layer: int | None = None
    progress_changed_at: float | None = None
    last_error_code: str | None = None
    extra: dict = field(default_factory=dict)


_trackers: dict[str, Tracker] = {}


def reset():
    _trackers.clear()


def evaluate(db: Session, printer: Printer, data: dict, status: str, now: float | None = None,
             job_id: str | None = None, history_id: str | None = None) -> list[str]:
    """Avalia a telemetria; retorna os tipos de alerta gerados (para testes e logs)."""
    now = now if now is not None else time.time()
    t = _trackers.setdefault(printer.id, Tracker())
    fired: list[str] = []

    # erro reportado pelo próprio equipamento
    code = data.get("error_code")
    if code and str(code) not in ("0", "None") and str(code) != t.last_error_code:
        t.last_error_code = str(code)
        create_alert(db, printer, org_id=printer.organization_id, kind="printer_error",
                     level="alert" if status in ("error", "paused") else "attention", source="telemetry",
                     title=f"Erro reportado pela impressora ({code})",
                     evidence={"error_code": code, "message": data.get("error_message"), "status": status},
                     probable_cause=data.get("error_message") or "Código de erro do firmware.",
                     recommendation="Verifique a impressora e a câmera antes de retomar.",
                     confidence=1.0, job_id=job_id, history_id=history_id, event_type="print_failed")
        fired.append("printer_error")
    elif not code or str(code) in ("0", "None"):
        t.last_error_code = None

    if status != "printing":
        t.nozzle_since = t.bed_since = t.printing_since = None
        t.last_progress = t.progress_changed_at = None
        t.last_layer = None
        return fired

    if t.printing_since is None:
        t.printing_since = now
    in_grace = now - t.printing_since < HEATUP_GRACE_S

    # temperatura do bico
    nt, ntg = data.get("nozzle_temp"), data.get("nozzle_target")
    if nt is not None and ntg and ntg > 0 and not in_grace:
        dev = abs(nt - ntg)
        if dev >= NOZZLE_DEV_ATTENTION:
            t.nozzle_since = t.nozzle_since or now
            if now - t.nozzle_since >= THERMAL_WINDOW_S:
                level = "alert" if dev >= NOZZLE_DEV_ALERT else "attention"
                create_alert(db, printer, org_id=printer.organization_id, kind="thermal_nozzle", level=level,
                             source="telemetry", title="Temperatura do bico fora do alvo",
                             evidence={"nozzle_temp": nt, "nozzle_target": ntg, "deviation": round(dev, 1),
                                       "persisted_s": round(now - t.nozzle_since)},
                             probable_cause="Termistor/aquecedor com falha, ventilação excessiva ou entupimento.",
                             recommendation="Acompanhe pela câmera; se persistir, pause e inspecione o hotend.",
                             confidence=0.9, job_id=job_id, history_id=history_id, event_type="thermal_anomaly")
                fired.append("thermal_nozzle")
        else:
            t.nozzle_since = None

    # temperatura da mesa
    bt, btg = data.get("bed_temp"), data.get("bed_target")
    if bt is not None and btg and btg > 0 and not in_grace:
        dev = abs(bt - btg)
        if dev >= BED_DEV_ATTENTION:
            t.bed_since = t.bed_since or now
            if now - t.bed_since >= THERMAL_WINDOW_S:
                create_alert(db, printer, org_id=printer.organization_id, kind="thermal_bed", level="attention",
                             source="telemetry", title="Temperatura da mesa fora do alvo",
                             evidence={"bed_temp": bt, "bed_target": btg, "deviation": round(dev, 1)},
                             probable_cause="Corrente de ar, falha no aquecedor ou sensor da mesa.",
                             recommendation="Risco de perda de adesão; acompanhe pela câmera.",
                             confidence=0.85, job_id=job_id, history_id=history_id, event_type="thermal_anomaly")
                fired.append("thermal_bed")
        else:
            t.bed_since = None

    # travamento: progresso e camada parados
    progress, layer = data.get("progress"), data.get("layer")
    if progress is not None:
        if t.last_progress is None or progress != t.last_progress or (layer is not None and layer != t.last_layer):
            t.last_progress, t.last_layer, t.progress_changed_at = progress, layer, now
        elif t.progress_changed_at and now - t.progress_changed_at >= STALL_MINUTES * 60:
            create_alert(db, printer, org_id=printer.organization_id, kind="stall", level="attention",
                         source="telemetry", title="Progresso parado durante a impressão",
                         evidence={"progress": progress, "layer": layer,
                                   "minutes_without_change": round((now - t.progress_changed_at) / 60)},
                         probable_cause="Camada muito longa, travamento do firmware ou entupimento.",
                         recommendation="Confira a câmera. Camadas grandes podem justificar o tempo.",
                         confidence=0.6, job_id=job_id, history_id=history_id)
            fired.append("stall")
            t.progress_changed_at = now  # evita repetir a cada mensagem
    return fired
