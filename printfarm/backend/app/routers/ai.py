"""M2M AI FACTORY — chat, ações aprovadas por humanos e alertas de falha."""
from __future__ import annotations


from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db, utcnow
from ..deps import audit, get_owned, org_select, require
from ..models import AIAction, AIAlert, AIConversation, Organization, Printer, PrintJob, User
from ..security import has_permission
from ..services import ai_assistant
from ..services import commands as cmdsvc

router = APIRouter(prefix="/api", tags=["ai"])


class ChatIn(BaseModel):
    message: str
    conversation_id: str | None = None


class DecisionIn(BaseModel):
    approve: bool
    confirm: bool = False


class AlertPatch(BaseModel):
    status: str
    false_positive: bool | None = None


@router.get("/ai/status")
def ai_status(user: User = Depends(require("ai.use"))):
    from ..config import get_settings

    return {"llm_enabled": ai_assistant.ai_enabled(), "model": get_settings().ai_model if ai_assistant.ai_enabled() else None,
            "vision_enabled": ai_assistant.ai_enabled(),
            "note": None if ai_assistant.ai_enabled() else
            "Sem ANTHROPIC_API_KEY: o assistente funciona em modo local (perguntas operacionais pré-definidas) e a análise visual fica desativada."}


@router.get("/ai/conversations")
def conversations(user: User = Depends(require("ai.use")), db: Session = Depends(get_db)):
    rows = db.scalars(select(AIConversation).where(AIConversation.user_id == user.id)
                      .order_by(AIConversation.updated_at.desc()).limit(100)).all()
    return [{"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat(), "messages": len(c.messages or [])} for c in rows]


@router.get("/ai/conversations/{conv_id}")
def conversation(conv_id: str, user: User = Depends(require("ai.use")), db: Session = Depends(get_db)):
    c = get_owned(db, AIConversation, conv_id, user)
    if c.user_id != user.id:
        raise HTTPException(404, "Conversa não encontrada")
    return {"id": c.id, "title": c.title, "messages": c.messages}


@router.delete("/ai/conversations/{conv_id}")
def delete_conversation(conv_id: str, user: User = Depends(require("ai.use")), db: Session = Depends(get_db)):
    c = get_owned(db, AIConversation, conv_id, user)
    if c.user_id != user.id:
        raise HTTPException(404, "Conversa não encontrada")
    db.delete(c)
    db.commit()
    return {"ok": True}


@router.post("/ai/chat")
async def chat(body: ChatIn, user: User = Depends(require("ai.use")), db: Session = Depends(get_db)):
    if not body.message.strip():
        raise HTTPException(422, "Mensagem vazia.")
    if body.conversation_id:
        conv = get_owned(db, AIConversation, body.conversation_id, user)
        if conv.user_id != user.id:
            raise HTTPException(404, "Conversa não encontrada")
    else:
        conv = AIConversation(organization_id=user.organization_id, user_id=user.id, title=body.message[:80], messages=[])
        db.add(conv)
        db.flush()
    tz = db.get(Organization, user.organization_id).timezone
    history = list(conv.messages or [])
    result = await ai_assistant.chat(db, user.organization_id, history, body.message.strip(), conv.id, tz)
    now = utcnow().isoformat()
    conv.messages = history + [
        {"role": "user", "content": body.message.strip(), "ts": now},
        {"role": "assistant", "content": result["content"], "ts": utcnow().isoformat(), "mode": result.get("mode"),
         "tools": result.get("tools", [])},
    ]
    conv.updated_at = utcnow()
    db.commit()
    pending = db.scalars(select(AIAction).where(AIAction.conversation_id == conv.id, AIAction.status == "pending")).all()
    return {"conversation_id": conv.id, "reply": conv.messages[-1],
            "pending_actions": [action_out(a, db) for a in pending]}


# --------------------------------------------------------------------------- ações pendentes
def action_out(a: AIAction, db: Session) -> dict:
    p = db.get(Printer, a.params.get("printer_id")) if a.params.get("printer_id") else None
    j = db.get(PrintJob, a.params.get("job_id")) if a.params.get("job_id") else None
    return {"id": a.id, "action": a.action, "params": a.params, "rationale": a.rationale, "status": a.status,
            "critical": a.critical, "requested_by": a.requested_by, "printer_name": p.name if p else None,
            "job_name": j.name if j else None, "result": a.result, "created_at": a.created_at.isoformat(),
            "decided_at": a.decided_at.isoformat() if a.decided_at else None}


@router.get("/ai/actions")
def list_actions(status: str | None = "pending", user: User = Depends(require("ai.use")), db: Session = Depends(get_db)):
    q = org_select(AIAction, user).order_by(AIAction.created_at.desc()).limit(200)
    if status:
        q = q.where(AIAction.status == status)
    return [action_out(a, db) for a in db.scalars(q)]


@router.post("/ai/actions/{action_id}/decide")
async def decide(action_id: str, body: DecisionIn, request: Request, user: User = Depends(require("ai.approve")),
                 db: Session = Depends(get_db)):
    a = get_owned(db, AIAction, action_id, user)
    if a.status != "pending":
        raise HTTPException(409, "Ação já decidida.")
    a.decided_by, a.decided_at = user.id, utcnow()
    if not body.approve:
        a.status = "rejected"
        audit(db, user.organization_id, "ai.action.rejected", user_id=user.id, entity="ai_action", entity_id=a.id, request=request)
        db.commit()
        return action_out(a, db)
    if not has_permission(user, "printers.control"):
        raise HTTPException(403, "Aprovar esta ação requer permissão de controle das impressoras.")
    a.status = "approved"
    audit(db, user.organization_id, "ai.action.approved", user_id=user.id, entity="ai_action", entity_id=a.id,
          details={"action": a.action, "params": a.params}, request=request)
    db.commit()
    try:
        if a.action == "dispatch_job":
            job = get_owned(db, PrintJob, a.params["job_id"], user)
            printer = get_owned(db, Printer, a.params["printer_id"], user)
            cmd = await cmdsvc.dispatch_job(db, job, printer, user_id=user.id, confirm=body.confirm, source="ai")
        elif a.action in ("pause_print", "resume_print", "cancel_print"):
            printer = get_owned(db, Printer, a.params["printer_id"], user)
            cmd = await cmdsvc.execute(db, printer, a.action, {}, user_id=user.id, confirm=body.confirm, source="ai",
                                       idempotency_key=f"ai:{a.id}")
        else:
            raise cmdsvc.CommandError("Ação não suportada.")
        a.status = "executed" if cmd.status == "ok" else "failed"
        a.result = {"command_id": cmd.id, "status": cmd.status, "error": (cmd.result or {}).get("error")}
    except cmdsvc.CommandError as exc:
        a.status = "failed" if exc.status != 428 else "pending"
        if exc.status == 428:
            a.decided_by = a.decided_at = None
        a.result = {"error": str(exc)}
        db.commit()
        if exc.status == 428:
            raise HTTPException(428, str(exc)) from None
    db.commit()
    return action_out(a, db)


# --------------------------------------------------------------------------- alertas
@router.get("/alerts")
def list_alerts(status: str | None = None, printer_id: str | None = None, level: str | None = None,
                user: User = Depends(require("printers.view")), db: Session = Depends(get_db)):
    q = org_select(AIAlert, user).order_by(AIAlert.created_at.desc()).limit(500)
    if status:
        q = q.where(AIAlert.status.in_(status.split(",")))
    if printer_id:
        q = q.where(AIAlert.printer_id == printer_id)
    if level:
        q = q.where(AIAlert.level.in_(level.split(",")))
    names = {p.id: p.name for p in db.scalars(org_select(Printer, user))}
    return [{"id": a.id, "printer_id": a.printer_id, "printer": names.get(a.printer_id), "job_id": a.job_id, "kind": a.kind,
             "level": a.level, "source": a.source, "confidence": a.confidence, "title": a.title,
             "evidence": {k: v for k, v in (a.evidence or {}).items() if k != "image_key"},
             "has_image": bool((a.evidence or {}).get("image_key")), "probable_cause": a.probable_cause,
             "recommendation": a.recommendation, "status": a.status, "false_positive": a.false_positive,
             "created_at": a.created_at.isoformat()} for a in db.scalars(q)]


@router.patch("/alerts/{alert_id}")
def update_alert(alert_id: str, body: AlertPatch, request: Request, user: User = Depends(require("printers.view")),
                 db: Session = Depends(get_db)):
    a = get_owned(db, AIAlert, alert_id, user)
    if body.status not in ("open", "acknowledged", "dismissed", "resolved"):
        raise HTTPException(422, "Status inválido")
    a.status = body.status
    if body.false_positive is not None:
        a.false_positive = body.false_positive  # retroalimenta a avaliação de alarmes falsos
    if body.status in ("dismissed", "resolved"):
        a.resolved_at = utcnow()
    audit(db, user.organization_id, "alert.updated", user_id=user.id, entity="alert", entity_id=a.id,
          details={"status": body.status, "false_positive": body.false_positive}, request=request)
    db.commit()
    return {"ok": True}


