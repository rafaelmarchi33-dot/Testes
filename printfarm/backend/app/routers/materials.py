"""MATERIAL MANAGER — materiais, bobinas, consumo e previsão de reposição."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, utcnow
from ..deps import audit, get_owned, org_select, require
from ..models import FilamentSpool, Material, Printer, SpoolConsumption, User
from ..services import analytics

router = APIRouter(prefix="/api", tags=["materials"])

MATERIAL_TYPES = ["PLA", "PLA+", "PLA Silk", "PLA Matte", "PETG", "ABS", "ASA", "TPU", "PC", "PA", "PVA", "Outro"]


class MaterialIn(BaseModel):
    type: str
    brand: str
    manufacturer: str | None = None
    color: str
    color_hex: str | None = None
    diameter_mm: float = 1.75
    density_g_cm3: float | None = None
    low_stock_grams: float = 1000


class SpoolIn(BaseModel):
    material_id: str
    code: str | None = None
    initial_grams: float = 1000
    remaining_grams: float | None = None
    price: float
    supplier: str | None = None
    purchased_at: datetime | None = None
    lot: str | None = None
    quantity: int = 1


class SpoolPatch(BaseModel):
    code: str | None = None
    remaining_grams: float | None = None
    price: float | None = None
    supplier: str | None = None
    lot: str | None = None
    printer_id: str | None = None
    ams_slot: str | None = None
    status: str | None = None


def material_out(m: Material) -> dict:
    return {k: getattr(m, k) for k in ("id", "type", "brand", "manufacturer", "color", "color_hex", "diameter_mm",
                                       "density_g_cm3", "low_stock_grams")}


def spool_out(s: FilamentSpool, printers: dict | None = None) -> dict:
    p = (printers or {}).get(s.printer_id)
    return {"id": s.id, "code": s.code, "material": material_out(s.material), "initial_grams": s.initial_grams,
            "remaining_grams": round(s.remaining_grams, 1), "reserved_grams": round(s.reserved_grams or 0, 1),
            "remaining_pct": round(s.remaining_grams / s.initial_grams * 100, 1) if s.initial_grams else None,
            "price": s.price, "cost_per_gram": round(s.price / s.initial_grams, 4) if s.initial_grams else None,
            "supplier": s.supplier, "purchased_at": s.purchased_at.isoformat() if s.purchased_at else None,
            "lot": s.lot, "printer_id": s.printer_id, "printer_name": p.name if p else None, "ams_slot": s.ams_slot,
            "status": s.status}


@router.get("/materials")
def list_materials(user: User = Depends(require("materials.view")), db: Session = Depends(get_db)):
    return {"materials": [material_out(m) for m in db.scalars(org_select(Material, user).order_by(Material.type, Material.color))],
            "types": MATERIAL_TYPES}


@router.post("/materials")
def create_material(body: MaterialIn, user: User = Depends(require("materials.manage")), db: Session = Depends(get_db)):
    m = Material(organization_id=user.organization_id, **body.model_dump())
    db.add(m)
    db.commit()
    return material_out(m)


@router.patch("/materials/{material_id}")
def update_material(material_id: str, body: MaterialIn, user: User = Depends(require("materials.manage")),
                    db: Session = Depends(get_db)):
    m = get_owned(db, Material, material_id, user)
    for k, v in body.model_dump().items():
        setattr(m, k, v)
    db.commit()
    return material_out(m)


@router.delete("/materials/{material_id}")
def delete_material(material_id: str, user: User = Depends(require("materials.manage")), db: Session = Depends(get_db)):
    m = get_owned(db, Material, material_id, user)
    if db.scalar(select(func.count()).select_from(FilamentSpool).where(FilamentSpool.material_id == m.id)):
        raise HTTPException(409, "Material possui bobinas cadastradas.")
    db.delete(m)
    db.commit()
    return {"ok": True}


@router.get("/spools")
def list_spools(status: str | None = None, user: User = Depends(require("materials.view")), db: Session = Depends(get_db)):
    q = org_select(FilamentSpool, user).order_by(FilamentSpool.created_at.desc())
    if status:
        q = q.where(FilamentSpool.status.in_(status.split(",")))
    printers = {p.id: p for p in db.scalars(org_select(Printer, user))}
    return [spool_out(s, printers) for s in db.scalars(q)]


@router.post("/spools")
def create_spools(body: SpoolIn, request: Request, user: User = Depends(require("materials.manage")),
                  db: Session = Depends(get_db)):
    get_owned(db, Material, body.material_id, user)
    if body.initial_grams <= 0 or body.price < 0 or not 1 <= body.quantity <= 100:
        raise HTTPException(422, "Valores inválidos.")
    out = []
    for i in range(body.quantity):
        s = FilamentSpool(organization_id=user.organization_id, material_id=body.material_id,
                          code=(f"{body.code}-{i + 1}" if body.code and body.quantity > 1 else body.code),
                          initial_grams=body.initial_grams,
                          remaining_grams=body.remaining_grams if body.remaining_grams is not None else body.initial_grams,
                          price=body.price, supplier=body.supplier, purchased_at=body.purchased_at, lot=body.lot)
        db.add(s)
        out.append(s)
    db.flush()
    audit(db, user.organization_id, "spool.created", user_id=user.id, details={"count": body.quantity}, request=request)
    db.commit()
    return [spool_out(s) for s in out]


@router.patch("/spools/{spool_id}")
def update_spool(spool_id: str, body: SpoolPatch, request: Request, user: User = Depends(require("materials.manage")),
                 db: Session = Depends(get_db)):
    s = get_owned(db, FilamentSpool, spool_id, user)
    data = body.model_dump(exclude_unset=True)
    if "printer_id" in data:
        if data["printer_id"]:
            get_owned(db, Printer, data["printer_id"], user)
            data.setdefault("status", "loaded")
        else:
            data["printer_id"] = None
            data.setdefault("status", "stock")
            data["ams_slot"] = None
    if "remaining_grams" in data and data["remaining_grams"] is not None:
        diff = data["remaining_grams"] - s.remaining_grams
        if abs(diff) > 0.01:
            db.add(SpoolConsumption(organization_id=s.organization_id, spool_id=s.id, grams=round(-diff, 2),
                                    kind="adjustment", note="ajuste manual (pesagem)"))
        if data["remaining_grams"] <= 0:
            data.setdefault("status", "empty")
    for k, v in data.items():
        setattr(s, k, v)
    audit(db, user.organization_id, "spool.updated", user_id=user.id, entity="spool", entity_id=s.id,
          details={"fields": sorted(data)}, request=request)
    db.commit()
    return spool_out(s)


@router.get("/spools/{spool_id}/consumption")
def spool_consumption(spool_id: str, user: User = Depends(require("materials.view")), db: Session = Depends(get_db)):
    s = get_owned(db, FilamentSpool, spool_id, user)
    rows = db.scalars(select(SpoolConsumption).where(SpoolConsumption.spool_id == s.id)
                      .order_by(SpoolConsumption.ts.desc()).limit(200)).all()
    return [{"ts": r.ts.isoformat(), "grams": r.grams, "kind": r.kind, "note": r.note} for r in rows]


@router.get("/stock")
def stock(user: User = Depends(require("materials.view")), db: Session = Depends(get_db)):
    """Estoque por material/cor, consumo mensal e previsão de reposição."""
    summary = analytics.stock_summary(db, user.organization_id)
    since = utcnow() - timedelta(days=30)
    cons = dict(db.execute(select(FilamentSpool.material_id, func.sum(SpoolConsumption.grams))
                           .join(FilamentSpool, FilamentSpool.id == SpoolConsumption.spool_id)
                           .where(SpoolConsumption.organization_id == user.organization_id, SpoolConsumption.ts >= since,
                                  SpoolConsumption.kind != "adjustment")
                           .group_by(FilamentSpool.material_id)).all())
    for row in summary:
        monthly = float(cons.get(row["material_id"]) or 0)
        row["consumption_30d_grams"] = round(monthly, 1)
        daily = monthly / 30
        row["days_of_stock"] = round(row["available_grams"] / daily, 1) if daily > 0 else None
        row["reorder_by"] = (utcnow() + timedelta(days=max(row["days_of_stock"] - 7, 0))).date().isoformat() \
            if row["days_of_stock"] is not None else None
    spools = db.scalars(org_select(FilamentSpool, user).where(FilamentSpool.status.in_(["stock", "loaded"]))).all()
    value = sum(s.price * (s.remaining_grams / s.initial_grams) for s in spools if s.initial_grams)
    return {"items": summary, "stock_value": round(value, 2),
            "basis": "consumo estimado pelo slicer × progresso; ajuste por pesagem quando disponível"}
