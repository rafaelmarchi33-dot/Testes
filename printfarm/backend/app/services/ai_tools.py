"""Ferramentas internas consultadas pelo M2M AI Factory.

Todas as respostas são calculadas a partir do banco de dados — o assistente não tem outra
fonte. Ações físicas nunca são executadas aqui: ``propose_*`` cria pedidos de aprovação.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import as_utc, utcnow
from ..models import (
    AIAction, AIAlert, Order, Organization, Printer, PrintHistory, PrintJob, PrintQueue, Product,
)
from . import analytics
from .costing import product_unit_economics, simulate_production
from .notify import notify
from .scheduler import assign_queue

ACTIONS_ALLOWED = {"pause_print", "resume_print", "cancel_print"}


def _printer_row(p: Printer) -> dict:
    st = p.state or {}
    return {
        "id": p.id, "name": p.name, "model": f"{p.brand} {p.model}", "status": p.status, "connection": p.connection,
        "progress_pct": st.get("progress"), "remaining_min": round(st["remaining_s"] / 60) if st.get("remaining_s") else None,
        "file": st.get("file") or st.get("job_name"), "material": p.loaded_material, "color": p.loaded_color,
        "nozzle_temp": st.get("nozzle_temp"), "bed_temp": st.get("bed_temp"),
        "last_seen": p.last_seen_at.isoformat() if p.last_seen_at else None,
    }


def find_printer(db: Session, org_id: str, ref: str) -> Printer | None:
    p = db.get(Printer, ref)
    if p and p.organization_id == org_id:
        return p
    return db.scalar(select(Printer).where(Printer.organization_id == org_id, Printer.name.ilike(f"%{ref}%")).limit(1))


def fleet_status(db, org_id, status: str | None = None):
    q = select(Printer).where(Printer.organization_id == org_id).order_by(Printer.name)
    rows = [_printer_row(p) for p in db.scalars(q)]
    if status:
        rows = [r for r in rows if r["status"] == status]
    return {"printers": rows, "count": len(rows),
            "note": "Status vindo da última telemetria recebida pelo gateway." if rows else "Nenhuma impressora cadastrada."}


def printer_details(db, org_id, printer: str):
    p = find_printer(db, org_id, printer)
    if p is None:
        return {"error": f"Impressora '{printer}' não encontrada."}
    hist = db.scalars(select(PrintHistory).where(PrintHistory.printer_id == p.id)
                      .order_by(PrintHistory.started_at.desc()).limit(5)).all()
    alerts = db.scalars(select(AIAlert).where(AIAlert.printer_id == p.id, AIAlert.status == "open")).all()
    return {"printer": _printer_row(p), "commands_enabled": p.commands_validated,
            "recent_prints": [{"file": h.file_name, "outcome": h.outcome, "started": h.started_at.isoformat(),
                               "hours": round((h.print_seconds or 0) / 3600, 2)} for h in hist],
            "open_alerts": [{"title": a.title, "level": a.level, "confidence": a.confidence} for a in alerts],
            "total_hours": round((p.total_print_seconds or 0) / 3600, 1), "cycles": p.total_cycles}


def finishing_soon(db, org_id):
    rows = [r for r in fleet_status(db, org_id)["printers"] if r["status"] in ("printing", "paused")]
    rows.sort(key=lambda r: (r["remaining_min"] is None, r["remaining_min"] or 0))
    now = utcnow()
    for r in rows:
        if r["remaining_min"] is not None:
            r["eta"] = (now + timedelta(minutes=r["remaining_min"])).isoformat()
    return {"printing": rows, "basis": "tempo restante informado pela impressora"}


def filament_consumption(db, org_id, period: str = "today", tz: str = "America/Sao_Paulo"):
    s = analytics.series(db, org_id, tz, period)
    total = sum(m["grams"] for m in s["by_material"])
    return {"period": period, "total_grams": round(total, 1), "by_material": s["by_material"],
            "basis": "estimado pelo slicer × progresso (balança não integrada)"}


def printer_problems(db, org_id, days: int = 30):
    since = utcnow() - timedelta(days=days)
    out = defaultdict(lambda: {"failures": 0, "alerts": 0, "jobs": 0})
    names = {p.id: p.name for p in db.scalars(select(Printer).where(Printer.organization_id == org_id))}
    for pid, outcome, n in db.execute(select(PrintHistory.printer_id, PrintHistory.outcome, func.count()).where(
            PrintHistory.organization_id == org_id, PrintHistory.started_at >= since)
            .group_by(PrintHistory.printer_id, PrintHistory.outcome)):
        out[pid]["jobs"] += n
        if outcome in ("failed", "interrupted"):
            out[pid]["failures"] += n
    for pid, n in db.execute(select(AIAlert.printer_id, func.count()).where(
            AIAlert.organization_id == org_id, AIAlert.created_at >= since, AIAlert.false_positive.is_not(True))
            .group_by(AIAlert.printer_id)):
        if pid:
            out[pid]["alerts"] += n
    rows = [{"printer": names.get(pid, pid), **d,
             "failure_rate_pct": round(d["failures"] / d["jobs"] * 100, 1) if d["jobs"] else None}
            for pid, d in out.items()]
    rows.sort(key=lambda r: (-(r["failures"]), -(r["alerts"])))
    return {"days": days, "ranking": rows}


def product_profitability(db, org_id):
    org = db.get(Organization, org_id)
    rows = []
    for p in db.scalars(select(Product).where(Product.organization_id == org_id, Product.active.is_(True))):
        e = product_unit_economics(db, org, p)
        rows.append({"product": p.name, "sale_price": e["sale_price"], "production_cost": e["production_cost"],
                     "contribution_margin": e["contribution_margin"], "net_profit": e["net_profit"],
                     "net_margin_pct": e["net_margin_pct"], "warnings": e["warnings"]})
    rows.sort(key=lambda r: -(r["net_profit"] or 0))
    return {"products": rows, "basis": "estimado por unidade com os parâmetros de custo configurados"}


def capacity_forecast(db, org_id, hours: float = 24):
    printers = db.scalars(select(Printer).where(Printer.organization_id == org_id,
                                                Printer.maintenance_mode.is_(False))).all()
    usable = [p for p in printers if p.connection == "online"]
    free_h = 0.0
    for p in usable:
        rem = ((p.state or {}).get("remaining_s") or 0) / 3600 if p.status in ("printing", "paused") else 0
        free_h += max(hours - rem, 0)
    queue = db.scalars(select(PrintJob).join(PrintQueue, PrintQueue.job_id == PrintJob.id).where(
        PrintJob.organization_id == org_id, PrintJob.status.in_(["queued", "assigned"]))
        .order_by(PrintQueue.position)).all()
    cum, fits, units = 0.0, [], 0
    for j in queue:
        h = (j.estimated_seconds or 0) / 3600
        if not h:
            continue
        if cum + h <= free_h:
            cum += h
            fits.append(j.name)
            units += j.units_per_plate or 1
    return {"horizon_hours": hours, "online_printers": len(usable), "free_machine_hours": round(free_h, 1),
            "queued_jobs": len(queue), "jobs_that_fit": fits, "units_that_fit": units,
            "note": "Considera somente trabalhos com tempo estimado; não inclui troca de placa/falhas."}


def queue_overview(db, org_id):
    rows = db.execute(select(PrintQueue, PrintJob).join(PrintJob, PrintJob.id == PrintQueue.job_id).where(
        PrintQueue.organization_id == org_id).order_by(PrintQueue.position)).all()
    return {"queue": [{"position": q.position, "job": j.name, "status": j.status, "priority": j.priority,
                       "material": j.material, "color": j.color,
                       "due": j.due_at.isoformat() if j.due_at else None,
                       "estimated_h": round((j.estimated_seconds or 0) / 3600, 2), "valid": (j.validation or {}).get("ok")}
                      for q, j in rows]}


def late_orders(db, org_id):
    now = utcnow()
    orders = db.scalars(select(Order).where(Order.organization_id == org_id,
                                            Order.status.in_(analytics.OPEN_ORDER), Order.due_at.is_not(None))).all()
    late = [o for o in orders if as_utc(o.due_at) < now]
    jobs = db.scalars(select(PrintJob).where(PrintJob.organization_id == org_id, PrintJob.due_at.is_not(None),
                                             PrintJob.status.in_(["draft", "queued", "assigned", "printing", "paused"]))).all()
    return {"late_orders": [{"code": o.code, "customer": o.customer, "status": o.status, "due": o.due_at.isoformat(),
                             "units_done": o.units_done, "quantity": o.quantity} for o in late],
            "late_jobs": [{"job": j.name, "status": j.status, "due": j.due_at.isoformat()}
                          for j in jobs if as_utc(j.due_at) < now]}


def production_cost(db, org_id, product: str, quantity: int):
    org = db.get(Organization, org_id)
    p = db.scalar(select(Product).where(Product.organization_id == org_id, or_(
        Product.id == product, Product.name.ilike(f"%{product}%"), Product.sku == product)).limit(1))
    if p is None:
        return {"error": f"Produto '{product}' não encontrado."}
    return {"product": p.name, **simulate_production(db, org, p, int(quantity))}


def stock_levels(db, org_id):
    return {"stock": analytics.stock_summary(db, org_id)}


def propose_distribution(db, org_id, conversation_id: str | None = None):
    plan = assign_queue(db, org_id, dry_run=True)
    ids = []
    for a in plan:
        act = AIAction(organization_id=org_id, conversation_id=conversation_id, action="dispatch_job",
                       params={"job_id": a["job_id"], "printer_id": a["printer_id"]}, rationale=a["reason_text"])
        db.add(act)
        db.flush()
        ids.append(act.id)
    if ids:
        notify(db, org_id, "ai_action_pending", f"{len(ids)} envio(s) sugerido(s) pela IA aguardando aprovação",
               link="/ia?tab=actions")
    return {"proposed": [dict(a, action_id=i) for a, i in zip(plan, ids)],
            "note": "Nenhum trabalho foi enviado: aprove cada ação na aba Ações da IA." if plan else
                    "Nenhuma combinação válida (verifique validação dos trabalhos, material carregado e impressoras livres)."}


def propose_printer_action(db, org_id, printer: str, action: str, reason: str, conversation_id: str | None = None):
    if action not in ACTIONS_ALLOWED:
        return {"error": f"Ação não permitida: {action}"}
    p = find_printer(db, org_id, printer)
    if p is None:
        return {"error": f"Impressora '{printer}' não encontrada."}
    act = AIAction(organization_id=org_id, conversation_id=conversation_id, action=action,
                   params={"printer_id": p.id}, rationale=reason[:1000])
    db.add(act)
    db.flush()
    notify(db, org_id, "ai_action_pending", f"IA sugere {action} em {p.name}", reason[:300], link="/ia?tab=actions")
    return {"action_id": act.id, "status": "pending", "note": "Aguardando aprovação humana."}


TOOLS = {
    "fleet_status": (fleet_status, "Lista impressoras com status, progresso, tempo restante, arquivo e material.",
                     {"status": {"type": "string", "description": "Filtro opcional: printing, idle, paused, offline, error, maintenance, finished"}}),
    "printer_details": (printer_details, "Detalhes de uma impressora (nome ou id): estado, últimas impressões e alertas.",
                        {"printer": {"type": "string"}}),
    "finishing_soon": (finishing_soon, "Impressões em andamento ordenadas pela conclusão prevista.", {}),
    "filament_consumption": (filament_consumption, "Consumo de filamento por material no período.",
                             {"period": {"type": "string", "enum": ["today", "7d", "30d", "90d"]}}),
    "printer_problems": (printer_problems, "Ranking de falhas e alertas por impressora.", {"days": {"type": "integer"}}),
    "product_profitability": (product_profitability, "Custo, margem de contribuição e lucro estimado por produto.", {}),
    "capacity_forecast": (capacity_forecast, "Capacidade de produção no horizonte (horas) frente à fila.",
                          {"hours": {"type": "number"}}),
    "queue_overview": (queue_overview, "Fila de impressão atual.", {}),
    "late_orders": (late_orders, "Pedidos e trabalhos atrasados.", {}),
    "production_cost": (production_cost, "Simula custo, tempo, material, máquinas e lucro para N unidades de um produto.",
                        {"product": {"type": "string"}, "quantity": {"type": "integer"}}),
    "stock_levels": (stock_levels, "Estoque de filamento por material/cor (disponível, reservado, baixo).", {}),
    "propose_distribution": (propose_distribution, "Calcula a distribuição dos próximos trabalhos entre máquinas livres e "
                             "cria ações PENDENTES de aprovação (não envia nada).", {}),
    "propose_printer_action": (propose_printer_action, "Cria pedido de aprovação para pausar/retomar/cancelar uma impressão.",
                               {"printer": {"type": "string"}, "action": {"type": "string", "enum": sorted(ACTIONS_ALLOWED)},
                                "reason": {"type": "string"}}),
}
REQUIRED = {"printer_details": ["printer"], "production_cost": ["product", "quantity"],
            "propose_printer_action": ["printer", "action", "reason"]}


def tool_definitions() -> list[dict]:
    defs = []
    for name, (_, desc, props) in TOOLS.items():
        defs.append({"name": name, "description": desc,
                     "input_schema": {"type": "object", "properties": props, "required": REQUIRED.get(name, []),
                                      "additionalProperties": False}})
    return defs


def run_tool(db: Session, org_id: str, name: str, args: dict, conversation_id: str | None = None, tz: str | None = None):
    fn = TOOLS[name][0]
    args = dict(args or {})
    if name in ("propose_distribution", "propose_printer_action"):
        args["conversation_id"] = conversation_id
    if name == "filament_consumption" and tz:
        args["tz"] = tz
    return fn(db, org_id, **args)
