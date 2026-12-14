"""SMART QUEUE — validação de trabalhos e distribuição entre impressoras.

Critérios (na ordem pedida): compatibilidade do equipamento, disponibilidade, material, cor,
volume, recursos adicionais, tempo estimado, prazo, prioridade e confiabilidade histórica.
Um trabalho só é atribuído quando TODAS as verificações obrigatórias passam — arquivos de
impressão nunca são tratados como intercambiáveis entre fabricantes/modelos.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import as_utc, utcnow
from ..models import FilamentSpool, PrintFile, Printer, PrintHistory, PrintJob, PrintQueue

# formatos aceitos por adaptador para envio direto
ADAPTER_FORMATS = {
    "bambu_lan": {"gcode.3mf"},
    "moonraker": {"gcode"},
    "octoprint": {"gcode", "bgcode"},
    "prusalink": {"gcode", "bgcode"},
}


def validate_job(db: Session, job: PrintJob) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    f = db.get(PrintFile, job.file_id) if job.file_id else None
    if f is None:
        errors.append("Trabalho sem arquivo de impressão.")
    else:
        if not f.sliced:
            errors.append(f"'{f.filename}' não está fatiado (STL/3MF de projeto). Fatie no slicer e envie o G-code ou 3MF fatiado.")
        if job.plate and f.meta.get("plates") and job.plate not in f.meta["plates"]:
            errors.append(f"Placa {job.plate} não existe no arquivo (placas: {f.meta['plates']}).")
    if not job.compatible_models:
        errors.append("Modelos de impressora compatíveis não definidos (o arquivo não informa o modelo alvo).")
    if not job.material:
        errors.append("Material não definido.")
    if not job.estimated_seconds:
        warnings.append("Tempo estimado desconhecido — prazo não pode ser verificado.")
    if not job.estimated_grams:
        warnings.append("Consumo estimado desconhecido — reserva de filamento não será feita.")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "checked_at": utcnow().isoformat()}


def printer_materials(db: Session, printer: Printer) -> list[dict]:
    """Materiais confirmados na máquina: AMS/telemetria (real) e bobinas marcadas como carregadas."""
    mats: list[dict] = []
    for unit in (printer.state or {}).get("ams") or []:
        for tray in unit.get("trays") or []:
            if tray.get("type"):
                mats.append({"type": tray["type"], "color": tray.get("color_name") or tray.get("color"),
                             "source": "ams", "slot": f"{unit.get('id', 0)}:{tray.get('id')}"})
    if printer.loaded_material:
        mats.append({"type": printer.loaded_material, "color": printer.loaded_color, "source": "printer"})
    for s in db.scalars(select(FilamentSpool).where(FilamentSpool.printer_id == printer.id,
                                                    FilamentSpool.status == "loaded")):
        mats.append({"type": s.material.type, "color": s.material.color, "source": "spool", "spool_id": s.id})
    return mats


def _color_eq(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    a, b = a.strip().lower(), b.strip().lower()
    return a == b or a.lstrip("#")[:6] == b.lstrip("#")[:6]


def check_compat(db: Session, job: PrintJob, printer: Printer, *, require_available: bool = True) -> tuple[bool, list[str], dict]:
    reasons: list[str] = []
    info: dict = {}
    if require_available:
        if printer.connection != "online":
            reasons.append("impressora sem comunicação")
        if printer.maintenance_mode:
            reasons.append("impressora em manutenção")
        if printer.status not in ("idle", "finished"):
            reasons.append(f"impressora não está livre ({printer.status})")
        if printer.current_job_id and printer.current_job_id != job.id:
            reasons.append("impressora reservada para outro trabalho")
    if job.compatible_models and printer.model not in job.compatible_models:
        reasons.append(f"arquivo fatiado para {', '.join(job.compatible_models)}, máquina é {printer.model}")
    f = db.get(PrintFile, job.file_id) if job.file_id else None
    fmts = ADAPTER_FORMATS.get(printer.adapter)
    if f is not None and fmts is not None and f.kind not in fmts:
        reasons.append(f"formato {f.kind} não suportado pelo adaptador {printer.adapter}")
    if job.material:
        mats = printer_materials(db, printer)
        typed = [m for m in mats if (m["type"] or "").upper() == job.material.upper()]
        if not mats:
            reasons.append("material carregado desconhecido (cadastre a bobina na máquina ou ative o AMS)")
        elif not typed:
            reasons.append(f"material {job.material} não carregado")
        elif job.color and not any(_color_eq(m["color"], job.color) for m in typed):
            reasons.append(f"cor {job.color} não carregada")
        info["materials"] = typed
    bbox = (f.meta.get("bbox") if f else None) or None
    vol = printer.build_volume or {}
    if bbox and vol:
        for axis in ("x", "y", "z"):
            if bbox.get(axis) and vol.get(axis) and bbox[axis] > vol[axis]:
                reasons.append(f"peça excede o volume no eixo {axis.upper()}")
    missing = set(job.required_features or []) - set(printer.features or [])
    if missing:
        reasons.append("recursos ausentes: " + ", ".join(sorted(missing)))
    return not reasons, reasons, info


def reliability(db: Session, printer_id: str, days: int = 30) -> float:
    since = utcnow() - timedelta(days=days)
    rows = db.execute(select(PrintHistory.outcome, func.count()).where(
        PrintHistory.printer_id == printer_id, PrintHistory.started_at >= since,
        PrintHistory.outcome.in_(["success", "failed", "interrupted"])).group_by(PrintHistory.outcome)).all()
    total = sum(n for _, n in rows)
    if total == 0:
        return 0.9  # sem histórico: neutro
    ok = sum(n for o, n in rows if o == "success")
    return ok / total


def job_score(job: PrintJob, position: int) -> tuple[float, dict]:
    now = utcnow()
    parts = {"priority": (6 - (job.priority or 3)) * 100.0, "position": -position * 0.5}
    due = as_utc(job.due_at)
    if due:
        slack_h = ((due - now).total_seconds() - (job.estimated_seconds or 0)) / 3600.0
        parts["deadline"] = 300.0 if slack_h < 0 else max(0.0, 200.0 - slack_h * 4)
    return sum(parts.values()), parts


def assign_queue(db: Session, org_id: str, *, only_printer_id: str | None = None, dry_run: bool = False) -> list[dict]:
    """Distribuição automática: atribui trabalhos da fila às impressoras livres e compatíveis."""
    entries = db.execute(select(PrintQueue, PrintJob).join(PrintJob, PrintJob.id == PrintQueue.job_id).where(
        PrintQueue.organization_id == org_id, PrintJob.status == "queued",
        PrintQueue.assigned_printer_id.is_(None)).order_by(PrintQueue.position)).all()
    now = utcnow()
    entries = [(q, j) for q, j in entries if not j.scheduled_for or as_utc(j.scheduled_for) <= now]
    printers = db.scalars(select(Printer).where(Printer.organization_id == org_id)).all()
    taken = {q.assigned_printer_id for q in db.scalars(select(PrintQueue).where(
        PrintQueue.organization_id == org_id, PrintQueue.assigned_printer_id.is_not(None)))}
    free = [p for p in printers if p.id not in taken and (only_printer_id is None or p.id == only_printer_id)]
    rel = {p.id: reliability(db, p.id) for p in free}
    scored = sorted(((job_score(j, q.position), q, j) for q, j in entries), key=lambda x: -x[0][0])
    out: list[dict] = []
    for (score, parts), q, job in scored:
        if not free:
            break
        if not (job.validation or {}).get("ok"):
            continue
        best = None
        for p in free:
            ok, reasons, info = check_compat(db, job, p)
            if not ok:
                continue
            pscore = rel[p.id] * 50
            if any(_color_eq(m.get("color"), job.color) for m in info.get("materials", [])):
                pscore += 10
            if best is None or pscore > best[0]:
                best = (pscore, p)
        if best is None:
            continue
        printer = best[1]
        reason = {"job_score": round(score, 1), "parts": {k: round(v, 1) for k, v in parts.items()},
                  "printer_reliability": round(rel[printer.id], 3)}
        text = (f"{job.name} → {printer.name} (prioridade {job.priority}, confiabilidade "
                f"{rel[printer.id]:.0%}{', prazo próximo' if parts.get('deadline', 0) > 150 else ''})")
        out.append({"job_id": job.id, "printer_id": printer.id, "reason": reason, "reason_text": text})
        if not dry_run:
            q.assigned_printer_id = printer.id
            q.assignment_mode = "auto"
            q.assignment_reason = reason
            job.status = "assigned"
            job.printer_id = printer.id
        free.remove(printer)
    return out
