"""Deterministic fail-closed policy engine, simulation pipeline, and HITL escalation."""

import time
import uuid
from decimal import Decimal
from typing import Any

import redis
from sqlalchemy.orm import Session

from app.db.models import AgentPolicy, AuditLog, PendingApproval
from app.notifications.webhook import WebhookNotifier, get_notifier
from app.schemas import EvaluateIntentRequest, EvaluateIntentResponse
from app.simulator import get_simulator
from app.simulator.base import SimulationUnavailableError, TransactionSimulator
from app.simulator.detectors import evaluate_simulation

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


def get_rolling_24h_spend(
    redis_client: redis.Redis,
    agent_id: str,
    now_ms: int | None = None,
) -> Decimal:
    """Prune expired entries and return cumulative approved 24h USD spend."""
    ts_ms = int(time.time() * 1000) if now_ms is None else now_ms
    s_key = spend_key(agent_id)
    redis_client.zremrangebyscore(s_key, "-inf", ts_ms - _DAILY_WINDOW_MS)
    active_entries = redis_client.zrange(s_key, 0, -1)
    return sum(
        (Decimal(item.rsplit(":", 1)[1]) for item in active_entries),
        Decimal("0"),
    )


def record_approved_spend(
    redis_client: redis.Redis,
    agent_id: str,
    value_usd: Decimal,
    now_ms: int | None = None,
) -> None:
    """Record an approved USD spend entry in the 24h rolling Redis window."""
    ts_ms = int(time.time() * 1000) if now_ms is None else now_ms
    s_key = spend_key(agent_id)
    redis_client.zadd(s_key, {f"{uuid.uuid4()}:{value_usd}": ts_ms})
    redis_client.expire(s_key, _DAILY_WINDOW_SECONDS)


def _persist_audit_log(
    db: Session,
    intent: EvaluateIntentRequest,
    decision: str,
    reason: str,
    simulation_status: str,
    simulation_summary: dict[str, Any] | None,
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
        simulation_status=simulation_status,
        simulation_summary=simulation_summary,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return entry


class PolicyEngine:
    """Evaluates transaction intents through Phase 1, Phase 2, and HITL escalation."""

    def evaluate_intent(
        self,
        intent: EvaluateIntentRequest,
        db: Session,
        redis_client: redis.Redis,
        simulator: TransactionSimulator | None = None,
        notifier: WebhookNotifier | None = None,
    ) -> EvaluateIntentResponse:
        """Evaluate an intent in strict fail-closed order and persist an audit log."""
        policy = db.get(AgentPolicy, intent.agent_id)
        if policy is None:
            return self._block(
                db,
                intent,
                "No policy configured for agent",
                simulation_status="SKIPPED",
            )

        # 1. Kill-Switch / Freeze Check
        if policy.is_frozen or bool(redis_client.get(freeze_key(intent.agent_id))):
            return self._block(
                db,
                intent,
                "Kill-switch active: agent is frozen",
                simulation_status="SKIPPED",
            )

        # 2. Allowlist Validation (target contract & 4-byte ABI selector)
        target = intent.to.lower()
        allowed_contracts = {addr.lower() for addr in (policy.allowed_contracts or [])}
        if target not in allowed_contracts:
            return self._block(
                db,
                intent,
                f"Target contract {target} is not in allowed_contracts",
                simulation_status="SKIPPED",
            )

        calldata = intent.data.lower()
        if len(calldata) > 2:
            if len(calldata) < 10:
                return self._block(
                    db,
                    intent,
                    "Invalid calldata: missing 4-byte ABI function selector",
                    simulation_status="SKIPPED",
                )
            selector = calldata[:10]
            allowed_selectors = {s.lower() for s in (policy.allowed_selectors or [])}
            if selector not in allowed_selectors:
                return self._block(
                    db,
                    intent,
                    f"ABI function selector {selector} is not in allowed_selectors",
                    simulation_status="SKIPPED",
                )

        # 3. Per-Transaction Spend Cap
        max_tx_usd = Decimal(policy.max_tx_usd)
        if intent.value_usd > max_tx_usd:
            return self._block(
                db,
                intent,
                f"Transaction value ${intent.value_usd} exceeds per-transaction cap of ${max_tx_usd}",
                simulation_status="SKIPPED",
            )

        # 4. Rolling 24-Hour Spend Cap
        now_ms = int(time.time() * 1000)
        current_24h_spend = get_rolling_24h_spend(
            redis_client, intent.agent_id, now_ms=now_ms
        )
        max_daily_usd = Decimal(policy.max_daily_usd)
        projected_spend = current_24h_spend + intent.value_usd
        if projected_spend > max_daily_usd:
            return self._block(
                db,
                intent,
                f"Cumulative 24h spend ${projected_spend} exceeds daily cap of ${max_daily_usd}",
                simulation_status="SKIPPED",
            )

        # 5. Velocity Circuit Breaker (60-second sliding window)
        v_key = velocity_key(intent.agent_id)
        pipe = redis_client.pipeline()
        pipe.zremrangebyscore(v_key, "-inf", now_ms - _VELOCITY_WINDOW_MS)
        pipe.zadd(v_key, {f"{now_ms}:{uuid.uuid4()}": now_ms})
        pipe.zcard(v_key)
        pipe.expire(v_key, _VELOCITY_WINDOW_SECONDS)
        _, _, attempt_count, _ = pipe.execute()

        active_notifier = notifier if notifier is not None else get_notifier()

        if attempt_count > policy.max_tx_per_minute:
            redis_client.set(freeze_key(intent.agent_id), "1")
            policy.is_frozen = True
            freeze_reason = (
                f"Velocity circuit breaker triggered "
                f"({attempt_count} > {policy.max_tx_per_minute} tx/min); agent frozen"
            )
            resp = self._block(
                db,
                intent,
                freeze_reason,
                simulation_status="SKIPPED",
            )
            active_notifier.notify_freeze(agent_id=intent.agent_id, reason=freeze_reason)
            return resp

        # 6. Phase 2: Pre-Execution Transaction Simulation & Exploit Detection
        active_simulator = simulator if simulator is not None else get_simulator()
        try:
            sim_result = active_simulator.simulate(intent)
        except SimulationUnavailableError as exc:
            return self._block(
                db,
                intent,
                "SIMULATION_UNAVAILABLE",
                simulation_status="ERROR",
                simulation_summary={"error": str(exc)},
            )
        except Exception as exc:
            return self._block(
                db,
                intent,
                "SIMULATION_UNAVAILABLE",
                simulation_status="ERROR",
                simulation_summary={"error": f"Unexpected simulator error: {exc}"},
            )

        sim_passed, sim_reason = evaluate_simulation(intent, policy, sim_result)
        sim_summary = sim_result.to_summary()
        if not sim_passed:
            return self._block(
                db,
                intent,
                sim_reason,
                simulation_status="BLOCKED",
                simulation_summary=sim_summary,
            )

        # 7. Human-in-the-Loop (HITL) Escalation Check
        if policy.hitl_threshold_usd is not None and intent.value_usd > Decimal(
            policy.hitl_threshold_usd
        ):
            hitl_reason = (
                f"Transaction value ${intent.value_usd} exceeds HITL threshold "
                f"of ${Decimal(policy.hitl_threshold_usd)}; awaiting operator approval"
            )
            entry = AuditLog(
                agent_id=intent.agent_id,
                chain_id=intent.chain_id,
                to_address=intent.to.lower(),
                value_usd=intent.value_usd,
                data=intent.data.lower(),
                reasoning=intent.reasoning,
                decision="PENDING_APPROVAL",
                reason=hitl_reason,
                simulation_status="PASSED",
                simulation_summary=sim_summary,
            )
            db.add(entry)
            db.flush()
            db.add(
                PendingApproval(
                    audit_id=entry.id,
                    agent_id=intent.agent_id,
                    status="PENDING",
                )
            )
            db.commit()
            db.refresh(entry)
            active_notifier.notify_hitl_escalation(
                agent_id=intent.agent_id,
                audit_id=entry.id,
                to_address=intent.to.lower(),
                value_usd=intent.value_usd,
                reasoning=intent.reasoning,
            )
            return EvaluateIntentResponse(
                decision="PENDING_APPROVAL",
                reason=hitl_reason,
                audit_id=entry.id,
            )

        # 8. Approved: record USD spend in rolling 24h window and persist ALLOW audit log
        record_approved_spend(redis_client, intent.agent_id, intent.value_usd, now_ms=now_ms)
        return self._allow(
            db,
            intent,
            sim_reason,
            simulation_status="PASSED",
            simulation_summary=sim_summary,
        )

    def _allow(
        self,
        db: Session,
        intent: EvaluateIntentRequest,
        reason: str,
        *,
        simulation_status: str,
        simulation_summary: dict[str, Any] | None = None,
    ) -> EvaluateIntentResponse:
        entry = _persist_audit_log(
            db, intent, "ALLOW", reason, simulation_status, simulation_summary
        )
        return EvaluateIntentResponse(decision="ALLOW", reason=reason, audit_id=entry.id)

    def _block(
        self,
        db: Session,
        intent: EvaluateIntentRequest,
        reason: str,
        *,
        simulation_status: str,
        simulation_summary: dict[str, Any] | None = None,
    ) -> EvaluateIntentResponse:
        entry = _persist_audit_log(
            db, intent, "BLOCK", reason, simulation_status, simulation_summary
        )
        return EvaluateIntentResponse(decision="BLOCK", reason=reason, audit_id=entry.id)
