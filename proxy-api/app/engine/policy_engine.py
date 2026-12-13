"""Deterministic fail-closed policy engine for AI agent transaction intents."""

import time
import uuid
from decimal import Decimal

import redis
from sqlalchemy.orm import Session

from app.db.models import AgentPolicy, AuditLog
from app.schemas import EvaluateIntentRequest, EvaluateIntentResponse

_DAILY_WINDOW_SECONDS = 86_400
_DAILY_WINDOW_MS = _DAILY_WINDOW_SECONDS * 1000
_VELOCITY_WINDOW_SECONDS = 60
_VELOCITY_WINDOW_MS = _VELOCITY_WINDOW_SECONDS * 1000


def freeze_key(agent_id: str) -> str:
    """Redis key storing immediate freeze/kill-switch state for an agent."""
    return f"guardrail:freeze:{agent_id}"


def spend_key(agent_id: str) -> str:
    """Redis sorted-set key tracking 24h rolling approved USD spend."""
    return f"guardrail:spend:{agent_id}"


def velocity_key(agent_id: str) -> str:
    """Redis sorted-set key tracking 60s transaction attempt velocity."""
    return f"guardrail:velocity:{agent_id}"


def _persist_audit_log(
    db: Session,
    intent: EvaluateIntentRequest,
    decision: str,
    reason: str,
) -> AuditLog:
    """Append an immutable evaluation record to audit_logs and commit."""
    entry = AuditLog(
        agent_id=intent.agent_id,
        chain_id=intent.chain_id,
        to_address=intent.to.lower(),
        value_usd=intent.value_usd,
        data=intent.data.lower(),
        reasoning=intent.reasoning,
        decision=decision,
        reason=reason,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


class PolicyEngine:
    """Evaluates transaction intents in strict fail-closed order."""

    def evaluate_intent(
        self,
        intent: EvaluateIntentRequest,
        db: Session,
        redis_client: redis.Redis,
    ) -> EvaluateIntentResponse:
        """Evaluate an intent against all policy rules and persist an audit log."""
        policy = db.get(AgentPolicy, intent.agent_id)
        if policy is None:
            return self._block(db, intent, "No policy configured for agent")

        # 1. Kill-Switch / Freeze Check
        if policy.is_frozen or bool(redis_client.get(freeze_key(intent.agent_id))):
            return self._block(db, intent, "Kill-switch active: agent is frozen")

        # 2. Allowlist Validation (target contract & 4-byte ABI selector)
        target = intent.to.lower()
        allowed_contracts = {addr.lower() for addr in (policy.allowed_contracts or [])}
        if target not in allowed_contracts:
            return self._block(
                db,
                intent,
                f"Target contract {target} is not in allowed_contracts",
            )

        calldata = intent.data.lower()
        if len(calldata) > 2:
            if len(calldata) < 10:
                return self._block(
                    db,
                    intent,
                    "Invalid calldata: missing 4-byte ABI function selector",
                )
            selector = calldata[:10]
            allowed_selectors = {s.lower() for s in (policy.allowed_selectors or [])}
            if selector not in allowed_selectors:
                return self._block(
                    db,
                    intent,
                    f"ABI function selector {selector} is not in allowed_selectors",
                )

        # 3. Per-Transaction Spend Cap
        max_tx_usd = Decimal(policy.max_tx_usd)
        if intent.value_usd > max_tx_usd:
            return self._block(
                db,
                intent,
                f"Transaction value ${intent.value_usd} exceeds per-transaction cap of ${max_tx_usd}",
            )

        # 4. Rolling 24-Hour Spend Cap
        now_ms = int(time.time() * 1000)
        s_key = spend_key(intent.agent_id)
        redis_client.zremrangebyscore(s_key, "-inf", now_ms - _DAILY_WINDOW_MS)
        active_entries = redis_client.zrange(s_key, 0, -1)
        current_24h_spend = sum(
            (Decimal(item.rsplit(":", 1)[1]) for item in active_entries),
            Decimal("0"),
        )
        max_daily_usd = Decimal(policy.max_daily_usd)
        projected_spend = current_24h_spend + intent.value_usd
        if projected_spend > max_daily_usd:
            return self._block(
                db,
                intent,
                f"Cumulative 24h spend ${projected_spend} exceeds daily cap of ${max_daily_usd}",
            )

        # 5. Velocity Circuit Breaker (60-second sliding window)
        v_key = velocity_key(intent.agent_id)
        pipe = redis_client.pipeline()
        pipe.zremrangebyscore(v_key, "-inf", now_ms - _VELOCITY_WINDOW_MS)
        pipe.zadd(v_key, {f"{now_ms}:{uuid.uuid4()}": now_ms})
        pipe.zcard(v_key)
        pipe.expire(v_key, _VELOCITY_WINDOW_SECONDS)
        _, _, attempt_count, _ = pipe.execute()

        if attempt_count > policy.max_tx_per_minute:
            redis_client.set(freeze_key(intent.agent_id), "1")
            policy.is_frozen = True
            return self._block(
                db,
                intent,
                (
                    f"Velocity circuit breaker triggered "
                    f"({attempt_count} > {policy.max_tx_per_minute} tx/min); agent frozen"
                ),
            )

        # 6. Approved: record USD spend in rolling 24h window and persist ALLOW audit log
        redis_client.zadd(s_key, {f"{uuid.uuid4()}:{intent.value_usd}": now_ms})
        redis_client.expire(s_key, _DAILY_WINDOW_SECONDS)
        return self._allow(db, intent, "All policy checks passed")

    def _allow(
        self,
        db: Session,
        intent: EvaluateIntentRequest,
        reason: str,
    ) -> EvaluateIntentResponse:
        entry = _persist_audit_log(db, intent, "ALLOW", reason)
        return EvaluateIntentResponse(decision="ALLOW", reason=reason, audit_id=entry.id)

    def _block(
        self,
        db: Session,
        intent: EvaluateIntentRequest,
        reason: str,
    ) -> EvaluateIntentResponse:
        entry = _persist_audit_log(db, intent, "BLOCK", reason)
        return EvaluateIntentResponse(decision="BLOCK", reason=reason, audit_id=entry.id)
