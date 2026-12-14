"""M2M AI Factory — assistente conversacional e análise visual.

Com ANTHROPIC_API_KEY configurada usa Claude (tool use sobre as ferramentas internas).
Sem chave, um motor local responde às perguntas operacionais mais comuns usando as MESMAS
ferramentas — sem texto gerado, apenas dados do banco.
"""
from __future__ import annotations

import base64
import json
import logging
import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from ..config import get_settings
from . import ai_tools

log = logging.getLogger("m2m.ai")

SYSTEM_PROMPT = """Você é o M2M AI Factory, gerente de operações da fazenda de impressão 3D da Mind2Matter.

Regras:
- Responda em português do Brasil, de forma objetiva, com números concretos. Moeda BRL (R$). Fuso America/Sao_Paulo.
- Toda informação operacional deve vir das ferramentas. Se uma ferramenta não traz o dado, diga que ele não está disponível — nunca estime ou invente valores como se fossem medidos.
- Deixe claro quando um valor é estimado (ex.: consumo pelo slicer, custos parametrizados) e quando é real (telemetria, pedidos).
- Você não executa comandos. Para pausar, retomar, cancelar ou enviar trabalhos, use propose_printer_action ou propose_distribution: isso cria um pedido que um humano aprova na aba "Ações da IA". Informe isso ao usuário.
- Nunca sugira cancelar uma impressão com base apenas em uma suspeita visual de baixa confiança.
- Use tabelas Markdown curtas quando listar várias máquinas ou produtos."""


def _client():
    import anthropic

    return anthropic.AsyncAnthropic(api_key=get_settings().anthropic_api_key)


def ai_enabled() -> bool:
    return bool(get_settings().anthropic_api_key)


async def chat(db: Session, org_id: str, history: list[dict], message: str, conversation_id: str | None,
               tz: str = "America/Sao_Paulo") -> dict:
    if not ai_enabled():
        return local_answer(db, org_id, message, conversation_id, tz)
    import anthropic

    s = get_settings()
    client = _client()
    now = datetime.now(ZoneInfo(tz)).strftime("%d/%m/%Y %H:%M")
    messages: list = [{"role": m["role"], "content": m["content"]} for m in history[-20:]
                      if m.get("role") in ("user", "assistant") and m.get("content")]
    messages.append({"role": "user", "content": f"[{now}] {message}"})
    tools_used: list[dict] = []
    for _ in range(8):
        try:
            resp = await client.beta.messages.create(
                model=s.ai_model, max_tokens=16000, system=SYSTEM_PROMPT, tools=ai_tools.tool_definitions(),
                messages=messages, output_config={"effort": s.ai_effort},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            )
        except anthropic.AuthenticationError:
            return {"content": "A chave da Anthropic é inválida. Atualize ANTHROPIC_API_KEY.", "mode": "error", "tools": tools_used}
        except anthropic.RateLimitError:
            return {"content": "Limite de uso da IA atingido. Tente novamente em instantes.", "mode": "error", "tools": tools_used}
        except anthropic.APIConnectionError:
            return {"content": "Não foi possível conectar ao serviço de IA.", "mode": "error", "tools": tools_used}
        except anthropic.APIStatusError as exc:
            log.warning("erro da API de IA: %s", exc)
            return {"content": f"Erro do serviço de IA ({exc.status_code}).", "mode": "error", "tools": tools_used}
        if resp.stop_reason == "refusal":
            return {"content": "A IA recusou esta solicitação.", "mode": "claude", "tools": tools_used}
        if resp.stop_reason != "tool_use":
            text = "\n".join(b.text for b in resp.content if b.type == "text").strip()
            return {"content": text or "(sem resposta)", "mode": "claude", "tools": tools_used, "model": resp.model}
        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            try:
                if block.name not in ai_tools.TOOLS:
                    raise ValueError("ferramenta desconhecida")
                out = ai_tools.run_tool(db, org_id, block.name, block.input, conversation_id, tz)
                db.flush()
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": json.dumps(out, ensure_ascii=False, default=str)})
                tools_used.append({"name": block.name, "input": block.input})
            except Exception as exc:
                results.append({"type": "tool_result", "tool_use_id": block.id, "is_error": True, "content": str(exc)})
        messages.append({"role": "user", "content": results})
    return {"content": "Não consegui concluir a análise (muitas etapas).", "mode": "claude", "tools": tools_used}


# --------------------------------------------------------------------------- motor local (sem LLM)
def _norm(text: str) -> str:
    return unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()


def _fmt_money(v: float | None) -> str:
    if v is None:
        return "—"
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _table(rows: list[dict], cols: list[tuple[str, str]]) -> str:
    if not rows:
        return "_Nenhum registro._"
    head = "| " + " | ".join(t for _, t in cols) + " |\n|" + "---|" * len(cols)
    lines = ["| " + " | ".join("—" if r.get(k) is None else str(r.get(k)) for k, _ in cols) + " |" for r in rows]
    return head + "\n" + "\n".join(lines)


STATUS_PT = {"printing": "Imprimindo", "idle": "Ociosa", "paused": "Pausada", "offline": "Offline", "error": "Erro",
             "finished": "Concluída", "maintenance": "Manutenção", "online": "Online"}


def local_answer(db: Session, org_id: str, message: str, conversation_id: str | None, tz: str) -> dict:
    q = _norm(message)
    tools: list[dict] = []

    def call(name, **args):
        tools.append({"name": name, "input": args})
        return ai_tools.run_tool(db, org_id, name, args, conversation_id, tz)

    out: str
    if re.search(r"distribu|enviar os proximos|alocar", q):
        r = call("propose_distribution")
        out = (_table([{"j": p["reason_text"], "id": p["action_id"][:8]} for p in r["proposed"]], [("j", "Sugestão"), ("id", "Ação")])
               + "\n\n" + r["note"])
    elif re.search(r"atrasad", q):
        r = call("late_orders")
        out = "**Pedidos atrasados**\n" + _table(r["late_orders"], [("code", "Pedido"), ("customer", "Cliente"), ("status", "Status"), ("due", "Prazo")])
        if r["late_jobs"]:
            out += "\n\n**Trabalhos atrasados**\n" + _table(r["late_jobs"], [("job", "Trabalho"), ("status", "Status"), ("due", "Prazo")])
    elif re.search(r"custo.*(produzir|de)\s*(\d+)|(\d+)\s*unidades", q):
        m = re.search(r"(\d+)", q)
        qty = int(m.group(1)) if m else 1
        pm = re.search(r"unidades d[eoa]s?\s+(.+?)[?.!]*$", message, re.I) or re.search(r"produto\s+(.+?)[?.!]*$", message, re.I)
        if not pm:
            out = "Informe o produto, por exemplo: *qual o custo de produzir 100 unidades do Vaso Geo?*"
        else:
            r = call("production_cost", product=pm.group(1).strip(), quantity=qty)
            if "error" in r:
                out = r["error"]
            else:
                out = (f"**{r['product']} — {qty} unidades (estimativa)**\n\n"
                       f"- Placas: {r['plates']} (inclui {r['failure_allowance_pct']:.0f}% de margem de refugo)\n"
                       f"- Horas de máquina: {r['machine_hours']} h\n- Material: {r['material_grams']} g de {r.get('material_type') or '—'}\n"
                       f"- Impressoras compatíveis: {len(r['compatible_printers'])}\n"
                       f"- Prazo estimado: {r.get('makespan_hours', '—')} h\n"
                       f"- Custo de produção: {_fmt_money(r['estimated_cost_total'])}\n"
                       f"- Faturamento: {_fmt_money(r['revenue'])} · Margem de contribuição: {_fmt_money(r['contribution_margin_total'])}"
                       f" · Lucro líquido estimado: {_fmt_money(r['net_profit_total'])}")
                if r["warnings"]:
                    out += "\n\n⚠️ " + " ".join(r["warnings"])
    elif re.search(r"lucr|rentab|margem", q):
        r = call("product_profitability")
        out = _table([dict(p, sale_price=_fmt_money(p["sale_price"]), production_cost=_fmt_money(p["production_cost"]),
                           net_profit=_fmt_money(p["net_profit"])) for p in r["products"]],
                     [("product", "Produto"), ("sale_price", "Preço"), ("production_cost", "Custo"), ("net_profit", "Lucro/un"), ("net_margin_pct", "Margem %")])
        out += "\n\n_Valores estimados por unidade com os parâmetros de custo configurados._"
    elif re.search(r"filamento|consum", q):
        period = "7d" if "semana" in q else "30d" if "mes" in q else "today"
        r = call("filament_consumption", period=period)
        out = f"**Consumo ({period}): {r['total_grams']} g** — {r['basis']}\n\n" + _table(r["by_material"], [("material", "Material"), ("grams", "Gramas")])
    elif re.search(r"estoque|bobina", q):
        r = call("stock_levels")
        out = _table(r["stock"], [("type", "Tipo"), ("color", "Cor"), ("available_grams", "Disponível (g)"), ("reserved_grams", "Reservado (g)"), ("low", "Baixo?")])
    elif re.search(r"problema|falh|defeito", q):
        r = call("printer_problems", days=30)
        out = "**Últimos 30 dias**\n" + _table(r["ranking"], [("printer", "Impressora"), ("jobs", "Impressões"), ("failures", "Falhas"), ("alerts", "Alertas"), ("failure_rate_pct", "Taxa de falha %")])
    elif re.search(r"termin|primeiro|acabar", q):
        r = call("finishing_soon")
        out = _table(r["printing"], [("name", "Impressora"), ("file", "Arquivo"), ("progress_pct", "%"), ("remaining_min", "Restante (min)")])
        if r["printing"] and r["printing"][0].get("remaining_min") is not None:
            out = f"**{r['printing'][0]['name']}** termina primeiro (~{r['printing'][0]['remaining_min']} min).\n\n" + out
    elif re.search(r"consigo produzir|capacidade|ate amanha", q):
        r = call("capacity_forecast", hours=24)
        out = (f"Nas próximas 24 h: {r['online_printers']} impressora(s) online, {r['free_machine_hours']} h de máquina livres. "
               f"Cabem {len(r['jobs_that_fit'])} de {r['queued_jobs']} trabalhos da fila ({r['units_that_fit']} unidades).\n\n_{r['note']}_")
    elif re.search(r"fila", q):
        r = call("queue_overview")
        out = _table(r["queue"], [("position", "#"), ("job", "Trabalho"), ("status", "Status"), ("priority", "Prioridade"), ("material", "Material"), ("due", "Prazo")])
    elif re.search(r"disponive|livre|ociosa", q):
        r = call("fleet_status")
        rows = [p for p in r["printers"] if p["status"] in ("idle", "finished") and p["connection"] == "online"]
        out = (f"{len(rows)} impressora(s) disponível(is):\n\n" + _table(rows, [("name", "Impressora"), ("model", "Modelo"), ("material", "Material"), ("color", "Cor")])) if rows else "Nenhuma impressora disponível no momento."
    else:
        working = re.search(r"trabalhando|imprimindo|ativas", q)
        r = call("fleet_status")
        rows = [p for p in r["printers"] if not working or p["status"] in ("printing", "paused")]
        for p in rows:
            p["status_pt"] = STATUS_PT.get(p["status"], p["status"])
        out = _table(rows, [("name", "Impressora"), ("status_pt", "Status"), ("progress_pct", "%"), ("remaining_min", "Restante (min)"), ("file", "Arquivo")])
        if not r["printers"]:
            out = r["note"]
    note = "\n\n<sub>Modo local: respostas calculadas diretamente do banco. Configure ANTHROPIC_API_KEY para conversa livre com IA.</sub>"
    return {"content": out + note, "mode": "local", "tools": tools}


# --------------------------------------------------------------------------- visão
VISION_SCHEMA = {
    "type": "object",
    "properties": {
        "issue": {"type": "string", "enum": ["none", "spaghetti", "detachment", "layer_shift", "no_extrusion",
                                             "blob", "unclear_image", "other"]},
        "confidence": {"type": "number"},
        "evidence": {"type": "string"},
        "probable_cause": {"type": "string"},
        "recommendation": {"type": "string"},
    },
    "required": ["issue", "confidence", "evidence", "probable_cause", "recommendation"],
    "additionalProperties": False,
}

VISION_PROMPT = """Analise esta imagem da câmera de uma impressora 3D FDM durante a impressão.
Contexto: {context}
Identifique apenas problemas visíveis: spaghetti (filamento solto/emaranhado), detachment (peça descolada/deslocada da mesa),
layer_shift (camadas desalinhadas), no_extrusion (bico se movendo sem depositar material), blob (acúmulo no bico).
Se a imagem estiver escura, desfocada ou não mostrar a peça, use unclear_image. Se nada de errado, use none.
confidence entre 0 e 1. Seja conservador: alarmes falsos interrompem a produção. Responda em português."""


async def analyze_image(jpeg: bytes, context: str) -> dict:
    if not ai_enabled():
        return {"available": False, "reason": "ANTHROPIC_API_KEY não configurada — análise visual indisponível."}
    s = get_settings()
    client = _client()
    resp = await client.beta.messages.create(
        model=s.ai_model, max_tokens=2000, betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": VISION_SCHEMA}},
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.b64encode(jpeg).decode()}},
            {"type": "text", "text": VISION_PROMPT.format(context=context)},
        ]}],
    )
    if resp.stop_reason == "refusal":
        return {"available": False, "reason": "análise recusada"}
    text = "".join(b.text for b in resp.content if b.type == "text")
    data = json.loads(text)
    data["confidence"] = max(0.0, min(1.0, float(data.get("confidence", 0))))
    data["available"] = True
    data["model"] = resp.model
    return data
