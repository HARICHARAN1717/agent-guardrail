"""Unit and integration tests for HITL escalation, kill-switch, audit logs, and webhooks."""

import logging
import uuid
from collections.abc import Generator
from decimal import Decimal
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.db.models import AgentPolicy, AuditLog, PendingApproval
from app.db.session import get_redis_client, get_session_factory, init_db
from app.engine.policy_engine import freeze_key, spend_key, velocity_key
from app.main import app
from app.notifications.webhook import WebhookNotifier, get_notifier
from app.schemas import EvaluateIntentRequest
from app.simulator import get_simulator
from app.simulator.base import SimulationResult, TransactionSimulator

APPROVED_CONTRACT = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
APPROVED_SELECTOR = "0xa9059cbb"
TRANSFER_CALLDATA = (
    "0xa9059cbb"
    "0000000000000000000000002222222222222222222222222222222222222222"
    "00000000000000000000000000000000000000000000000000000000000f4240"
)


class _PassingSimulator(TransactionSimulator):
    def simulate(self, intent: EvaluateIntentRequest) -> SimulationResult:
        return SimulationResult(success=True, gas_used=42_000)


@pytest.fixture(scope="module")
def client() -> Generator[TestClient, None, None]:
    """Ensure DB tables exist and yield a FastAPI TestClient."""
    init_db()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def agent_id() -> Generator[str, None, None]:
    """Provide an isolated agent_id and clean up DB, Redis, and overrides."""
    uid = f"hitl-agent-{uuid.uuid4()}"
    yield uid

    app.dependency_overrides.pop(get_simulator, None)
    app.dependency_overrides.pop(get_notifier, None)
    redis_client = get_redis_client()
    redis_client.delete(freeze_key(uid), spend_key(uid), velocity_key(uid))

    db = get_session_factory()()
    try:
        db.query(PendingApproval).filter(PendingApproval.agent_id == uid).delete()
        db.query(AuditLog).filter(AuditLog.agent_id == uid).delete()
        db.query(AgentPolicy).filter(AgentPolicy.agent_id == uid).delete()
        db.commit()
    finally:
        db.close()


def _upsert_policy(
    client: TestClient,
    agent_id: str,
    *,
    max_tx_usd: str = "2000.00",
    max_daily_usd: str = "5000.00",
    hitl_threshold_usd: str | None = "1000.00",
) -> None:
    resp = client.post(
        "/v1/policies",
        json={
            "agent_id": agent_id,
            "max_tx_usd": max_tx_usd,
            "max_daily_usd": max_daily_usd,
            "hitl_threshold_usd": hitl_threshold_usd,
            "allowed_contracts": [APPROVED_CONTRACT],
            "allowed_selectors": [APPROVED_SELECTOR],
            "max_tx_per_minute": 10,
            "is_frozen": False,
        },
    )
    assert resp.status_code == 200, resp.text


def test_hitl_escalation_and_approve_flow(
    client: TestClient, agent_id: str
) -> None:
    """High-value valid tx triggers PENDING_APPROVAL, webhook, and APPROVE flow."""
    _upsert_policy(client, agent_id)
    mock_http = MagicMock()
    notifier = WebhookNotifier(
        slack_webhook_url="https://hooks.slack.test/services/demo",
        http_client=mock_http,
    )
    app.dependency_overrides[get_simulator] = lambda: _PassingSimulator()
    app.dependency_overrides[get_notifier] = lambda: notifier

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 31337,
            "to": APPROVED_CONTRACT,
            "value_usd": 1500.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Treasury rebalance transfer",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "PENDING_APPROVAL"
    audit_id = body["audit_id"]
    assert mock_http.post.call_count == 1

    # Daily spend is not consumed while awaiting approval
    assert get_redis_client().zcard(spend_key(agent_id)) == 0

    pending_resp = client.get("/v1/approvals/pending")
    assert pending_resp.status_code == 200
    matching = [item for item in pending_resp.json() if item["audit_id"] == audit_id]
    assert len(matching) == 1
    assert matching[0]["agent_id"] == agent_id
    assert Decimal(str(matching[0]["value_usd"])) == Decimal("1500.000000")

    # Operator approves
    resolve_resp = client.post(
        f"/v1/approvals/{audit_id}/resolve",
        json={"action": "APPROVE", "note": "Verified invoice"},
    )
    assert resolve_resp.status_code == 200
    resolved = resolve_resp.json()
    assert resolved["status"] == "APPROVED"
    assert resolved["decision"] == "ALLOW"

    # Spend is now recorded and queue is cleared
    assert get_redis_client().zcard(spend_key(agent_id)) == 1
    pending_after = client.get("/v1/approvals/pending").json()
    assert all(item["audit_id"] != audit_id for item in pending_after)

    # Double resolution fails with 409
    dup = client.post(
        f"/v1/approvals/{audit_id}/resolve",
        json={"action": "REJECT"},
    )
    assert dup.status_code == 409


def test_hitl_reject_flow_leaves_spend_untouched(
    client: TestClient, agent_id: str
) -> None:
    """Rejecting a pending approval blocks execution without consuming spend."""
    _upsert_policy(client, agent_id)
    app.dependency_overrides[get_simulator] = lambda: _PassingSimulator()

    eval_resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 31337,
            "to": APPROVED_CONTRACT,
            "value_usd": 1250.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Suspicious high-value transfer",
        },
    )
    assert eval_resp.status_code == 200
    audit_id = eval_resp.json()["audit_id"]

    reject_resp = client.post(
        f"/v1/approvals/{audit_id}/resolve",
        json={"action": "REJECT", "note": "Unexpected counterparty"},
    )
    assert reject_resp.status_code == 200
    assert reject_resp.json()["status"] == "REJECTED"
    assert reject_resp.json()["decision"] == "BLOCK"
    assert get_redis_client().zcard(spend_key(agent_id)) == 0


def test_list_policies_and_kill_switch_freeze_unfreeze(
    client: TestClient, agent_id: str
) -> None:
    """GET /v1/policies and freeze/unfreeze endpoints manage state and spend."""
    _upsert_policy(client, agent_id, hitl_threshold_usd="1000.00")
    mock_http = MagicMock()
    notifier = WebhookNotifier(
        telegram_bot_token="bot-token-placeholder",
        telegram_chat_id="12345",
        http_client=mock_http,
    )
    app.dependency_overrides[get_simulator] = lambda: _PassingSimulator()
    app.dependency_overrides[get_notifier] = lambda: notifier

    # Spend $200
    allow_resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 31337,
            "to": APPROVED_CONTRACT,
            "value_usd": 200.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Routine payment",
        },
    )
    assert allow_resp.json()["decision"] == "ALLOW"

    # Create a pending approval too
    pend_resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 31337,
            "to": APPROVED_CONTRACT,
            "value_usd": 1500.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Pending high-value payment",
        },
    )
    pending_audit_id = pend_resp.json()["audit_id"]

    policies_resp = client.get("/v1/policies")
    assert policies_resp.status_code == 200
    entry = [p for p in policies_resp.json() if p["agent_id"] == agent_id][0]
    assert Decimal(str(entry["daily_spent_usd"])) == Decimal("200")
    assert entry["is_frozen"] is False

    # Freeze via emergency kill-switch
    freeze_resp = client.post(f"/v1/agents/{agent_id}/freeze")
    assert freeze_resp.status_code == 200
    assert freeze_resp.json()["is_frozen"] is True
    assert mock_http.post.call_count >= 1

    # Valid $1 tx is blocked while frozen
    blocked_resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 31337,
            "to": APPROVED_CONTRACT,
            "value_usd": 1.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Small transfer while frozen",
        },
    )
    assert blocked_resp.json()["decision"] == "BLOCK"

    # Approving pending tx while frozen fails closed with 409
    approve_while_frozen = client.post(
        f"/v1/approvals/{pending_audit_id}/resolve",
        json={"action": "APPROVE"},
    )
    assert approve_while_frozen.status_code == 409

    # Unfreeze restores execution
    unfreeze_resp = client.post(f"/v1/agents/{agent_id}/unfreeze")
    assert unfreeze_resp.status_code == 200
    assert unfreeze_resp.json()["is_frozen"] is False

    restored_resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 31337,
            "to": APPROVED_CONTRACT,
            "value_usd": 1.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Small transfer after unfreeze",
        },
    )
    assert restored_resp.json()["decision"] == "ALLOW"


def test_audit_logs_pagination_and_filtering(
    client: TestClient, agent_id: str
) -> None:
    """GET /v1/audit-logs supports agent_id, decision, limit, and offset."""
    _upsert_policy(client, agent_id, max_tx_usd="100.00", hitl_threshold_usd=None)
    app.dependency_overrides[get_simulator] = lambda: _PassingSimulator()

    for amount in (10.0, 20.0, 150.0):
        client.post(
            "/v1/evaluate-intent",
            json={
                "agent_id": agent_id,
                "chain_id": 31337,
                "to": APPROVED_CONTRACT,
                "value_usd": amount,
                "data": TRANSFER_CALLDATA,
                "reasoning": f"Tx ${amount}",
            },
        )

    all_logs = client.get(f"/v1/audit-logs?agent_id={agent_id}&limit=2&offset=0")
    assert all_logs.status_code == 200
    payload = all_logs.json()
    assert payload["total"] == 3
    assert len(payload["items"]) == 2

    only_blocks = client.get(
        f"/v1/audit-logs?agent_id={agent_id}&decision=BLOCK"
    )
    assert only_blocks.status_code == 200
    assert only_blocks.json()["total"] == 1
    assert only_blocks.json()["items"][0]["decision"] == "BLOCK"


def test_webhook_notifier_unconfigured_logs_gracefully(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """WebhookNotifier logs locally when no Slack/Telegram URLs are configured."""
    notifier = WebhookNotifier()
    with caplog.at_level(logging.INFO, logger="guardrail.notifications"):
        notifier.notify_hitl_escalation(
            agent_id="demo-agent",
            audit_id="audit-123",
            to_address=APPROVED_CONTRACT.lower(),
            value_usd=Decimal("1500"),
            reasoning="Test alert",
        )
    assert "HITL APPROVAL REQUIRED" in caplog.text
