"""FINANCIAL MANAGER, MAINTENANCE MANAGER e ANALYTICS."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db, utcnow
from ..security import has_permission
from ..deps import audit, get_owned, org_select, require
from ..models import (
    Cost, Expense, MaintenancePlan, MaintenanceRecord, Organization, Printer, Product, User,
)
from ..services import analytics
from ..services.costing import DEFAULT_PARAMS, org_params, simulate_production
from ..services.maintenance import due_items

router = APIRouter(prefix="/api", tags=["finance"])


class ParamsIn(BaseModel):
    kwh_price: float | None = None
    labor_hour_rate: float | None = None
    tax_pct: float | None = None
    marketplace_fee_pct: float | None = None
    changeover_minutes: float | None = None
    operating_hours_per_day: float | None = None
    failure_allowance_pct: float | None = None


class ExpenseIn(BaseModel):
    category: str
    description: str
    amount: float
    date: datetime
    printer_id: str | None = None
    recurring: bool = False


class SimIn(BaseModel):
    product_id: str
    quantity: int
    printer_ids: list[str] | None = None
    deadline: datetime | None = None


class PlanIn(BaseModel):
    name: str
    brand: str | None = None
    model: str | None = None
    printer_id: str | None = None
    task_type: str
    every_hours: float | None = None
    every_cycles: int | None = None
    every_days: int | None = None
    instructions: str | None = None
    active: bool = True


class RecordIn(BaseModel):
    printer_id: str
    plan_id: str | None = None
    task_type: str
    description: str
    cost: float = 0
    parts: str | None = None
    performed_at: datetime | None = None
    status: str = "done"


def _tz(db, user) -> str:
    return db.get(Organization, user.organization_id).timezone


# --------------------------------------------------------------------------- dashboard / analytics
@router.get("/dashboard")
def dashboard(period: str = "30d", start: str | None = None, end: str | None = None, printer_id: str | None = None,
              product_id: str | None = None, material: str | None = None,
              user: User = Depends(require("dashboard.view")), db: Session = Depends(get_db)):
    data = analytics.dashboard(db, user.organization_id, _tz(db, user), period, start, end, printer_id, product_id, material)
    if not has_permission(user, "finance.view"):
        data["kpis"].pop("estimated_cost", None)
    return data


@router.get("/analytics/series")
def series(period: str = "30d", group: str = "day", start: str | None = None, end: str | None = None,
           printer_id: str | None = None, product_id: str | None = None, material: str | None = None,
           user: User = Depends(require("reports.view")), db: Session = Depends(get_db)):
    return analytics.series(db, user.organization_id, _tz(db, user), period, start, end, group, printer_id, product_id, material)


@router.get("/analytics/profitability")
def profitability(period: str = "30d", start: str | None = None, end: str | None = None,
                  user: User = Depends(require("finance.view")), db: Session = Depends(get_db)):
    return analytics.profitability(db, user.organization_id, _tz(db, user), period, start, end)


# --------------------------------------------------------------------------- parâmetros e despesas
@router.get("/finance/params")
def get_params(user: User = Depends(require("finance.view")), db: Session = Depends(get_db)):
    org = db.get(Organization, user.organization_id)
    return {"params": org_params(org), "defaults": DEFAULT_PARAMS, "currency": org.currency}


@router.put("/finance/params")
def set_params(body: ParamsIn, request: Request, user: User = Depends(require("finance.manage")), db: Session = Depends(get_db)):
    org = db.get(Organization, user.organization_id)
    data = {k: v for k, v in body.model_dump().items() if v is not None}
    if any(v < 0 for v in data.values()):
        raise HTTPException(422, "Valores não podem ser negativos.")
    org.settings = dict(org.settings or {}, **data)
    audit(db, org.id, "finance.params", user_id=user.id, details=data, request=request)
    db.commit()
    return {"params": org_params(org)}


@router.get("/finance/expenses")
def list_expenses(user: User = Depends(require("finance.view")), db: Session = Depends(get_db)):
    return [{"id": e.id, "category": e.category, "description": e.description, "amount": e.amount,
             "date": e.date.isoformat(), "printer_id": e.printer_id, "recurring": e.recurring}
            for e in db.scalars(org_select(Expense, user).order_by(Expense.date.desc()).limit(1000))]


@router.post("/finance/expenses")
def create_expense(body: ExpenseIn, user: User = Depends(require("finance.manage")), db: Session = Depends(get_db)):
    e = Expense(organization_id=user.organization_id, **body.model_dump())
    db.add(e)
    db.commit()
    return {"id": e.id}


@router.delete("/finance/expenses/{expense_id}")
def delete_expense(expense_id: str, user: User = Depends(require("finance.manage")), db: Session = Depends(get_db)):
    db.delete(get_owned(db, Expense, expense_id, user))
    db.commit()
    return {"ok": True}


@router.get("/finance/summary")
def finance_summary(period: str = "30d", start: str | None = None, end: str | None = None,
                    user: User = Depends(require("finance.view")), db: Session = Depends(get_db)):
    """Faturamento, margem de contribuição e lucro líquido do período (separados)."""
    tz = _tz(db, user)
    s, e = analytics.period_bounds(tz, period, start, end)
    prof = analytics.profitability(db, user.organization_id, tz, period, start, end)
    costs = dict(db.execute(select(Cost.category, func.sum(Cost.amount)).where(
        Cost.organization_id == user.organization_id, Cost.ts >= s, Cost.ts < e).group_by(Cost.category)).all())
    costs = {k: round(float(v or 0), 2) for k, v in costs.items()}
    expenses = float(db.scalar(select(func.coalesce(func.sum(Expense.amount), 0)).where(
        Expense.organization_id == user.organization_id, Expense.date >= s, Expense.date < e)) or 0)
    org = db.get(Organization, user.organization_id)
    params = org_params(org)
    revenue = prof["revenue"]
    taxes = revenue * params["tax_pct"] / 100
    variable = costs.get("filament", 0) + costs.get("energy", 0) + costs.get("packaging", 0) + taxes
    contribution = revenue - variable
    capacity = costs.get("depreciation", 0) + costs.get("maintenance", 0) + costs.get("labor", 0)
    net = contribution - capacity - expenses
    return {"period": {"start": s.isoformat(), "end": e.isoformat()}, "revenue": round(revenue, 2),
            "costs_by_category": costs, "taxes_estimated": round(taxes, 2), "variable_costs": round(variable, 2),
            "contribution_margin": round(contribution, 2), "capacity_costs": round(capacity, 2),
            "operating_expenses": round(expenses, 2), "net_profit": round(net, 2),
            "by_product": prof["by_product"], "cost_by_printer": prof["cost_by_printer"],
            "basis": {"revenue": "real (pedidos concluídos)", "costs": "estimated", "expenses": "real (lançadas)"}}


@router.post("/finance/simulate")
def simulate(body: SimIn, user: User = Depends(require("finance.view")), db: Session = Depends(get_db)):
    p = get_owned(db, Product, body.product_id, user)
    if not 1 <= body.quantity <= 100000:
        raise HTTPException(422, "Quantidade inválida.")
    return simulate_production(db, db.get(Organization, user.organization_id), p, body.quantity, body.printer_ids, body.deadline)


# --------------------------------------------------------------------------- manutenção
@router.get("/maintenance/plans")
def list_plans(user: User = Depends(require("maintenance.view")), db: Session = Depends(get_db)):
    return [{c.name: getattr(m, c.name) for c in MaintenancePlan.__table__.columns if c.name != "organization_id"}
            for m in db.scalars(org_select(MaintenancePlan, user).order_by(MaintenancePlan.name))]


@router.post("/maintenance/plans")
def create_plan(body: PlanIn, user: User = Depends(require("maintenance.manage")), db: Session = Depends(get_db)):
    if not (body.every_hours or body.every_cycles or body.every_days):
        raise HTTPException(422, "Defina ao menos um intervalo: horas, ciclos ou dias.")
    m = MaintenancePlan(organization_id=user.organization_id, **body.model_dump())
    db.add(m)
    db.commit()
    return {"id": m.id}


@router.patch("/maintenance/plans/{plan_id}")
def update_plan(plan_id: str, body: PlanIn, user: User = Depends(require("maintenance.manage")), db: Session = Depends(get_db)):
    m = get_owned(db, MaintenancePlan, plan_id, user)
    for k, v in body.model_dump().items():
        setattr(m, k, v)
    db.commit()
    return {"ok": True}


@router.delete("/maintenance/plans/{plan_id}")
def delete_plan(plan_id: str, user: User = Depends(require("maintenance.manage")), db: Session = Depends(get_db)):
    db.delete(get_owned(db, MaintenancePlan, plan_id, user))
    db.commit()
    return {"ok": True}


@router.get("/maintenance/due")
def maintenance_due(user: User = Depends(require("maintenance.view")), db: Session = Depends(get_db)):
    return due_items(db, user.organization_id)


@router.get("/maintenance/records")
def list_records(printer_id: str | None = None, user: User = Depends(require("maintenance.view")), db: Session = Depends(get_db)):
    q = org_select(MaintenanceRecord, user).order_by(MaintenanceRecord.created_at.desc()).limit(500)
    if printer_id:
        q = q.where(MaintenanceRecord.printer_id == printer_id)
    names = {p.id: p.name for p in db.scalars(org_select(Printer, user))}
    return [{"id": r.id, "printer_id": r.printer_id, "printer": names.get(r.printer_id), "plan_id": r.plan_id,
             "task_type": r.task_type, "description": r.description, "status": r.status, "cost": r.cost,
             "hours_at": r.hours_at, "cycles_at": r.cycles_at, "parts": r.parts,
             "performed_at": r.performed_at.isoformat() if r.performed_at else None,
             "created_at": r.created_at.isoformat()} for r in db.scalars(q)]


@router.post("/maintenance/records")
def create_record(body: RecordIn, request: Request, user: User = Depends(require("maintenance.manage")),
                  db: Session = Depends(get_db)):
    p = get_owned(db, Printer, body.printer_id, user)
    r = MaintenanceRecord(organization_id=user.organization_id, printer_id=p.id, plan_id=body.plan_id,
                          task_type=body.task_type, description=body.description, cost=body.cost, parts=body.parts,
                          status=body.status, performed_by=user.id if body.status == "done" else None,
                          performed_at=(body.performed_at or utcnow()) if body.status == "done" else None,
                          hours_at=round((p.total_print_seconds or 0) / 3600, 2), cycles_at=p.total_cycles)
    db.add(r)
    if body.cost and body.status == "done":
        db.add(Cost(organization_id=user.organization_id, printer_id=p.id, category="maintenance", amount=body.cost,
                    basis="actual", details={"record": body.description}))
    audit(db, user.organization_id, "maintenance.record", user_id=user.id, entity="printer", entity_id=p.id,
          details={"task": body.task_type}, request=request)
    db.commit()
    return {"id": r.id}


@router.post("/maintenance/records/{record_id}/complete")
def complete_record(record_id: str, cost: float = 0, user: User = Depends(require("maintenance.manage")),
                    db: Session = Depends(get_db)):
    r = get_owned(db, MaintenanceRecord, record_id, user)
    p = db.get(Printer, r.printer_id)
    r.status, r.performed_at, r.performed_by = "done", utcnow(), user.id
    r.hours_at, r.cycles_at = round((p.total_print_seconds or 0) / 3600, 2), p.total_cycles
    if cost:
        r.cost = cost
        db.add(Cost(organization_id=user.organization_id, printer_id=p.id, category="maintenance", amount=cost,
                    basis="actual", details={"record": r.description}))
    db.commit()
    return {"ok": True}


@router.get("/maintenance/stats")
def maintenance_stats(user: User = Depends(require("maintenance.view")), db: Session = Depends(get_db),
                      days: int = Query(365, le=3650)):
    out = []
    for p in db.scalars(org_select(Printer, user)):
        recs = db.scalars(select(MaintenanceRecord).where(MaintenanceRecord.printer_id == p.id,
                                                          MaintenanceRecord.status == "done")).all()
        out.append({"printer_id": p.id, "printer": p.name, "hours": round((p.total_print_seconds or 0) / 3600, 1),
                    "cycles": p.total_cycles, "records": len(recs), "maintenance_cost": round(sum(r.cost for r in recs), 2)})
    return out
