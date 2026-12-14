"""Snapshots de câmera e detecção visual de falhas.

Política anti-alarme-falso: um alerta visual só é criado quando DUAS análises consecutivas
apontam o mesmo problema com confiança acima do limiar configurado. A plataforma nunca
cancela uma impressão automaticamente por classificação visual.
"""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.orm import Session

from ..broker import broker
from ..config import get_settings
from ..db import utcnow
from ..models import Camera, Printer
from ..storage import storage
from .alerts import create_alert

log = logging.getLogger("m2m.vision")

ISSUE_PT = {
    "spaghetti": "Possível spaghetti (filamento solto)",
    "detachment": "Possível peça descolada/deslocada",
    "layer_shift": "Possível deslocamento de camadas",
    "no_extrusion": "Possível ausência de extrusão",
    "blob": "Acúmulo de material no bico",
    "other": "Anomalia visual",
}

_streak: dict[str, tuple[str, int]] = {}


def store_snapshot(db: Session, camera: Camera, jpeg: bytes, ts: datetime | None = None) -> str:
    ts = ts or utcnow()
    key = f"snapshots/{camera.organization_id}/{camera.id}/latest.jpg"
    storage().put(key, jpeg, "image/jpeg")
    camera.last_snapshot_key = key
    camera.last_snapshot_at = ts
    camera.last_error = None
    broker.publish(camera.organization_id, "snapshot", {"camera_id": camera.id, "printer_id": camera.printer_id,
                                                        "ts": ts.isoformat()})
    return key


def register_analysis(db: Session, camera: Camera, printer: Printer, result: dict, jpeg: bytes) -> str | None:
    """Aplica o resultado da análise. Retorna o id do alerta criado (se houver)."""
    if not result.get("available"):
        return None
    issue = result.get("issue", "none")
    conf = float(result.get("confidence") or 0)
    threshold = get_settings().ai_vision_min_confidence
    if issue in ("none", "unclear_image") or conf < threshold:
        _streak.pop(printer.id, None)
        return None
    prev_issue, count = _streak.get(printer.id, (None, 0))
    count = count + 1 if prev_issue == issue else 1
    _streak[printer.id] = (issue, count)
    if count < 2:
        return None  # aguarda confirmação na próxima imagem
    evidence_key = f"alerts/{printer.organization_id}/{printer.id}/{utcnow().strftime('%Y%m%d%H%M%S')}.jpg"
    storage().put(evidence_key, jpeg, "image/jpeg")
    level = "alert" if conf >= 0.9 else "attention"
    alert = create_alert(
        db, printer, org_id=printer.organization_id, kind=issue, level=level, source="vision",
        title=ISSUE_PT.get(issue, "Anomalia visual"), confidence=conf,
        evidence={"image_key": evidence_key, "description": result.get("evidence"), "consecutive_frames": count,
                  "model": result.get("model")},
        probable_cause=result.get("probable_cause"),
        recommendation=(result.get("recommendation") or "") + " A impressão NÃO foi pausada automaticamente.",
        job_id=printer.current_job_id,
    )
    return alert.id


def reset():
    _streak.clear()
