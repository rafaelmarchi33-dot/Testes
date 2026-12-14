"""Indicadores e séries históricas — somente a partir de dados gravados (histórico real).

Cada indicador informa sua base: "real" (observado pela telemetria/cadastro) ou
"estimated" (derivado de estimativas do slicer, custos parametrizados etc.).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import as_utc, utcnow
from ..models import (
    AIAlert, Cost, FilamentSpool, Gateway, Order, Printer, PrintHistory, PrintJob, Product, SpoolConsumption,
)

OPEN_ORDER = ["received", "waiting", "queued", "printing", "printed", "inspection", "packing", "ready"]


def local_day_start(tz: str, days_ago: int = 0) -> datetime:
    now = datetime.now(ZoneInfo(tz))
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_ago)
    return start.astimezone(ZoneInfo("UTC"))


def period_bounds(tz: str, period: str, start: str | None = None, end: str | None = None) -> tuple[datetime, datetime]:
    now = utcnow()
    if period == "custom" and start:
        s = datetime.fromisoformat(start).replace(tzinfo=ZoneInfo(tz)).astimezone(ZoneInfo("UTC"))
        e = (datetime.fromisoformat(end).replace(tzinfo=ZoneInfo(tz)) + timedelta(days=1)).astimezone(ZoneInfo("UTC")) if end else now
        return s, e
    days = {"today": 0, "7d": 6, "30d": 29, "90d": 89, "365d": 364}.get(period, 29)
    return local_day_start(tz, days), now


def _hist_filter(q, org_id, s, e, printer_id=None, product_id=None, material=None):
    q = q.where(PrintHistory.organization_id == org_id, PrintHistory.started_at >= s, PrintHistory.started_at < e)
    if printer_id:
        q = q.where(PrintHistory.printer_id == printer_id)
    if material:
        q = q.where(PrintHistory.material == material)
    if product_id:
        q = q.join(PrintJob, PrintJob.id == PrintHistory.job_id).where(PrintJob.product_id == product_id)
    return q


def dashboard(db: Session, org_id: str, tz: str, period: str = "30d", start=None, end=None,
              printer_id=None, product_id=None, material=None) -> dict:
    s, e = period_bounds(tz, period, start, end)
    today = local_day_start(tz)
    printers = db.scalars(select(Printer).where(Printer.organization_id == org_id)).all()
    by_status: dict[str, int] = defaultdict(int)
    for p in printers:
        by_status[p.status] += 1
    online = sum(1 for p in printers if p.connection == "online")
    working = by_status["printing"] + by_status["paused"]
    available = sum(1 for p in printers if p.connection == "online" and p.status in ("idle", "finished")
                    and not p.maintenance_mode)
    hist = db.scalars(_hist_filter(select(PrintHistory), org_id, s, e, printer_id, product_id, material)).all()
    finished = [h for h in hist if h.outcome != "running"]
    success = [h for h in finished if h.outcome == "success"]
    failed = [h for h in finished if h.outcome in ("failed", "interrupted")]
    today_hist = [h for h in hist if as_utc(h.started_at) >= today or (h.ended_at and as_utc(h.ended_at) >= today)]
    consumption = db.scalar(select(func.coalesce(func.sum(SpoolConsumption.grams), 0)).where(
        SpoolConsumption.organization_id == org_id, SpoolConsumption.ts >= s, SpoolConsumption.ts < e)) or 0
    grams_est_hist = sum((h.grams_estimated or 0) * (1 if h.outcome == "success" else (h.progress or 0) / 100)
                         for h in finished if h.grams_estimated)
    cost_total = db.scalar(select(func.coalesce(func.sum(Cost.amount), 0)).where(
        Cost.organization_id == org_id, Cost.ts >= s, Cost.ts < e)) or 0
    now = utcnow()
    open_orders = db.scalars(select(Order).where(Order.organization_id == org_id, Order.status.in_(OPEN_ORDER))).all()
    late = [o for o in open_orders if o.due_at and as_utc(o.due_at) < now]
    month_start = local_day_start(tz, datetime.now(ZoneInfo(tz)).day - 1)
    month_units = db.scalar(select(func.coalesce(func.sum(PrintHistory.units), 0)).where(
        PrintHistory.organization_id == org_id, PrintHistory.outcome == "success",
        PrintHistory.ended_at >= month_start)) or 0
    gateways = db.scalars(select(Gateway).where(Gateway.organization_id == org_id, Gateway.status != "revoked")).all()
    open_alerts = db.scalar(select(func.count()).select_from(AIAlert).where(
        AIAlert.organization_id == org_id, AIAlert.status == "open")) or 0
    hours = sum(h.print_seconds or 0 for h in hist) / 3600
    span_h = max((e - s).total_seconds() / 3600, 1)
    return {
        "period": {"start": s.isoformat(), "end": e.isoformat(), "key": period},
        "has_data": bool(printers) or bool(hist),
        "kpis": {
            "printers_total": {"value": len(printers), "basis": "real"},
            "printers_online": {"value": online, "basis": "real"},
            "printers_offline": {"value": len(printers) - online, "basis": "real"},
            "printers_working": {"value": working, "basis": "real"},
            "printers_available": {"value": available, "basis": "real"},
            "jobs_running": {"value": sum(1 for h in hist if h.outcome == "running"), "basis": "real"},
            "jobs_done_today": {"value": sum(1 for h in today_hist if h.outcome == "success"), "basis": "real"},
            "jobs_failed": {"value": len(failed), "basis": "real"},
            "success_rate": {"value": round(len(success) / len(finished) * 100, 1) if finished else None, "basis": "real"},
            "print_hours": {"value": round(hours, 1), "basis": "real"},
            "filament_grams": {"value": round(float(consumption) or grams_est_hist, 1), "basis": "estimated"},
            "estimated_cost": {"value": round(float(cost_total), 2), "basis": "estimated"},
            "orders_pending": {"value": len(open_orders), "basis": "real"},
            "orders_late": {"value": len(late), "basis": "real"},
            "units_this_month": {"value": int(month_units), "basis": "real"},
            "utilization_pct": {"value": round(hours / (span_h * max(len(printers), 1)) * 100, 1) if printers else None,
                                "basis": "real"},
            "gateways_online": {"value": sum(1 for g in gateways if g.status == "online"), "basis": "real"},
            "gateways_total": {"value": len(gateways), "basis": "real"},
            "open_alerts": {"value": open_alerts, "basis": "real"},
        },
        "status_breakdown": dict(by_status),
    }


def series(db: Session, org_id: str, tz: str, period: str = "30d", start=None, end=None, group: str = "day",
           printer_id=None, product_id=None, material=None) -> dict:
    s, e = period_bounds(tz, period, start, end)
    zone = ZoneInfo(tz)
    hist = db.scalars(_hist_filter(select(PrintHistory), org_id, s, e, printer_id, product_id, material)).all()

    def bucket(dt: datetime) -> str:
        d = as_utc(dt).astimezone(zone)
        if group == "week":
            iso = d.isocalendar()
            return f"{iso.year}-S{iso.week:02d}"
        if group == "month":
            return d.strftime("%Y-%m")
        return d.strftime("%Y-%m-%d")

    prod: dict[str, dict] = defaultdict(lambda: {"success": 0, "failed": 0, "cancelled": 0, "units": 0, "hours": 0.0, "grams": 0.0})
    per_printer: dict[str, dict] = defaultdict(lambda: {"jobs": 0, "success": 0, "failed": 0, "hours": 0.0})
    per_material: dict[str, float] = defaultdict(float)
    for h in hist:
        b = prod[bucket(h.started_at)]
        if h.outcome == "success":
            b["success"] += 1
        elif h.outcome in ("failed", "interrupted"):
            b["failed"] += 1
        elif h.outcome == "cancelled":
            b["cancelled"] += 1
        b["units"] += h.units or 0
        b["hours"] += (h.print_seconds or 0) / 3600
        g = (h.grams_estimated or 0) * (1 if h.outcome == "success" else (h.progress or 0) / 100)
        b["grams"] += g
        per_material[h.material or "desconhecido"] += g
        pp = per_printer[h.printer_id]
        pp["jobs"] += 1
        pp["hours"] += (h.print_seconds or 0) / 3600
        pp["success"] += h.outcome == "success"
        pp["failed"] += h.outcome in ("failed", "interrupted")
    names = {p.id: p.name for p in db.scalars(select(Printer).where(Printer.organization_id == org_id))}
    span_h = max((e - s).total_seconds() / 3600, 1)
    costs = db.execute(select(Cost.product_id, Cost.category, func.sum(Cost.amount)).where(
        Cost.organization_id == org_id, Cost.ts >= s, Cost.ts < e).group_by(Cost.product_id, Cost.category)).all()
    pnames = {p.id: p.name for p in db.scalars(select(Product).where(Product.organization_id == org_id))}
    cost_by_product: dict[str, dict] = defaultdict(lambda: defaultdict(float))
    for pid, cat, amount in costs:
        cost_by_product[pnames.get(pid, "Sem produto")][cat] += float(amount or 0)
    return {
        "production": [{"bucket": k, **{kk: round(vv, 2) if isinstance(vv, float) else vv for kk, vv in v.items()}}
                       for k, v in sorted(prod.items())],
        "by_printer": [{"printer_id": pid, "name": names.get(pid, pid), **{k: round(v, 2) for k, v in d.items()},
                        "utilization_pct": round(d["hours"] / span_h * 100, 1)} for pid, d in per_printer.items()],
        "by_material": [{"material": m, "grams": round(g, 1)} for m, g in sorted(per_material.items(), key=lambda x: -x[1])],
        "cost_by_product": [{"product": k, **{c: round(v, 2) for c, v in d.items()}, "total": round(sum(d.values()), 2)}
                            for k, d in cost_by_product.items()],
        "basis": {"production": "real", "grams": "estimated", "costs": "estimated"},
    }


def profitability(db: Session, org_id: str, tz: str, period: str = "30d", start=None, end=None) -> dict:
    """Faturamento real dos pedidos concluídos x custos apurados das execuções."""
    s, e = period_bounds(tz, period, start, end)
    orders = db.scalars(select(Order).where(Order.organization_id == org_id, Order.completed_at >= s,
                                            Order.completed_at < e)).all()
    pnames = {p.id: p for p in db.scalars(select(Product).where(Product.organization_id == org_id))}
    by_product: dict[str, dict] = defaultdict(lambda: {"revenue": 0.0, "cost": 0.0, "units": 0})
    for o in orders:
        key = pnames[o.product_id].name if o.product_id in pnames else "Sem produto"
        by_product[key]["revenue"] += o.sale_price or 0
        by_product[key]["units"] += o.quantity
    order_ids = [o.id for o in orders]
    if order_ids:
        for oid, amount in db.execute(select(Cost.order_id, func.sum(Cost.amount)).where(
                Cost.order_id.in_(order_ids)).group_by(Cost.order_id)).all():
            o = next(x for x in orders if x.id == oid)
            key = pnames[o.product_id].name if o.product_id in pnames else "Sem produto"
            by_product[key]["cost"] += float(amount or 0)
    by_printer = db.execute(select(Cost.printer_id, func.sum(Cost.amount)).where(
        Cost.organization_id == org_id, Cost.ts >= s, Cost.ts < e).group_by(Cost.printer_id)).all()
    names = {p.id: p.name for p in db.scalars(select(Printer).where(Printer.organization_id == org_id))}
    revenue = sum(v["revenue"] for v in by_product.values())
    cost = sum(v["cost"] for v in by_product.values())
    return {
        "revenue": round(revenue, 2), "production_cost": round(cost, 2), "gross_result": round(revenue - cost, 2),
        "by_product": [{"product": k, **{kk: round(vv, 2) for kk, vv in v.items()},
                        "margin": round(v["revenue"] - v["cost"], 2)} for k, v in by_product.items()],
        "cost_by_printer": [{"printer": names.get(pid, "—"), "cost": round(float(a or 0), 2)} for pid, a in by_printer],
        "basis": {"revenue": "real (pedidos concluídos)", "cost": "estimated (parâmetros de custo)"},
    }


def stock_summary(db: Session, org_id: str) -> list[dict]:
    rows = db.scalars(select(FilamentSpool).where(FilamentSpool.organization_id == org_id,
                                                  FilamentSpool.status.in_(["stock", "loaded"]))).all()
    agg: dict[tuple, dict] = {}
    for s in rows:
        key = (s.material.type, s.material.color, s.material.brand, s.material_id)
        a = agg.setdefault(key, {"type": key[0], "color": key[1], "brand": key[2], "material_id": key[3],
                                 "remaining_grams": 0.0, "reserved_grams": 0.0, "spools": 0,
                                 "low_stock_grams": s.material.low_stock_grams})
        a["remaining_grams"] += s.remaining_grams
        a["reserved_grams"] += s.reserved_grams or 0
        a["spools"] += 1
    out = []
    for a in agg.values():
        a["available_grams"] = round(a["remaining_grams"] - a["reserved_grams"], 1)
        a["low"] = a["available_grams"] <= a["low_stock_grams"]
        out.append(a)
    return sorted(out, key=lambda x: (x["type"], x["color"]))
