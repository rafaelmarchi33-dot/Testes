"""PRODUCTION MANAGER — produtos, pedidos, lotes e rastreabilidade por unidade."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import as_utc, get_db, utcnow
from ..deps import audit, get_owned, org_select, require
from ..models import (
    Cost, Order, OrderStatusLog, Organization, PrintFile, PrintHistory, PrintJob, ProductionBatch, ProductionUnit,
    Product, User,
)
from ..security import has_permission
from ..services.costing import product_unit_economics

router = APIRouter(prefix="/api", tags=["production"])

ORDER_FLOW = [
    ("received", "Pedido recebido"), ("waiting", "Aguardando produção"), ("queued", "Na fila"),
    ("printing", "Imprimindo"), ("printed", "Finalizado"), ("inspection", "Conferência"), ("packing", "Embalagem"),
    ("ready", "Pronto para envio"), ("shipped", "Enviado"), ("completed", "Concluído"), ("cancelled", "Cancelado"),
]
ORDER_STATUSES = [s for s, _ in ORDER_FLOW]


class ProductIn(BaseModel):
    name: str
    sku: str | None = None
    description: str | None = None
    file_id: str | None = None
    material_type: str | None = None
    color: str | None = None
    grams_per_unit: float = 0
    print_minutes_per_plate: float = 0
    units_per_plate: int = 1
    labor_minutes_per_unit: float = 0
    packaging_cost: float = 0
    other_cost: float = 0
    sale_price: float = 0
    marketplace_fee_pct: float | None = None
    compatible_models: list[str] = []
    active: bool = True


class OrderIn(BaseModel):
    code: str | None = None
    customer: str
    channel: str = "direto"
    external_id: str | None = None
    product_id: str | None = None
    quantity: int = 1
    material: str | None = None
    color: str | None = None
    file_id: str | None = None
    due_at: datetime | None = None
    priority: int = 3
    sale_price: float | None = None
    notes: str | None = None


class OrderPatch(BaseModel):
    customer: str | None = None
    quantity: int | None = None
    material: str | None = None
    color: str | None = None
    due_at: datetime | None = None
    priority: int | None = None
    sale_price: float | None = None
    notes: str | None = None
    assigned_printer_id: str | None = None


class StatusIn(BaseModel):
    status: str


class BatchIn(BaseModel):
    product_id: str | None = None
    order_id: str | None = None
    quantity: int
    create_jobs: bool = True
    priority: int = 3
    due_at: datetime | None = None


class UnitPatch(BaseModel):
    status: str


# --------------------------------------------------------------------------- produtos
def product_out(p: Product) -> dict:
    return {c.name: getattr(p, c.name) for c in Product.__table__.columns if c.name not in ("organization_id",)} | {
        "created_at": p.created_at.isoformat()}


@router.get("/products")
def list_products(user: User = Depends(require("products.view")), db: Session = Depends(get_db)):
    org = db.get(Organization, user.organization_id)
    out = []
    for p in db.scalars(org_select(Product, user).order_by(Product.name)):
        d = product_out(p)
        if has_permission(user, "finance.view"):
            e = product_unit_economics(db, org, p)
            d["economics"] = {k: e[k] for k in ("production_cost", "contribution_margin", "net_profit", "net_margin_pct", "warnings")}
        out.append(d)
    return out


@router.post("/products")
def create_product(body: ProductIn, user: User = Depends(require("products.manage")), db: Session = Depends(get_db)):
    if body.file_id:
        f = get_owned(db, PrintFile, body.file_id, user)
        meta = f.meta or {}
        if not body.print_minutes_per_plate and meta.get("seconds"):
            body.print_minutes_per_plate = round(meta["seconds"] / 60, 1)
        if not body.grams_per_unit and meta.get("grams"):
            body.grams_per_unit = round(meta["grams"] / max(body.units_per_plate, 1), 2)
        if not body.material_type and meta.get("filament_type"):
            body.material_type = meta["filament_type"]
        if not body.compatible_models and meta.get("printer_model"):
            body.compatible_models = [meta["printer_model"]]
    p = Product(organization_id=user.organization_id, **body.model_dump())
    db.add(p)
    db.commit()
    return product_out(p)


@router.patch("/products/{product_id}")
def update_product(product_id: str, body: ProductIn, user: User = Depends(require("products.manage")),
                   db: Session = Depends(get_db)):
    p = get_owned(db, Product, product_id, user)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    db.commit()
    return product_out(p)


@router.get("/products/{product_id}/economics")
def product_economics(product_id: str, user: User = Depends(require("finance.view")), db: Session = Depends(get_db)):
    p = get_owned(db, Product, product_id, user)
    return product_unit_economics(db, db.get(Organization, user.organization_id), p)


@router.delete("/products/{product_id}")
def delete_product(product_id: str, user: User = Depends(require("products.manage")), db: Session = Depends(get_db)):
    p = get_owned(db, Product, product_id, user)
    p.active = False  # preserva histórico financeiro
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- pedidos
def order_out(o: Order, products: dict | None = None) -> dict:
    p = (products or {}).get(o.product_id)
    now = utcnow()
    return {"id": o.id, "code": o.code, "customer": o.customer, "channel": o.channel, "external_id": o.external_id,
            "product_id": o.product_id, "product_name": p.name if p else None, "quantity": o.quantity,
            "units_done": o.units_done, "material": o.material, "color": o.color, "file_id": o.file_id,
            "due_at": o.due_at.isoformat() if o.due_at else None, "priority": o.priority,
            "estimated_cost": o.estimated_cost, "sale_price": o.sale_price, "assigned_printer_id": o.assigned_printer_id,
            "status": o.status, "status_label": dict(ORDER_FLOW).get(o.status, o.status), "notes": o.notes,
            "late": bool(o.due_at and as_utc(o.due_at) < now and o.status not in ("shipped", "completed", "cancelled")),
            "created_at": o.created_at.isoformat(), "completed_at": o.completed_at.isoformat() if o.completed_at else None}


@router.get("/orders/flow")
def order_flow(user: User = Depends(require("orders.view"))):
    return [{"status": s, "label": label} for s, label in ORDER_FLOW]


@router.get("/orders")
def list_orders(status: str | None = None, late: bool = False, q: str | None = None,
                user: User = Depends(require("orders.view")), db: Session = Depends(get_db)):
    query = org_select(Order, user).order_by(Order.created_at.desc()).limit(1000)
    if status:
        query = query.where(Order.status.in_(status.split(",")))
    if q:
        query = query.where((Order.customer.ilike(f"%{q}%")) | (Order.code.ilike(f"%{q}%")))
    products = {p.id: p for p in db.scalars(org_select(Product, user))}
    rows = [order_out(o, products) for o in db.scalars(query)]
    return [r for r in rows if r["late"]] if late else rows


@router.post("/orders")
def create_order(body: OrderIn, request: Request, user: User = Depends(require("orders.manage")), db: Session = Depends(get_db)):
    product = get_owned(db, Product, body.product_id, user) if body.product_id else None
    code = body.code
    if not code:
        n = (db.scalar(select(func.count()).select_from(Order).where(Order.organization_id == user.organization_id)) or 0) + 1
        code = f"PED-{utcnow():%y%m}-{n:04d}"
    if db.scalar(org_select(Order, user).where(Order.code == code)):
        raise HTTPException(409, "Código de pedido já existe.")
    o = Order(organization_id=user.organization_id, code=code, customer=body.customer, channel=body.channel,
              external_id=body.external_id, product_id=body.product_id, quantity=max(body.quantity, 1),
              material=body.material or (product.material_type if product else None),
              color=body.color or (product.color if product else None),
              file_id=body.file_id or (product.file_id if product else None), due_at=body.due_at,
              priority=min(max(body.priority, 1), 5), notes=body.notes,
              sale_price=body.sale_price if body.sale_price is not None else (product.sale_price * body.quantity if product else None))
    if product:
        e = product_unit_economics(db, db.get(Organization, user.organization_id), product)
        o.estimated_cost = round(e["production_cost"] * o.quantity, 2)
    db.add(o)
    db.flush()
    db.add(OrderStatusLog(order_id=o.id, status=o.status, user_id=user.id))
    audit(db, user.organization_id, "order.created", user_id=user.id, entity="order", entity_id=o.id, request=request)
    db.commit()
    return order_out(o)


@router.get("/orders/{order_id}")
def get_order(order_id: str, user: User = Depends(require("orders.view")), db: Session = Depends(get_db)):
    o = get_owned(db, Order, order_id, user)
    products = {o.product_id: db.get(Product, o.product_id)} if o.product_id else {}
    d = order_out(o, products)
    d["log"] = [{"status": s.status, "ts": s.ts.isoformat()} for s in db.scalars(
        select(OrderStatusLog).where(OrderStatusLog.order_id == o.id).order_by(OrderStatusLog.ts))]
    jobs = db.scalars(select(PrintJob).where(PrintJob.order_id == o.id)).all()
    d["jobs"] = [{"id": j.id, "name": j.name, "status": j.status, "printer_id": j.printer_id, "progress": j.progress} for j in jobs]
    d["batches"] = [{"id": b.id, "code": b.code, "quantity": b.quantity, "status": b.status}
                    for b in db.scalars(select(ProductionBatch).where(ProductionBatch.order_id == o.id))]
    if has_permission(user, "finance.view"):
        d["actual_cost"] = round(float(db.scalar(select(func.coalesce(func.sum(Cost.amount), 0)).where(Cost.order_id == o.id)) or 0), 2)
    return d


@router.patch("/orders/{order_id}")
def update_order(order_id: str, body: OrderPatch, user: User = Depends(require("orders.manage")), db: Session = Depends(get_db)):
    o = get_owned(db, Order, order_id, user)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(o, k, v)
    db.commit()
    return order_out(o)


@router.post("/orders/{order_id}/status")
def set_order_status(order_id: str, body: StatusIn, request: Request, user: User = Depends(require("orders.manage")),
                     db: Session = Depends(get_db)):
    o = get_owned(db, Order, order_id, user)
    if body.status not in ORDER_STATUSES:
        raise HTTPException(422, "Status inválido.")
    o.status = body.status
    if body.status == "completed":
        o.completed_at = utcnow()
    db.add(OrderStatusLog(order_id=o.id, status=body.status, user_id=user.id))
    audit(db, user.organization_id, "order.status", user_id=user.id, entity="order", entity_id=o.id,
          details={"status": body.status}, request=request)
    db.commit()
    return order_out(o)


# --------------------------------------------------------------------------- lotes e unidades
@router.get("/batches")
def list_batches(user: User = Depends(require("production.view")), db: Session = Depends(get_db)):
    out = []
    products = {p.id: p.name for p in db.scalars(org_select(Product, user))}
    for b in db.scalars(org_select(ProductionBatch, user).order_by(ProductionBatch.created_at.desc()).limit(300)):
        counts = dict(db.execute(select(ProductionUnit.status, func.count()).where(ProductionUnit.batch_id == b.id)
                                 .group_by(ProductionUnit.status)).all())
        out.append({"id": b.id, "code": b.code, "product": products.get(b.product_id), "product_id": b.product_id,
                    "order_id": b.order_id, "quantity": b.quantity, "status": b.status, "units": counts,
                    "created_at": b.created_at.isoformat()})
    return out


@router.post("/batches")
def create_batch(body: BatchIn, request: Request, user: User = Depends(require("production.manage")),
                 db: Session = Depends(get_db)):
    """Cria um lote com unidades rastreáveis e (opcionalmente) os trabalhos de impressão necessários."""
    from .queue import JobIn, create_jobs

    if not 1 <= body.quantity <= 5000:
        raise HTTPException(422, "Quantidade inválida.")
    product = get_owned(db, Product, body.product_id, user) if body.product_id else None
    order = get_owned(db, Order, body.order_id, user) if body.order_id else None
    if product is None and order is not None and order.product_id:
        product = db.get(Product, order.product_id)
    n = (db.scalar(select(func.count()).select_from(ProductionBatch).where(
        ProductionBatch.organization_id == user.organization_id)) or 0) + 1
    code = f"LOTE-{utcnow():%y%m%d}-{n:03d}"
    b = ProductionBatch(organization_id=user.organization_id, code=code, product_id=product.id if product else None,
                        order_id=order.id if order else None, quantity=body.quantity, status="planned")
    db.add(b)
    db.flush()
    for i in range(body.quantity):
        db.add(ProductionUnit(organization_id=user.organization_id, batch_id=b.id, serial=f"{code}-{i + 1:04d}"))
    jobs = []
    if body.create_jobs and product is not None:
        upp = max(product.units_per_plate or 1, 1)
        plates = -(-body.quantity // upp)
        db.commit()
        jobs = create_jobs(JobIn(product_id=product.id, order_id=order.id if order else None, batch_id=b.id,
                                 quantity=plates, priority=body.priority, due_at=body.due_at or (order.due_at if order else None),
                                 material=order.material if order else None, color=order.color if order else None),
                           request, user, db)
        b.status = "in_progress"
        if order is not None and order.status in ("received", "waiting"):
            order.status = "queued"
            db.add(OrderStatusLog(order_id=order.id, status="queued", user_id=user.id))
    audit(db, user.organization_id, "batch.created", user_id=user.id, entity="batch", entity_id=b.id,
          details={"quantity": body.quantity, "jobs": len(jobs)}, request=request)
    db.commit()
    return {"id": b.id, "code": code, "jobs": jobs}


@router.get("/batches/{batch_id}/units")
def batch_units(batch_id: str, user: User = Depends(require("production.view")), db: Session = Depends(get_db)):
    b = get_owned(db, ProductionBatch, batch_id, user)
    units = db.scalars(select(ProductionUnit).where(ProductionUnit.batch_id == b.id).order_by(ProductionUnit.serial)).all()
    hist = {h.id: h for h in db.scalars(select(PrintHistory).where(PrintHistory.id.in_([u.history_id for u in units if u.history_id])))} if units else {}
    return [{"id": u.id, "serial": u.serial, "status": u.status, "printer_id": u.printer_id, "spool_id": u.spool_id,
             "printed_at": hist[u.history_id].ended_at.isoformat() if u.history_id in hist and hist[u.history_id].ended_at else None}
            for u in units]


@router.patch("/units/{unit_id}")
def update_unit(unit_id: str, body: UnitPatch, user: User = Depends(require("production.manage")), db: Session = Depends(get_db)):
    u = get_owned(db, ProductionUnit, unit_id, user)
    if body.status not in ("pending", "printed", "approved", "rejected", "packed", "shipped"):
        raise HTTPException(422, "Status inválido.")
    u.status = body.status
    db.commit()
    return {"ok": True}


@router.get("/trace/{serial}")
def trace(serial: str, user: User = Depends(require("production.view")), db: Session = Depends(get_db)):
    """Rastreabilidade: de uma unidade até lote, pedido, impressora, execução e bobina."""
    u = db.scalar(org_select(ProductionUnit, user).where(ProductionUnit.serial == serial))
    if u is None:
        raise HTTPException(404, "Unidade não encontrada")
    b = db.get(ProductionBatch, u.batch_id)
    h = db.get(PrintHistory, u.history_id) if u.history_id else None
    from ..models import FilamentSpool, Printer

    sp = db.get(FilamentSpool, u.spool_id) if u.spool_id else None
    pr = db.get(Printer, u.printer_id) if u.printer_id else None
    o = db.get(Order, b.order_id) if b and b.order_id else None
    return {"serial": u.serial, "status": u.status, "batch": b.code if b else None, "order": o.code if o else None,
            "customer": o.customer if o else None, "printer": pr.name if pr else None,
            "print": {"file": h.file_name, "started_at": h.started_at.isoformat(),
                      "ended_at": h.ended_at.isoformat() if h.ended_at else None, "outcome": h.outcome} if h else None,
            "spool": {"code": sp.code, "lot": sp.lot, "material": f"{sp.material.type} {sp.material.color}",
                      "supplier": sp.supplier} if sp else None}
