"""Manutenção preventiva por horas de impressão, ciclos ou dias."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import as_utc, utcnow
from ..models import MaintenancePlan, MaintenanceRecord, Printer

DEFAULT_PLANS = [
    # (nome, marca, modelo, tipo, horas, ciclos, dias, instruções)
    ("Limpeza da mesa PEI e verificação de adesão", "Bambu Lab", None, "limpeza", 50, None, 7,
     "Lavar a placa com água e detergente neutro; secar sem tocar a superfície."),
    ("Lubrificação dos eixos e fusos", "Bambu Lab", "A1", "lubrificacao", 200, None, 90,
     "Use a graxa indicada pela Bambu Lab nos trilhos lineares e fuso Z."),
    ("Limpeza do bico e verificação do hotend", "Bambu Lab", None, "limpeza", 300, None, None,
     "Executar cold pull e checar vazamentos no hotend."),
    ("Inspeção de correias e tensionamento", None, None, "revisao", 500, None, 180, "Conferir tensão e desgaste."),
    ("Troca preventiva do bico", None, None, "troca", 1000, None, None, "Trocar o bico; registrar o custo da peça."),
]


def seed_default_plans(db: Session, org_id: str):
    if db.scalar(select(MaintenancePlan.id).where(MaintenancePlan.organization_id == org_id).limit(1)):
        return
    for name, brand, model, ttype, hours, cycles, days, instr in DEFAULT_PLANS:
        db.add(MaintenancePlan(organization_id=org_id, name=name, brand=brand, model=model, task_type=ttype,
                               every_hours=hours, every_cycles=cycles, every_days=days, instructions=instr))


def applies(plan: MaintenancePlan, p: Printer) -> bool:
    if plan.printer_id:
        return plan.printer_id == p.id
    if plan.brand and plan.brand != p.brand:
        return False
    if plan.model and plan.model != p.model:
        return False
    return True


def due_items(db: Session, org_id: str) -> list[dict]:
    plans = db.scalars(select(MaintenancePlan).where(MaintenancePlan.organization_id == org_id,
                                                     MaintenancePlan.active.is_(True))).all()
    printers = db.scalars(select(Printer).where(Printer.organization_id == org_id)).all()
    now = utcnow()
    out = []
    for p in printers:
        hours_now = (p.total_print_seconds or 0) / 3600
        for plan in plans:
            if not applies(plan, p):
                continue
            last = db.scalar(select(MaintenanceRecord).where(
                MaintenanceRecord.printer_id == p.id, MaintenanceRecord.plan_id == plan.id,
                MaintenanceRecord.status == "done").order_by(MaintenanceRecord.performed_at.desc()).limit(1))
            base_h = (last.hours_at or 0) if last else 0
            base_c = (last.cycles_at or 0) if last else 0
            base_t = as_utc(last.performed_at) if last and last.performed_at else as_utc(p.created_at)
            h_since = hours_now - base_h
            c_since = (p.total_cycles or 0) - base_c
            d_since = (now - base_t).days if base_t else 0
            reasons = []
            if plan.every_hours and h_since >= plan.every_hours:
                reasons.append(f"{h_since:.0f} h desde a última (limite {plan.every_hours:.0f} h)")
            if plan.every_cycles and c_since >= plan.every_cycles:
                reasons.append(f"{c_since} ciclos (limite {plan.every_cycles})")
            if plan.every_days and d_since >= plan.every_days:
                reasons.append(f"{d_since} dias (limite {plan.every_days})")
            progress = max(
                h_since / plan.every_hours if plan.every_hours else 0,
                c_since / plan.every_cycles if plan.every_cycles else 0,
                d_since / plan.every_days if plan.every_days else 0,
            )
            out.append({"printer_id": p.id, "printer": p.name, "plan_id": plan.id, "plan": plan.name,
                        "task_type": plan.task_type, "due": bool(reasons), "reasons": reasons,
                        "progress_pct": round(min(progress, 9.99) * 100, 1),
                        "hours_since": round(h_since, 1), "cycles_since": c_since, "days_since": d_since})
    return sorted(out, key=lambda x: -x["progress_pct"])
