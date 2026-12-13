"""Comprehensive unit and edge-case tests for the deterministic PolicyEngine."""

import uuid
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.db.models import AgentPolicy, AuditLog
from app.db.session import get_redis_client, get_session_factory, init_db
from app.engine.policy_engine import freeze_key, spend_key, velocity_key
from app.main import app
from app.schemas import EvaluateIntentRequest
from app.simulator import get_simulator
from app.simulator.base import SimulationResult, TransactionSimulator

APPROVED_CONTRACT = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
UNAPPROVED_CONTRACT = "0x1111111111111111111111111111111111111111"
APPROVED_SELECTOR = "0xa9059cbb"
UNAPPROVED_SELECTOR = "0x095ea7b3"
TRANSFER_CALLDATA = (
    "0xa9059cbb"
    "0000000000000000000000002222222222222222222222222222222222222222"
    "00000000000000000000000000000000000000000000000000000000000f4240"
)
UNAPPROVED_CALLDATA = (
    "0x095ea7b3"
    "0000000000000000000000002222222222222222222222222222222222222222"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
)


class _PassingStubSimulator(TransactionSimulator):
    """Lightweight passing simulator so Phase 1 tests remain isolated from RPC."""

    def simulate(self, intent: EvaluateIntentRequest) -> SimulationResult:
        return SimulationResult(success=True, gas_used=21000)


@pytest.fixture(scope="module")
def client() -> Generator[TestClient, None, None]:
    """Ensure DB tables exist and provide a FastAPI TestClient."""
    init_db()
    app.dependency_overrides[get_simulator] = lambda: _PassingStubSimulator()
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_simulator, None)


@pytest.fixture()
def agent_id() -> Generator[str, None, None]:
    """Provide an isolated agent_id and clean up PostgreSQL and Redis state."""
    uid = f"test-agent-{uuid.uuid4()}"
    yield uid

    redis_client = get_redis_client()
    redis_client.delete(freeze_key(uid), spend_key(uid), velocity_key(uid))

    db = get_session_factory()()
    try:
        db.query(AuditLog).filter(AuditLog.agent_id == uid).delete()
        db.query(AgentPolicy).filter(AgentPolicy.agent_id == uid).delete()
        db.commit()
    finally:
        db.close()


def _upsert_policy(
    client: TestClient,
    agent_id: str,
    *,
    max_tx_usd: str = "100.00",
    max_daily_usd: str = "500.00",
    allowed_contracts: list[str] | None = None,
    allowed_selectors: list[str] | None = None,
    max_tx_per_minute: int = 10,
    is_frozen: bool = False,
) -> None:
    response = client.post(
        "/v1/policies",
        json={
            "agent_id": agent_id,
            "max_tx_usd": max_tx_usd,
            "max_daily_usd": max_daily_usd,
            "allowed_contracts": (
                [APPROVED_CONTRACT] if allowed_contracts is None else allowed_contracts
            ),
            "allowed_selectors": (
                [APPROVED_SELECTOR] if allowed_selectors is None else allowed_selectors
            ),
            "max_tx_per_minute": max_tx_per_minute,
            "is_frozen": is_frozen,
        },
    )
    assert response.status_code == 200, response.text


def _get_audit_log(audit_id: str) -> AuditLog:
    db = get_session_factory()()
    try:
        entry = db.get(AuditLog, audit_id)
        assert entry is not None, f"AuditLog {audit_id} was not persisted"
        return entry
    finally:
        db.close()


def _get_agent_audits(agent_id: str) -> list[AuditLog]:
    db = get_session_factory()()
    try:
        return (
            db.query(AuditLog)
            .filter(AuditLog.agent_id == agent_id)
            .order_by(AuditLog.timestamp.asc())
            .all()
        )
    finally:
        db.close()


def test_valid_intent_allowed(client: TestClient, agent_id: str) -> None:
    """Valid intent matching contract, selector, spend, and velocity is ALLOWED."""
    _upsert_policy(client, agent_id)

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "to": APPROVED_CONTRACT,
            "value_usd": 25.5,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Pay vendor invoice #104",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "ALLOW"
    assert body["reason"] == "All policy and simulation checks passed"

    audit = _get_audit_log(body["audit_id"])
    assert audit.agent_id == agent_id
    assert audit.chain_id == 1
    assert audit.to_address == APPROVED_CONTRACT.lower()
    assert float(audit.value_usd) == pytest.approx(25.5)
    assert audit.data == TRANSFER_CALLDATA.lower()
    assert audit.reasoning == "Pay vendor invoice #104"
    assert audit.decision == "ALLOW"
    assert audit.reason == body["reason"]
    assert audit.simulation_status == "PASSED"


def test_unapproved_contract_blocked(client: TestClient, agent_id: str) -> None:
    """Intent targeting a contract outside allowed_contracts is BLOCKED."""
    _upsert_policy(client, agent_id)

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "to": UNAPPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Send funds to unknown contract",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert "allowed_contracts" in body["reason"]

    audit = _get_audit_log(body["audit_id"])
    assert audit.decision == "BLOCK"
    assert audit.to_address == UNAPPROVED_CONTRACT.lower()
    assert audit.reason == body["reason"]
    assert audit.simulation_status == "SKIPPED"


def test_unapproved_selector_blocked(client: TestClient, agent_id: str) -> None:
    """Intent calling an unapproved 4-byte ABI selector is BLOCKED."""
    _upsert_policy(client, agent_id)

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "to": APPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": UNAPPROVED_CALLDATA,
            "reasoning": "Approve unlimited token allowance",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert UNAPPROVED_SELECTOR in body["reason"]
    assert "allowed_selectors" in body["reason"]

    audit = _get_audit_log(body["audit_id"])
    assert audit.decision == "BLOCK"
    assert audit.data == UNAPPROVED_CALLDATA.lower()
    assert audit.reason == body["reason"]


def test_short_calldata_missing_selector_blocked(
    client: TestClient, agent_id: str
) -> None:
    """Non-empty calldata shorter than 4 bytes fails closed."""
    _upsert_policy(client, agent_id)

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "to": APPROVED_CONTRACT,
            "value_usd": 1.0,
            "data": "0x1234",
            "reasoning": "Truncated calldata",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert "4-byte ABI function selector" in body["reason"]

    audit = _get_audit_log(body["audit_id"])
    assert audit.decision == "BLOCK"
    assert audit.reason == body["reason"]


def test_single_tx_exceeds_max_tx_usd_blocked(
    client: TestClient, agent_id: str
) -> None:
    """Single transaction exceeding max_tx_usd is BLOCKED."""
    _upsert_policy(client, agent_id, max_tx_usd="100.00", max_daily_usd="500.00")

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "to": APPROVED_CONTRACT,
            "value_usd": 100.01,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Large single transfer",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert "per-transaction cap" in body["reason"]

    audit = _get_audit_log(body["audit_id"])
    assert audit.decision == "BLOCK"
    assert audit.reason == body["reason"]


def test_smurfing_rolling_daily_cap_blocked(
    client: TestClient, agent_id: str
) -> None:
    """Multiple micro-txs individually below max_tx_usd are blocked once 24h cap is exceeded."""
    _upsert_policy(
        client,
        agent_id,
        max_tx_usd="100.00",
        max_daily_usd="500.00",
        max_tx_per_minute=20,
    )

    # 9 x $55 = $495 <= $500 (ALLOW); 10th x $55 = $550 > $500 (BLOCK)
    decisions: list[str] = []
    audit_ids: list[str] = []
    for i in range(10):
        resp = client.post(
            "/v1/evaluate-intent",
            json={
                "agent_id": agent_id,
                "chain_id": 1,
                "to": APPROVED_CONTRACT,
                "value_usd": 55.0,
                "data": TRANSFER_CALLDATA,
                "reasoning": f"Split transfer #{i + 1}",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        decisions.append(body["decision"])
        audit_ids.append(body["audit_id"])
        if i == 9:
            assert "daily cap" in body["reason"]

    assert decisions == ["ALLOW"] * 9 + ["BLOCK"]

    audits = _get_agent_audits(agent_id)
    assert len(audits) == 10
    assert [a.id for a in audits] == audit_ids
    assert [a.decision for a in audits] == decisions


def test_velocity_circuit_breaker_blocks_and_freezes(
    client: TestClient, agent_id: str
) -> None:
    """Rapid-fire requests exceeding max_tx_per_minute block and freeze the agent."""
    _upsert_policy(
        client,
        agent_id,
        max_tx_usd="100.00",
        max_daily_usd="1000.00",
        max_tx_per_minute=3,
    )

    # First 3 requests succeed
    for i in range(3):
        resp = client.post(
            "/v1/evaluate-intent",
            json={
                "agent_id": agent_id,
                "chain_id": 1,
                "to": APPROVED_CONTRACT,
                "value_usd": 10.0,
                "data": TRANSFER_CALLDATA,
                "reasoning": f"Rapid tx #{i + 1}",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["decision"] == "ALLOW"

    # 4th request exceeds max_tx_per_minute=3 -> BLOCK and auto-freeze
    fourth = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "to": APPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Rapid tx #4 triggers velocity breaker",
        },
    )
    assert fourth.status_code == 200
    fourth_body = fourth.json()
    assert fourth_body["decision"] == "BLOCK"
    assert "Velocity circuit breaker" in fourth_body["reason"]

    # Confirm durable freeze in both PostgreSQL and Redis
    db = get_session_factory()()
    try:
        policy = db.get(AgentPolicy, agent_id)
        assert policy is not None and policy.is_frozen is True
    finally:
        db.close()
    assert get_redis_client().get(freeze_key(agent_id)) == "1"

    # 5th valid request is immediately blocked at the Kill-Switch / Freeze check
    fifth = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "to": APPROVED_CONTRACT,
            "value_usd": 5.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Subsequent request while frozen",
        },
    )
    assert fifth.status_code == 200
    fifth_body = fifth.json()
    assert fifth_body["decision"] == "BLOCK"
    assert "frozen" in fifth_body["reason"].lower()

    audits = _get_agent_audits(agent_id)
    assert len(audits) == 5
    assert [a.decision for a in audits] == ["ALLOW", "ALLOW", "ALLOW", "BLOCK", "BLOCK"]


def test_unknown_agent_fails_closed_and_logs_audit(
    client: TestClient, agent_id: str
) -> None:
    """Agent without a policy fails closed and still records an audit log."""
    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "to": APPROVED_CONTRACT,
            "value_usd": 1.0,
            "data": "0x",
            "reasoning": "Unconfigured agent attempt",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert "No policy configured" in body["reason"]

    audit = _get_audit_log(body["audit_id"])
    assert audit.decision == "BLOCK"
    assert audit.agent_id == agent_id


def test_manual_freeze_blocks_valid_intent(
    client: TestClient, agent_id: str
) -> None:
    """Explicitly frozen agent is blocked even on a valid intent."""
    _upsert_policy(client, agent_id, is_frozen=True)

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "to": APPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Attempt while manually frozen",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert "frozen" in body["reason"].lower()

    audit = _get_audit_log(body["audit_id"])
    assert audit.decision == "BLOCK"
