"""Transaction intent evaluation endpoints."""

import redis
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db, get_redis
from app.engine.policy_engine import PolicyEngine
from app.schemas import EvaluateIntentRequest, EvaluateIntentResponse
from app.simulator import get_simulator
from app.simulator.base import TransactionSimulator

router = APIRouter(prefix="/v1", tags=["intent"])
_policy_engine = PolicyEngine()


@router.post("/evaluate-intent", response_model=EvaluateIntentResponse)
def evaluate_intent(
    payload: EvaluateIntentRequest,
    db: Session = Depends(get_db),
    redis_client: redis.Redis = Depends(get_redis),
    simulator: TransactionSimulator = Depends(get_simulator),
) -> EvaluateIntentResponse:
    """Evaluate a proposed transaction intent through policy rules and simulation."""
    return _policy_engine.evaluate_intent(
        payload, db, redis_client, simulator=simulator
    )
