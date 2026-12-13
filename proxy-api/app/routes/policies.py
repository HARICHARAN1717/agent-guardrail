"""Policy management endpoints."""

import redis
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.db.models import AgentPolicy
from app.db.session import get_db, get_redis
from app.engine.policy_engine import freeze_key
from app.schemas import PolicyResponse, PolicyUpsertRequest

router = APIRouter(prefix="/v1", tags=["policies"])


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
            allowed_contracts=payload.allowed_contracts,
            allowed_selectors=payload.allowed_selectors,
            max_tx_per_minute=payload.max_tx_per_minute,
            is_frozen=payload.is_frozen,
        )
        db.add(policy)
    else:
        policy.max_tx_usd = payload.max_tx_usd
        policy.max_daily_usd = payload.max_daily_usd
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
