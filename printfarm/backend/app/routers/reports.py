"""ANALYTICS — relatórios exportáveis em CSV, Excel e PDF."""
from __future__ import annotations

import csv
import io
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import as_utc, get_db
from ..deps import org_select, require
from ..models import AIAlert, Cost, Organization, Printer, PrintHistory, PrintJob, Product, SpoolConsumption, User
from ..security import has_permission
from ..services import analytics

router = APIRouter(prefix="/api/reports", tags=["reports"])

REPORTS = {
    "production": ("Produção (execuções)", "reports.view"),
    "by_printer": ("Produção por máquina / utilização / tempo ocioso", "reports.view"),
    "by_product": ("Produção por produto", "reports.view"),
    "daily": ("Produção diária", "reports.view"),
    "weekly": ("Produção semanal", "reports.view"),
    "monthly": ("Produção mensal", "reports.view"),
    "consumption": ("Consumo de filamento", "reports.view"),
    "costs": ("Custos por categoria", "finance.view"),
    "profit": ("Lucros e margens", "finance.view"),
    "failures": ("Falhas e alertas", "reports.view"),
}


@router.get("")
def list_reports(user: User = Depends(require("reports.view"))):
    return [{"key": k, "title": t} for k, (t, perm) in REPORTS.items() if has_permission(user, perm)]


def _fmt_dt(dt, tz):
    return as_utc(dt).astimezone(ZoneInfo(tz)).strftime("%d/%m/%Y %H:%M") if dt else ""


def build(db: Session, user: User, key: str, period: str, start: str | None, end: str | None) -> tuple[str, list[str], list[list]]:
    org = db.get(Organization, user.organization_id)
    tz = org.timezone
    s, e = analytics.period_bounds(tz, period, start, end)
    title = REPORTS[key][0]
    names = {p.id: p.name for p in db.scalars(org_select(Printer, user))}
    if key == "production":
        rows = db.scalars(org_select(PrintHistory, user).where(PrintHistory.started_at >= s, PrintHistory.started_at < e)
                          .order_by(PrintHistory.started_at)).all()
        return title, ["Início", "Fim", "Impressora", "Arquivo", "Resultado", "Horas", "Progresso %", "Gramas (est.)", "Material", "Unidades"], [
            [_fmt_dt(h.started_at, tz), _fmt_dt(h.ended_at, tz), names.get(h.printer_id, ""), h.file_name or "", h.outcome,
             round((h.print_seconds or 0) / 3600, 2), round(h.progress or 0, 1), h.grams_estimated or "", h.material or "", h.units]
            for h in rows]
    if key in ("daily", "weekly", "monthly"):
        grp = {"daily": "day", "weekly": "week", "monthly": "month"}[key]
        ser = analytics.series(db, user.organization_id, tz, period, start, end, grp)
        return title, ["Período", "Sucesso", "Falhas", "Canceladas", "Unidades", "Horas", "Gramas (est.)"], [
            [r["bucket"], r["success"], r["failed"], r["cancelled"], r["units"], r["hours"], r["grams"]] for r in ser["production"]]
    if key == "by_printer":
        ser = analytics.series(db, user.organization_id, tz, period, start, end)
        span_h = max((e - s).total_seconds() / 3600, 1)
        return title, ["Impressora", "Execuções", "Sucesso", "Falhas", "Horas impressas", "Utilização %", "Horas ociosas", "Eficiência %"], [
            [r["name"], r["jobs"], r["success"], r["failed"], r["hours"], r["utilization_pct"], round(span_h - r["hours"], 1),
             round(r["success"] / r["jobs"] * 100, 1) if r["jobs"] else ""] for r in ser["by_printer"]]
    if key == "by_product":
        products = {p.id: p.name for p in db.scalars(org_select(Product, user))}
        rows = db.execute(select(PrintJob.product_id, PrintHistory).join(PrintJob, PrintJob.id == PrintHistory.job_id).where(
            PrintHistory.organization_id == user.organization_id, PrintHistory.started_at >= s, PrintHistory.started_at < e)).all()
        agg: dict = {}
        for pid, h in rows:
            a = agg.setdefault(products.get(pid, "Sem produto"), [0, 0, 0, 0.0])
            a[0] += 1
            a[1] += h.outcome == "success"
            a[2] += h.units or 0
            a[3] += (h.print_seconds or 0) / 3600
        return title, ["Produto", "Execuções", "Sucesso", "Unidades", "Horas"], [[k, *v[:3], round(v[3], 2)] for k, v in agg.items()]
    if key == "consumption":
        rows = db.execute(select(SpoolConsumption).where(SpoolConsumption.organization_id == user.organization_id,
                                                         SpoolConsumption.ts >= s, SpoolConsumption.ts < e)
                          .order_by(SpoolConsumption.ts)).scalars().all()
        from ..models import FilamentSpool

        spools = {sp.id: sp for sp in db.scalars(org_select(FilamentSpool, user))}
        return title, ["Data", "Bobina", "Material", "Cor", "Gramas", "Tipo", "Observação"], [
            [_fmt_dt(r.ts, tz), spools[r.spool_id].code or r.spool_id[:8] if r.spool_id in spools else "",
             spools[r.spool_id].material.type if r.spool_id in spools else "", spools[r.spool_id].material.color if r.spool_id in spools else "",
             r.grams, r.kind, r.note or ""] for r in rows]
    if key == "costs":
        rows = db.scalars(select(Cost).where(Cost.organization_id == user.organization_id, Cost.ts >= s, Cost.ts < e).order_by(Cost.ts)).all()
        return title, ["Data", "Impressora", "Categoria", "Valor (R$)", "Base"], [
            [_fmt_dt(c.ts, tz), names.get(c.printer_id, ""), c.category, round(c.amount, 2), c.basis] for c in rows]
    if key == "profit":
        from .finance import finance_summary

        fs = finance_summary(period, start, end, user, db)
        rows = [["Faturamento (real)", fs["revenue"]], ["Custos variáveis (est.)", fs["variable_costs"]],
                ["Margem de contribuição", fs["contribution_margin"]], ["Custos de capacidade (est.)", fs["capacity_costs"]],
                ["Despesas operacionais", fs["operating_expenses"]], ["Lucro líquido estimado", fs["net_profit"]]]
        rows += [[f"Produto: {p['product']} — margem", p["margin"]] for p in fs["by_product"]]
        return title, ["Indicador", "Valor (R$)"], rows
    if key == "failures":
        rows = db.scalars(org_select(AIAlert, user).where(AIAlert.created_at >= s, AIAlert.created_at < e)
                          .order_by(AIAlert.created_at)).all()
        return title, ["Data", "Impressora", "Tipo", "Nível", "Origem", "Confiança", "Status", "Falso positivo"], [
            [_fmt_dt(a.created_at, tz), names.get(a.printer_id, ""), a.title, a.level, a.source,
             f"{a.confidence:.0%}" if a.confidence is not None else "", a.status,
             {True: "sim", False: "não"}.get(a.false_positive, "")] for a in rows]
    raise HTTPException(404, "Relatório desconhecido")


@router.get("/{key}")
def export(key: str, format: str = "csv", period: str = "30d", start: str | None = None, end: str | None = None,
           user: User = Depends(require("reports.view")), db: Session = Depends(get_db)):
    if key not in REPORTS:
        raise HTTPException(404, "Relatório desconhecido")
    if not has_permission(user, REPORTS[key][1]):
        raise HTTPException(403, "Sem permissão para este relatório")
    title, cols, rows = build(db, user, key, period, start, end)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    fname = f"m2m-{key}-{stamp}"
    if format == "json":
        return {"title": title, "columns": cols, "rows": rows}
    if format == "csv":
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(cols)
        w.writerows(rows)
        return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{fname}.csv"'})
    if format == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill

        wb = Workbook()
        ws = wb.active
        ws.title = key[:30]
        ws.append([title])
        ws["A1"].font = Font(bold=True, size=14, color="7C3AED")
        ws.append(cols)
        for c in ws[2]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="1F1B2E")
        for r in rows:
            ws.append(r)
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(max(len(str(c.value or "")) for c in col) + 2, 50)
        out = io.BytesIO()
        wb.save(out)
        return Response(out.getvalue(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{fname}.xlsx"'})
    if format == "pdf":
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        out = io.BytesIO()
        doc = SimpleDocTemplate(out, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
        styles = getSampleStyleSheet()
        data = [cols] + [[str(c) for c in r] for r in rows[:2000]]
        t = Table(data, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F1B2E")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 7), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CCCCCC")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F4F0FF")]),
        ]))
        org = db.get(Organization, user.organization_id)
        doc.build([Paragraph(f"MIND2MATTER · {title}", styles["Title"]),
                   Paragraph(f"{org.name} — período: {period} — gerado em {datetime.now(ZoneInfo(org.timezone)):%d/%m/%Y %H:%M}", styles["Normal"]),
                   Spacer(1, 10), t if rows else Paragraph("Sem dados no período.", styles["Normal"])])
        return Response(out.getvalue(), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{fname}.pdf"'})
    raise HTTPException(422, "Formato inválido: csv, xlsx, pdf ou json")
