"""Custos, rentabilidade e simulador de produção.

Definições usadas em toda a plataforma:
- Faturamento: preço de venda × unidades.
- Custos variáveis: filamento, energia, embalagem, taxa de marketplace, impostos, outros diretos.
- Margem de contribuição: faturamento − custos variáveis.
- Custos de capacidade alocados: depreciação da máquina, manutenção por hora e mão de obra.
- Lucro líquido estimado: margem de contribuição − custos de capacidade alocados
  (despesas fixas do período — aluguel, internet etc. — são tratadas no relatório financeiro).
"""
from __future__ import annotations

import math
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import utcnow
from ..models import FilamentSpool, Material, Organization, Printer, Product

DEFAULT_PARAMS = {
    "kwh_price": 0.95,  # R$/kWh — configurável em Configurações
    "labor_hour_rate": 25.0,  # R$/h
    "tax_pct": 6.0,  # % sobre faturamento (ex.: Simples Nacional) — configurável
    "marketplace_fee_pct": 0.0,
    "changeover_minutes": 10.0,  # retirada da peça + limpeza da mesa entre placas
    "operating_hours_per_day": 24.0,
    "failure_allowance_pct": 5.0,  # margem de refugo no simulador
}


def org_params(org: Organization) -> dict:
    p = dict(DEFAULT_PARAMS)
    p.update({k: v for k, v in (org.settings or {}).items() if k in DEFAULT_PARAMS and v is not None})
    return p


def cost_per_gram(db: Session, org_id: str, material_type: str | None, color: str | None = None) -> tuple[float | None, str]:
    """Custo médio ponderado por grama com base nas bobinas cadastradas (dado real de compra)."""
    if not material_type:
        return None, "material não informado"
    q = (select(FilamentSpool).join(Material)
         .where(FilamentSpool.organization_id == org_id, Material.type == material_type,
                FilamentSpool.status != "archived", FilamentSpool.initial_grams > 0))
    spools = db.scalars(q).all()
    chosen = [s for s in spools if color and s.material.color.lower() == color.lower()] or spools
    if not chosen:
        return None, f"nenhuma bobina de {material_type} cadastrada"
    total_price = sum(s.price for s in chosen)
    total_g = sum(s.initial_grams for s in chosen)
    return (total_price / total_g if total_g else None), f"média de {len(chosen)} bobina(s)"


def machine_rates(printer: Printer | None, params: dict) -> dict:
    """Custos por hora de máquina."""
    if printer is None:
        return {"energy_per_hour": 0.15 * params["kwh_price"], "depreciation_per_hour": 0.0, "maintenance_per_hour": 0.0,
                "assumed": True}
    return {
        "energy_per_hour": (printer.power_watts or 0) / 1000.0 * params["kwh_price"],
        "depreciation_per_hour": (printer.purchase_price or 0) / max(printer.lifetime_hours or 1, 1),
        "maintenance_per_hour": printer.maintenance_cost_per_hour or 0.0,
        "assumed": False,
    }


def run_costs(printer: Printer | None, seconds: float, grams: float | None, cpg: float | None, params: dict) -> dict:
    hours = max(seconds, 0) / 3600.0
    rates = machine_rates(printer, params)
    return {
        "filament": round((grams or 0) * (cpg or 0), 4),
        "energy": round(hours * rates["energy_per_hour"], 4),
        "depreciation": round(hours * rates["depreciation_per_hour"], 4),
        "maintenance": round(hours * rates["maintenance_per_hour"], 4),
    }


def representative_printer(db: Session, org_id: str, product: Product) -> Printer | None:
    q = select(Printer).where(Printer.organization_id == org_id)
    printers = db.scalars(q).all()
    if product.compatible_models:
        printers = [p for p in printers if p.model in product.compatible_models] or printers
    return printers[0] if printers else None


def product_unit_economics(db: Session, org: Organization, product: Product, printer: Printer | None = None) -> dict:
    params = org_params(org)
    printer = printer or representative_printer(db, org.id, product)
    cpg, cpg_note = cost_per_gram(db, org.id, product.material_type, product.color)
    upp = max(product.units_per_plate or 1, 1)
    plate_seconds = (product.print_minutes_per_plate or 0) * 60
    unit_seconds = plate_seconds / upp
    rc = run_costs(printer, unit_seconds, product.grams_per_unit, cpg, params)
    labor = (product.labor_minutes_per_unit or 0) / 60.0 * params["labor_hour_rate"]
    price = product.sale_price or 0.0
    fee_pct = product.marketplace_fee_pct if product.marketplace_fee_pct is not None else params["marketplace_fee_pct"]
    fee = price * fee_pct / 100.0
    taxes = price * params["tax_pct"] / 100.0
    variable = rc["filament"] + rc["energy"] + product.packaging_cost + product.other_cost + fee + taxes
    capacity = rc["depreciation"] + rc["maintenance"] + labor
    contribution = price - variable
    net = contribution - capacity
    warnings = []
    if cpg is None:
        warnings.append(f"Custo do filamento não calculado: {cpg_note}.")
    if not product.print_minutes_per_plate:
        warnings.append("Tempo de impressão por placa não informado.")
    if printer is None:
        warnings.append("Nenhuma impressora cadastrada: energia estimada com 150 W, sem depreciação.")
    return {
        "product_id": product.id,
        "printer_used_for_rates": printer.name if printer else None,
        "cost_per_gram": cpg,
        "cost_per_gram_basis": cpg_note,
        "breakdown": {
            "filament": rc["filament"], "energy": rc["energy"], "depreciation": rc["depreciation"],
            "maintenance": rc["maintenance"], "labor": round(labor, 4), "packaging": product.packaging_cost,
            "other": product.other_cost, "marketplace_fee": round(fee, 4), "taxes": round(taxes, 4),
        },
        "production_cost": round(rc["filament"] + rc["energy"] + rc["depreciation"] + rc["maintenance"] + labor
                                 + product.packaging_cost + product.other_cost, 4),
        "variable_cost": round(variable, 4),
        "sale_price": price,
        "contribution_margin": round(contribution, 4),
        "contribution_margin_pct": round(contribution / price * 100, 2) if price else None,
        "net_profit": round(net, 4),
        "net_margin_pct": round(net / price * 100, 2) if price else None,
        "basis": "estimated",
        "warnings": warnings,
    }


def simulate_production(db: Session, org: Organization, product: Product, quantity: int,
                        printer_ids: list[str] | None = None, deadline=None) -> dict:
    """Planeja a produção de N unidades: máquinas, tempo, material, custo, entrega e lucro."""
    params = org_params(org)
    q = select(Printer).where(Printer.organization_id == org.id, Printer.maintenance_mode.is_(False))
    printers = db.scalars(q).all()
    if printer_ids:
        printers = [p for p in printers if p.id in printer_ids]
    if product.compatible_models:
        printers = [p for p in printers if p.model in product.compatible_models]
    upp = max(product.units_per_plate or 1, 1)
    allowance = 1 + params["failure_allowance_pct"] / 100.0
    plates = math.ceil(quantity / upp * allowance)
    plate_h = (product.print_minutes_per_plate or 0) / 60.0
    cycle_h = plate_h + params["changeover_minutes"] / 60.0
    machine_hours = plates * plate_h
    grams = quantity * allowance * (product.grams_per_unit or 0)
    econ = product_unit_economics(db, org, product, printers[0] if printers else None)
    n = len(printers)
    hours_per_day = params["operating_hours_per_day"]
    result = {
        "quantity": quantity,
        "units_per_plate": upp,
        "plates": plates,
        "failure_allowance_pct": params["failure_allowance_pct"],
        "machine_hours": round(machine_hours, 2),
        "material_grams": round(grams, 1),
        "material_type": product.material_type,
        "compatible_printers": [{"id": p.id, "name": p.name, "model": p.model} for p in printers],
        "unit_economics": econ,
        "estimated_cost_total": round(econ["production_cost"] * quantity, 2),
        "revenue": round((product.sale_price or 0) * quantity, 2),
        "contribution_margin_total": round(econ["contribution_margin"] * quantity, 2),
        "net_profit_total": round(econ["net_profit"] * quantity, 2),
        "basis": "estimated",
        "warnings": list(econ["warnings"]),
    }
    if plate_h <= 0:
        result["warnings"].append("Sem tempo por placa não é possível estimar prazo.")
        return result
    if n == 0:
        result["warnings"].append("Nenhuma impressora compatível disponível para o produto.")
    else:
        rounds = math.ceil(plates / n)
        makespan_h = rounds * cycle_h
        days = makespan_h / hours_per_day
        result.update({
            "printers_used": n,
            "makespan_hours": round(makespan_h, 2),
            "estimated_delivery": (utcnow() + timedelta(days=days)).isoformat(),
        })
    if deadline is not None:
        available_h = max((deadline - utcnow()).total_seconds() / 3600.0, 0) * (hours_per_day / 24.0)
        if available_h <= 0:
            result["printers_needed_for_deadline"] = None
            result["warnings"].append("O prazo informado já passou.")
        else:
            plates_per_printer = math.floor(available_h / cycle_h)
            result["printers_needed_for_deadline"] = math.ceil(plates / plates_per_printer) if plates_per_printer else None
            if not plates_per_printer:
                result["warnings"].append("Nem uma placa cabe no prazo informado.")
    return result
