"""SMART QUEUE — arquivos, trabalhos, fila, atribuição e envio."""
from __future__ import annotations

import hashlib
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db, new_id
from ..deps import audit, get_owned, org_select, require
from ..models import Order, PrintFile, Printer, PrintJob, PrintQueue, Product, User
from ..services import commands as cmdsvc
from ..services.filemeta import extract
from ..services.scheduler import assign_queue, check_compat, validate_job
from ..storage import storage

router = APIRouter(prefix="/api", tags=["queue"])


class JobIn(BaseModel):
    name: str | None = None
    file_id: str | None = None
    product_id: str | None = None
    order_id: str | None = None
    batch_id: str | None = None
    quantity: int = 1  # nº de execuções (placas) — cada execução vira um trabalho distribuível
    units_per_plate: int | None = None
    plate: int = 1
    material: str | None = None
    color: str | None = None
    priority: int = 3
    due_at: datetime | None = None
    scheduled_for: datetime | None = None
    compatible_models: list[str] | None = None
    required_features: list[str] | None = None
    estimated_seconds: float | None = None
    estimated_grams: float | None = None
    enqueue: bool = True


class JobPatch(BaseModel):
    name: str | None = None
    material: str | None = None
    color: str | None = None
    priority: int | None = None
    due_at: datetime | None = None
    scheduled_for: datetime | None = None
    compatible_models: list[str] | None = None
    required_features: list[str] | None = None
    estimated_seconds: float | None = None
    estimated_grams: float | None = None
    plate: int | None = None
    units_per_plate: int | None = None


class ReorderIn(BaseModel):
    job_ids: list[str]


class AssignIn(BaseModel):
    printer_id: str


class DispatchIn(BaseModel):
    printer_id: str | None = None
    confirm: bool = False


def file_out(f: PrintFile) -> dict:
    return {"id": f.id, "filename": f.filename, "kind": f.kind, "size_bytes": f.size_bytes, "sha256": f.sha256,
            "sliced": f.sliced, "meta": f.meta, "created_at": f.created_at.isoformat()}


def job_out(j: PrintJob, printers: dict | None = None, files: dict | None = None) -> dict:
    p = (printers or {}).get(j.printer_id)
    f = (files or {}).get(j.file_id)
    return {"id": j.id, "name": j.name, "status": j.status, "priority": j.priority, "file_id": j.file_id,
            "file_name": f.filename if f else None, "product_id": j.product_id, "order_id": j.order_id,
            "batch_id": j.batch_id, "printer_id": j.printer_id, "printer_name": p.name if p else None, "plate": j.plate,
            "units_per_plate": j.units_per_plate, "material": j.material, "color": j.color,
            "due_at": j.due_at.isoformat() if j.due_at else None,
            "scheduled_for": j.scheduled_for.isoformat() if j.scheduled_for else None,
            "estimated_seconds": j.estimated_seconds, "estimated_grams": j.estimated_grams,
            "compatible_models": j.compatible_models, "required_features": j.required_features,
            "validation": j.validation, "progress": j.progress,
            "started_at": j.started_at.isoformat() if j.started_at else None,
            "finished_at": j.finished_at.isoformat() if j.finished_at else None,
            "created_at": j.created_at.isoformat()}


# --------------------------------------------------------------------------- arquivos
@router.post("/files")
async def upload_file(request: Request, file: UploadFile = File(...), user: User = Depends(require("queue.manage")),
                      db: Session = Depends(get_db)):
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"Arquivo maior que {get_settings().max_upload_mb} MB.")
    name = (file.filename or "arquivo").replace("/", "_").replace("\\", "_")[:255]
    kind, meta = extract(name, data)
    if kind is None:
        raise HTTPException(415, "Formato não suportado. Envie STL, 3MF, G-code ou BGCODE.")
    if meta.get("error"):
        raise HTTPException(422, meta["error"])
    digest = hashlib.sha256(data).hexdigest()
    existing = db.scalar(org_select(PrintFile, user).where(PrintFile.sha256 == digest, PrintFile.filename == name))
    if existing:
        return file_out(existing)
    fid = new_id()
    key = f"files/{user.organization_id}/{fid}/{name}"
    storage().put(key, data)
    f = PrintFile(id=fid, organization_id=user.organization_id, filename=name, kind=kind, size_bytes=len(data),
                  sha256=digest, storage_key=key, sliced=bool(meta.get("sliced")), meta=meta, uploaded_by=user.id)
    db.add(f)
    audit(db, user.organization_id, "file.uploaded", user_id=user.id, entity="file", entity_id=fid,
          details={"name": name, "kind": kind, "size": len(data)}, request=request)
    db.commit()
    return file_out(f)


@router.get("/files")
def list_files(user: User = Depends(require("queue.view")), db: Session = Depends(get_db)):
    return [file_out(f) for f in db.scalars(org_select(PrintFile, user).order_by(PrintFile.created_at.desc()).limit(500))]


@router.delete("/files/{file_id}")
def delete_file(file_id: str, user: User = Depends(require("queue.manage")), db: Session = Depends(get_db)):
    f = get_owned(db, PrintFile, file_id, user)
    in_use = db.scalar(select(func.count()).select_from(PrintJob).where(
        PrintJob.file_id == f.id, PrintJob.status.in_(["queued", "assigned", "sending", "printing", "paused"])))
    if in_use:
        raise HTTPException(409, "Arquivo em uso por trabalhos ativos.")
    storage().delete(f.storage_key)
    db.delete(f)
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- trabalhos
def _fill_from_sources(db: Session, job: PrintJob, f: PrintFile | None, product: Product | None):
    meta = (f.meta if f else {}) or {}
    plate = next((p for p in meta.get("plate_info", []) if p.get("index") == job.plate), None)
    job.estimated_seconds = job.estimated_seconds or (plate or {}).get("seconds") or meta.get("seconds") or (
        product.print_minutes_per_plate * 60 if product and product.print_minutes_per_plate else None)
    job.estimated_grams = job.estimated_grams or (plate or {}).get("grams") or meta.get("grams") or (
        product.grams_per_unit * (job.units_per_plate or 1) if product and product.grams_per_unit else None)
    job.material = job.material or meta.get("filament_type") or (product.material_type if product else None)
    job.color = job.color or (product.color if product else None)
    if not job.compatible_models:
        model = (plate or {}).get("printer_model") or meta.get("printer_model")
        job.compatible_models = [model] if model else (list(product.compatible_models) if product and product.compatible_models else [])
    if not job.required_features and meta.get("multi_material"):
        job.required_features = ["ams"]


def _enqueue(db: Session, job: PrintJob):
    pos = (db.scalar(select(func.max(PrintQueue.position)).where(PrintQueue.organization_id == job.organization_id)) or 0) + 1
    db.add(PrintQueue(organization_id=job.organization_id, job_id=job.id, position=pos))
    job.status = "queued"


@router.get("/jobs")
def list_jobs(status: str | None = None, user: User = Depends(require("queue.view")), db: Session = Depends(get_db)):
    q = org_select(PrintJob, user).order_by(PrintJob.created_at.desc()).limit(500)
    if status:
        q = q.where(PrintJob.status.in_(status.split(",")))
    jobs = db.scalars(q).all()
    printers = {p.id: p for p in db.scalars(org_select(Printer, user))}
    files = {f.id: f for f in db.scalars(org_select(PrintFile, user))}
    return [job_out(j, printers, files) for j in jobs]


@router.post("/jobs")
def create_jobs(body: JobIn, request: Request, user: User = Depends(require("queue.manage")), db: Session = Depends(get_db)):
    f = get_owned(db, PrintFile, body.file_id, user) if body.file_id else None
    product = get_owned(db, Product, body.product_id, user) if body.product_id else None
    if body.order_id:
        get_owned(db, Order, body.order_id, user)
    if f is None and product is not None and product.file_id:
        f = db.get(PrintFile, product.file_id)
    if not 1 <= body.quantity <= 500:
        raise HTTPException(422, "Quantidade entre 1 e 500 execuções.")
    base = body.name or (product.name if product else (f.filename if f else "Trabalho"))
    created = []
    for i in range(body.quantity):
        j = PrintJob(organization_id=user.organization_id, name=base if body.quantity == 1 else f"{base} ({i + 1}/{body.quantity})",
                     file_id=f.id if f else None, product_id=body.product_id, order_id=body.order_id, batch_id=body.batch_id,
                     plate=body.plate, units_per_plate=body.units_per_plate or (product.units_per_plate if product else 1),
                     material=body.material, color=body.color, priority=min(max(body.priority, 1), 5),
                     due_at=body.due_at, scheduled_for=body.scheduled_for, compatible_models=body.compatible_models or [],
                     required_features=body.required_features or [], estimated_seconds=body.estimated_seconds,
                     estimated_grams=body.estimated_grams, created_by=user.id, status="draft")
        _fill_from_sources(db, j, f, product)
        db.add(j)
        db.flush()
        j.validation = validate_job(db, j)
        if body.enqueue and j.validation["ok"]:
            _enqueue(db, j)
        created.append(j)
    audit(db, user.organization_id, "job.created", user_id=user.id, entity="job", entity_id=created[0].id,
          details={"count": len(created), "name": base}, request=request)
    db.commit()
    return [job_out(j) for j in created]


@router.patch("/jobs/{job_id}")
def update_job(job_id: str, body: JobPatch, user: User = Depends(require("queue.manage")), db: Session = Depends(get_db)):
    j = get_owned(db, PrintJob, job_id, user)
    if j.status in ("sending", "printing", "paused"):
        allowed = {"priority", "due_at", "name"}
        if set(body.model_dump(exclude_unset=True)) - allowed:
            raise HTTPException(409, "Trabalho em execução: apenas nome, prioridade e prazo podem mudar.")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(j, k, min(max(v, 1), 5) if k == "priority" else v)
    if j.status in ("draft", "queued", "assigned"):
        j.validation = validate_job(db, j)
    db.commit()
    return job_out(j)


@router.post("/jobs/{job_id}/enqueue")
def enqueue_job(job_id: str, user: User = Depends(require("queue.manage")), db: Session = Depends(get_db)):
    j = get_owned(db, PrintJob, job_id, user)
    if j.status not in ("draft", "failed", "cancelled"):
        raise HTTPException(409, f"Trabalho já está em '{j.status}'.")
    j.validation = validate_job(db, j)
    if not j.validation["ok"]:
        raise HTTPException(422, "Validação falhou: " + " ".join(j.validation["errors"]))
    if db.scalar(select(PrintQueue).where(PrintQueue.job_id == j.id)) is None:
        _enqueue(db, j)
    else:
        j.status = "queued"
    j.printer_id = None
    j.progress = 0
    db.commit()
    return job_out(j)


@router.post("/jobs/{job_id}/duplicate")
def duplicate_job(job_id: str, enqueue: bool = True, user: User = Depends(require("queue.manage")),
                  db: Session = Depends(get_db)):
    j = get_owned(db, PrintJob, job_id, user)
    copy = PrintJob(organization_id=j.organization_id, name=f"{j.name} (cópia)", file_id=j.file_id, product_id=j.product_id,
                    order_id=j.order_id, batch_id=j.batch_id, plate=j.plate, units_per_plate=j.units_per_plate,
                    material=j.material, color=j.color, priority=j.priority, due_at=j.due_at,
                    compatible_models=list(j.compatible_models or []), required_features=list(j.required_features or []),
                    estimated_seconds=j.estimated_seconds, estimated_grams=j.estimated_grams, created_by=user.id)
    db.add(copy)
    db.flush()
    copy.validation = validate_job(db, copy)
    if enqueue and copy.validation["ok"]:
        _enqueue(db, copy)
    db.commit()
    return job_out(copy)


@router.delete("/jobs/{job_id}")
def cancel_job(job_id: str, request: Request, user: User = Depends(require("queue.manage")), db: Session = Depends(get_db)):
    j = get_owned(db, PrintJob, job_id, user)
    if j.status in ("sending", "printing", "paused"):
        raise HTTPException(409, "Trabalho em execução: cancele a impressão na impressora (requer confirmação).")
    q = db.scalar(select(PrintQueue).where(PrintQueue.job_id == j.id))
    if q:
        db.delete(q)
    j.status = "cancelled"
    if j.printer_id:
        p = db.get(Printer, j.printer_id)
        if p and p.current_job_id == j.id:
            p.current_job_id = None
    audit(db, user.organization_id, "job.cancelled", user_id=user.id, entity="job", entity_id=j.id, request=request)
    db.commit()
    return job_out(j)


@router.get("/jobs/{job_id}/candidates")
def candidates(job_id: str, user: User = Depends(require("queue.view")), db: Session = Depends(get_db)):
    j = get_owned(db, PrintJob, job_id, user)
    out = []
    for p in db.scalars(org_select(Printer, user).order_by(Printer.name)):
        ok, reasons, info = check_compat(db, j, p)
        compatible, creasons, _ = check_compat(db, j, p, require_available=False)
        out.append({"printer_id": p.id, "name": p.name, "model": p.model, "status": p.status, "available_now": ok,
                    "compatible": compatible, "reasons": reasons if not ok else [], "compat_reasons": creasons,
                    "commands_validated": p.commands_validated})
    return {"job": job_out(j), "printers": out}


@router.post("/jobs/{job_id}/dispatch")
async def dispatch(job_id: str, body: DispatchIn, request: Request, user: User = Depends(require("printers.control")),
                   db: Session = Depends(get_db)):
    j = get_owned(db, PrintJob, job_id, user)
    if j.status not in ("queued", "assigned"):
        raise HTTPException(409, f"Trabalho em '{j.status}' não pode ser enviado.")
    q = db.scalar(select(PrintQueue).where(PrintQueue.job_id == j.id))
    printer_id = body.printer_id or (q.assigned_printer_id if q else None)
    if not printer_id:
        raise HTTPException(422, "Escolha a impressora ou rode a distribuição automática.")
    p = get_owned(db, Printer, printer_id, user)
    try:
        cmd = await cmdsvc.dispatch_job(db, j, p, user_id=user.id, confirm=body.confirm)
    except cmdsvc.CommandError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    return {"command": {"id": cmd.id, "status": cmd.status, "result": cmd.result}, "job": job_out(j)}


# --------------------------------------------------------------------------- fila
@router.get("/queue")
def get_queue(user: User = Depends(require("queue.view")), db: Session = Depends(get_db)):
    rows = db.execute(select(PrintQueue, PrintJob).join(PrintJob, PrintJob.id == PrintQueue.job_id).where(
        PrintQueue.organization_id == user.organization_id).order_by(PrintQueue.position)).all()
    printers = {p.id: p for p in db.scalars(org_select(Printer, user))}
    files = {f.id: f for f in db.scalars(org_select(PrintFile, user))}
    out = []
    for q, j in rows:
        d = job_out(j, printers, files)
        ap = printers.get(q.assigned_printer_id)
        d.update({"position": q.position, "assigned_printer_id": q.assigned_printer_id,
                  "assigned_printer_name": ap.name if ap else None, "assignment_mode": q.assignment_mode,
                  "assignment_reason": q.assignment_reason})
        out.append(d)
    return out


@router.post("/queue/reorder")
def reorder(body: ReorderIn, user: User = Depends(require("queue.manage")), db: Session = Depends(get_db)):
    entries = {q.job_id: q for q in db.scalars(org_select(PrintQueue, user))}
    pos = 1
    for jid in body.job_ids:
        if jid in entries:
            entries[jid].position = pos
            pos += 1
    for jid, q in sorted(entries.items(), key=lambda kv: kv[1].position):
        if jid not in body.job_ids:
            q.position = pos
            pos += 1
    db.commit()
    return {"ok": True}


@router.post("/queue/auto-assign")
def auto_assign(dry_run: bool = False, request: Request = None, user: User = Depends(require("queue.manage")),
                db: Session = Depends(get_db)):
    res = assign_queue(db, user.organization_id, dry_run=dry_run)
    if not dry_run:
        audit(db, user.organization_id, "queue.auto_assign", user_id=user.id, details={"assigned": len(res)}, request=request)
        db.commit()
    return {"assignments": res, "dry_run": dry_run}


@router.post("/queue/{job_id}/assign")
def manual_assign(job_id: str, body: AssignIn, user: User = Depends(require("queue.manage")), db: Session = Depends(get_db)):
    j = get_owned(db, PrintJob, job_id, user)
    p = get_owned(db, Printer, body.printer_id, user)
    q = db.scalar(select(PrintQueue).where(PrintQueue.job_id == j.id))
    if q is None or j.status not in ("queued", "assigned"):
        raise HTTPException(409, "Trabalho não está na fila.")
    ok, reasons, _ = check_compat(db, j, p, require_available=False)
    if not ok:
        raise HTTPException(409, "Impressora incompatível: " + "; ".join(reasons))
    q.assigned_printer_id, q.assignment_mode, q.assignment_reason = p.id, "manual", {"by": user.id}
    j.status, j.printer_id = "assigned", p.id
    db.commit()
    return {"ok": True}


@router.post("/queue/{job_id}/unassign")
def unassign(job_id: str, user: User = Depends(require("queue.manage")), db: Session = Depends(get_db)):
    j = get_owned(db, PrintJob, job_id, user)
    q = db.scalar(select(PrintQueue).where(PrintQueue.job_id == j.id))
    if q is None or j.status != "assigned":
        raise HTTPException(409, "Trabalho não está atribuído.")
    q.assigned_printer_id = None
    q.assignment_mode = None
    j.status, j.printer_id = "queued", None
    db.commit()
    return {"ok": True}
