"""Admin dashboard endpoints for audit logs and HITL approval resolution."""

from datetime import datetime, timezone
from decimal import Decimal

import redis
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.models import AgentPolicy, AuditLog, PendingApproval
from app.db.session import get_db, get_redis
from app.engine.policy_engine import (
    freeze_key,
    get_rolling_24h_spend,
    record_approved_spend,
)
from app.schemas import (
    ApprovalResolveRequest,
    ApprovalResolveResponse,
    AuditLogListResponse,
    AuditLogResponse,
    PendingApprovalResponse,
)

router = APIRouter(prefix="/v1", tags=["admin"])


@router.get("/audit-logs", response_model=AuditLogListResponse)
def list_audit_logs(
    agent_id: str | None = None,
    decision: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> AuditLogListResponse:
    """List immutable audit log records with optional agent and decision filters."""
    query = db.query(AuditLog)
    if agent_id:
        query = query.filter(AuditLog.agent_id == agent_id)
    if decision:
        query = query.filter(AuditLog.decision == decision.upper())

    total = query.count()
    items = (
        query.order_by(AuditLog.timestamp.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return AuditLogListResponse(
        items=[AuditLogResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/approvals/pending", response_model=list[PendingApprovalResponse])
def list_pending_approvals(
    db: Session = Depends(get_db),
) -> list[PendingApprovalResponse]:
    """List all pending HITL approval requests joined with their audit details."""
    rows = (
        db.query(PendingApproval, AuditLog)
        .join(AuditLog, PendingApproval.audit_id == AuditLog.id)
        .filter(PendingApproval.status == "PENDING")
        .order_by(PendingApproval.created_at.desc())
        .all()
    )
    return [
        PendingApprovalResponse(
            audit_id=approval.audit_id,
            agent_id=approval.agent_id,
            status=approval.status,
            created_at=approval.created_at,
            chain_id=audit.chain_id,
            to_address=audit.to_address,
            value_usd=audit.value_usd,
            data=audit.data,
            reasoning=audit.reasoning,
            reason=audit.reason,
            simulation_status=audit.simulation_status,
            simulation_summary=audit.simulation_summary,
        )
        for approval, audit in rows
    ]


@router.post("/approvals/{audit_id}/resolve", response_model=ApprovalResolveResponse)
def resolve_pending_approval(
    audit_id: str,
    payload: ApprovalResolveRequest,
    db: Session = Depends(get_db),
    redis_client: redis.Redis = Depends(get_redis),
) -> ApprovalResolveResponse:
    """Approve or reject a pending HITL transaction and append a resolution log."""
    approval = db.get(PendingApproval, audit_id)
    audit = db.get(AuditLog, audit_id)
    if approval is None or audit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Pending approval {audit_id!r} not found",
        )
    if approval.status != "PENDING":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Approval {audit_id!r} already resolved as {approval.status}",
        )

    now = datetime.now(timezone.utc)
    note_suffix = f" ({payload.note})" if payload.note else ""

    if payload.action == "APPROVE":
        policy = db.get(AgentPolicy, approval.agent_id)
        if policy is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Policy not found for agent {approval.agent_id!r}",
            )
        if policy.is_frozen or bool(redis_client.get(freeze_key(approval.agent_id))):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot approve transaction while agent is frozen",
            )
        current_spend = get_rolling_24h_spend(redis_client, approval.agent_id)
        if current_spend + Decimal(audit.value_usd) > Decimal(policy.max_daily_usd):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Approval would exceed 24-hour rolling daily spend cap",
            )

        record_approved_spend(redis_client, approval.agent_id, Decimal(audit.value_usd))
        new_status = "APPROVED"
        resolution_decision = "ALLOW"
        resolution_reason = (
            f"HITL approved by operator for audit_id={audit.id}{note_suffix}"
        )
    else:
        new_status = "REJECTED"
        resolution_decision = "BLOCK"
        resolution_reason = (
            f"HITL rejected by operator for audit_id={audit.id}{note_suffix}"
        )

    approval.status = new_status
    approval.resolved_at = now
    approval.resolution_note = payload.note

    resolution_log = AuditLog(
        agent_id=audit.agent_id,
        chain_id=audit.chain_id,
        to_address=audit.to_address,
        value_usd=audit.value_usd,
        data=audit.data,
        reasoning=audit.reasoning,
        decision=resolution_decision,
        reason=resolution_reason,
        simulation_status=audit.simulation_status,
        simulation_summary=audit.simulation_summary,
    )
    db.add(resolution_log)
    db.commit()
    db.refresh(resolution_log)

    return ApprovalResolveResponse(
        audit_id=approval.audit_id,
        agent_id=approval.agent_id,
        status=new_status,
        decision=resolution_decision,
        resolution_audit_id=resolution_log.id,
        resolved_at=now,
    )
