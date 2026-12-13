"""Policy management and emergency kill-switch endpoints."""

import redis
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.models import AgentPolicy
from app.db.session import get_db, get_redis
from app.engine.policy_engine import freeze_key, get_rolling_24h_spend
from app.notifications.webhook import WebhookNotifier, get_notifier
from app.schemas import (
    FreezeResponse,
    PolicyResponse,
    PolicyUpsertRequest,
    PolicyWithSpendResponse,
)

router = APIRouter(prefix="/v1", tags=["policies"])


@router.get("/policies", response_model=list[PolicyWithSpendResponse])
def list_policies(
    db: Session = Depends(get_db),
    redis_client: redis.Redis = Depends(get_redis),
) -> list[PolicyWithSpendResponse]:
    """List all agent policies enriched with live 24-hour rolling USD spend."""
    policies = db.query(AgentPolicy).order_by(AgentPolicy.agent_id.asc()).all()
    results: list[PolicyWithSpendResponse] = []
    for policy in policies:
        is_frozen = bool(policy.is_frozen or redis_client.get(freeze_key(policy.agent_id)))
        spent = get_rolling_24h_spend(redis_client, policy.agent_id)
        results.append(
            PolicyWithSpendResponse(
                agent_id=policy.agent_id,
                max_tx_usd=policy.max_tx_usd,
                max_daily_usd=policy.max_daily_usd,
                hitl_threshold_usd=policy.hitl_threshold_usd,
                allowed_contracts=policy.allowed_contracts,
                allowed_selectors=policy.allowed_selectors,
                max_tx_per_minute=policy.max_tx_per_minute,
                is_frozen=is_frozen,
                daily_spent_usd=spent,
            )
        )
    return results


@router.post("/policies", response_model=PolicyResponse, status_code=status.HTTP_200_OK)
def upsert_policy(
    payload: PolicyUpsertRequest,
    db: Session = Depends(get_db),
    redis_client: redis.Redis = Depends(get_redis),
) -> AgentPolicy:
    """Create or update deterministic guardrail rules for an agent."""
    policy = db.get(AgentPolicy, payload.agent_id)
    if policy is None:
        policy = AgentPolicy(
            agent_id=payload.agent_id,
            max_tx_usd=payload.max_tx_usd,
            max_daily_usd=payload.max_daily_usd,
            hitl_threshold_usd=payload.hitl_threshold_usd,
            allowed_contracts=payload.allowed_contracts,
            allowed_selectors=payload.allowed_selectors,
            max_tx_per_minute=payload.max_tx_per_minute,
            is_frozen=payload.is_frozen,
        )
        db.add(policy)
    else:
        policy.max_tx_usd = payload.max_tx_usd
        policy.max_daily_usd = payload.max_daily_usd
        policy.hitl_threshold_usd = payload.hitl_threshold_usd
        policy.allowed_contracts = payload.allowed_contracts
        policy.allowed_selectors = payload.allowed_selectors
        policy.max_tx_per_minute = payload.max_tx_per_minute
        policy.is_frozen = payload.is_frozen

    db.commit()
    db.refresh(policy)

    if payload.is_frozen:
        redis_client.set(freeze_key(payload.agent_id), "1")
    else:
        redis_client.delete(freeze_key(payload.agent_id))

    return policy


def _set_agent_freeze_state(
    *,
    agent_id: str,
    frozen: bool,
    db: Session,
    redis_client: redis.Redis,
    notifier: WebhookNotifier,
) -> FreezeResponse:
    policy = db.get(AgentPolicy, agent_id)
    if policy is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Policy not found for agent {agent_id!r}",
        )
    policy.is_frozen = frozen
    db.commit()
    if frozen:
        redis_client.set(freeze_key(agent_id), "1")
        notifier.notify_freeze(agent_id=agent_id, reason="Manual operator kill-switch")
    else:
        redis_client.delete(freeze_key(agent_id))
    return FreezeResponse(agent_id=agent_id, is_frozen=frozen)


@router.post("/agents/{agent_id}/freeze", response_model=FreezeResponse)
def freeze_agent(
    agent_id: str,
    db: Session = Depends(get_db),
    redis_client: redis.Redis = Depends(get_redis),
    notifier: WebhookNotifier = Depends(get_notifier),
) -> FreezeResponse:
    """Immediately freeze an agent via the operator kill-switch."""
    return _set_agent_freeze_state(
        agent_id=agent_id,
        frozen=True,
        db=db,
        redis_client=redis_client,
        notifier=notifier,
    )


@router.post("/agents/{agent_id}/unfreeze", response_model=FreezeResponse)
def unfreeze_agent(
    agent_id: str,
    db: Session = Depends(get_db),
    redis_client: redis.Redis = Depends(get_redis),
    notifier: WebhookNotifier = Depends(get_notifier),
) -> FreezeResponse:
    """Unfreeze a previously frozen agent."""
    return _set_agent_freeze_state(
        agent_id=agent_id,
        frozen=False,
        db=db,
        redis_client=redis_client,
        notifier=notifier,
    )
