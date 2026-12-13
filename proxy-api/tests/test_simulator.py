"""Comprehensive unit and integration tests for Phase 2 transaction simulation."""

import uuid
from collections.abc import Generator
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from eth_abi import encode as abi_encode
from fastapi.testclient import TestClient
from web3.exceptions import ContractLogicError

from app.db.models import AgentPolicy, AuditLog
from app.db.session import get_redis_client, get_session_factory, init_db
from app.engine.policy_engine import freeze_key, spend_key, velocity_key
from app.main import app
from app.schemas import EvaluateIntentRequest
from app.simulator import get_simulator
from app.simulator.anvil_simulator import AnvilSimulator
from app.simulator.base import (
    APPROVAL_TOPIC,
    BalanceDelta,
    SimulationResult,
    SimulationUnavailableError,
    TransactionSimulator,
)
from app.simulator.tenderly_simulator import TenderlySimulator

AGENT_WALLET = "0x3333333333333333333333333333333333333333"
APPROVED_CONTRACT = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
UNAPPROVED_CONTRACT = "0x1111111111111111111111111111111111111111"
ATTACKER_SPENDER = "0x9999999999999999999999999999999999999999"

TRANSFER_SELECTOR = "0xa9059cbb"
APPROVE_SELECTOR = "0x095ea7b3"
SWAP_SELECTOR = "0x12345678"

TRANSFER_CALLDATA = (
    TRANSFER_SELECTOR
    + abi_encode(
        ["address", "uint256"],
        ["0x2222222222222222222222222222222222222222", 1_000_000],
    ).hex()
)
UNLIMITED_APPROVE_CALLDATA = (
    APPROVE_SELECTOR
    + abi_encode(["address", "uint256"], [ATTACKER_SPENDER, 2**256 - 1]).hex()
)
SAFE_SWAP_CALLDATA = SWAP_SELECTOR + "00" * 32


@pytest.fixture(scope="module")
def client() -> Generator[TestClient, None, None]:
    """Ensure DB tables exist and yield a TestClient."""
    init_db()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def agent_id() -> Generator[str, None, None]:
    """Provide an isolated agent_id and clean up PostgreSQL, Redis, and overrides."""
    uid = f"sim-agent-{uuid.uuid4()}"
    yield uid

    app.dependency_overrides.pop(get_simulator, None)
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
    allowed_selectors: list[str] | None = None,
    max_tx_usd: str = "100.00",
    max_daily_usd: str = "500.00",
) -> None:
    resp = client.post(
        "/v1/policies",
        json={
            "agent_id": agent_id,
            "max_tx_usd": max_tx_usd,
            "max_daily_usd": max_daily_usd,
            "allowed_contracts": [APPROVED_CONTRACT],
            "allowed_selectors": (
                [TRANSFER_SELECTOR, APPROVE_SELECTOR, SWAP_SELECTOR]
                if allowed_selectors is None
                else allowed_selectors
            ),
            "max_tx_per_minute": 10,
            "is_frozen": False,
        },
    )
    assert resp.status_code == 200, resp.text


def _get_audit_log(audit_id: str) -> AuditLog:
    db = get_session_factory()()
    try:
        entry = db.get(AuditLog, audit_id)
        assert entry is not None
        return entry
    finally:
        db.close()


def _make_mock_web3(
    *,
    call_side_effect: Exception | None = None,
    gas_used: int = 45_000,
    trace_response: dict[str, Any] | None = None,
) -> MagicMock:
    w3 = MagicMock()
    if call_side_effect is not None:
        w3.eth.call.side_effect = call_side_effect
    else:
        w3.eth.call.return_value = b""
    w3.eth.estimate_gas.return_value = gas_used
    w3.manager.request_blocking.return_value = (
        trace_response if trace_response is not None else {"logs": []}
    )
    return w3


def test_clean_transaction_passes_phase1_and_phase2(
    client: TestClient, agent_id: str
) -> None:
    """Clean transaction passes Phase 1 and AnvilSimulator Phase 2 and updates spend."""
    _upsert_policy(client, agent_id)
    mock_w3 = _make_mock_web3(gas_used=52_000)
    app.dependency_overrides[get_simulator] = lambda: AnvilSimulator(
        rpc_url="http://localhost:8545",
        web3_client=mock_w3,
    )

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "from_address": AGENT_WALLET,
            "to": APPROVED_CONTRACT,
            "value_usd": 25.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Valid simulated ERC-20 transfer",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "ALLOW"

    audit = _get_audit_log(body["audit_id"])
    assert audit.decision == "ALLOW"
    assert audit.simulation_status == "PASSED"
    assert audit.simulation_summary is not None
    assert audit.simulation_summary["gas_used"] == 52_000
    assert get_redis_client().zcard(spend_key(agent_id)) == 1


def test_reverting_contract_call_blocked(client: TestClient, agent_id: str) -> None:
    """Reverting simulation is blocked and does not consume 24h spend quota."""
    _upsert_policy(client, agent_id)
    mock_w3 = _make_mock_web3(
        call_side_effect=ContractLogicError("execution reverted: insufficient liquidity")
    )
    app.dependency_overrides[get_simulator] = lambda: AnvilSimulator(
        rpc_url="http://localhost:8545",
        web3_client=mock_w3,
    )

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "from_address": AGENT_WALLET,
            "to": APPROVED_CONTRACT,
            "value_usd": 25.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Attempt swap with insufficient liquidity",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert "insufficient liquidity" in body["reason"]

    audit = _get_audit_log(body["audit_id"])
    assert audit.decision == "BLOCK"
    assert audit.simulation_status == "BLOCKED"
    assert audit.simulation_summary is not None
    assert audit.simulation_summary["success"] is False
    assert get_redis_client().zcard(spend_key(agent_id)) == 0


def test_unlimited_erc20_approval_calldata_blocked(
    client: TestClient, agent_id: str
) -> None:
    """Unlimited approve(spender, uint256.max) in calldata is blocked by Phase 2."""
    _upsert_policy(client, agent_id)
    mock_w3 = _make_mock_web3()
    app.dependency_overrides[get_simulator] = lambda: AnvilSimulator(
        rpc_url="http://localhost:8545",
        web3_client=mock_w3,
    )

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "from_address": AGENT_WALLET,
            "to": APPROVED_CONTRACT,
            "value_usd": 0.0,
            "data": UNLIMITED_APPROVE_CALLDATA,
            "reasoning": "Grant max token approval",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert "Unlimited ERC-20 approval" in body["reason"]

    audit = _get_audit_log(body["audit_id"])
    assert audit.decision == "BLOCK"
    assert audit.simulation_status == "BLOCKED"


def test_unlimited_erc20_approval_event_log_blocked(
    client: TestClient, agent_id: str
) -> None:
    """Indirect transaction emitting an unlimited Approval event log is blocked."""
    _upsert_policy(client, agent_id)
    owner_topic = "0x" + AGENT_WALLET[2:].rjust(64, "0")
    spender_topic = "0x" + ATTACKER_SPENDER[2:].rjust(64, "0")
    max_uint_data = "0x" + "ff" * 32
    mock_w3 = _make_mock_web3(
        trace_response={
            "logs": [
                {
                    "address": APPROVED_CONTRACT.lower(),
                    "topics": [APPROVAL_TOPIC, owner_topic, spender_topic],
                    "data": max_uint_data,
                }
            ]
        }
    )
    app.dependency_overrides[get_simulator] = lambda: AnvilSimulator(
        rpc_url="http://localhost:8545",
        web3_client=mock_w3,
    )

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "from_address": AGENT_WALLET,
            "to": APPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": SAFE_SWAP_CALLDATA,
            "reasoning": "Indirect call with hidden unlimited approval",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert "Unlimited ERC-20 approval" in body["reason"]

    audit = _get_audit_log(body["audit_id"])
    assert audit.simulation_status == "BLOCKED"


class _DrainStubSimulator(TransactionSimulator):
    def __init__(self, deltas: list[BalanceDelta]) -> None:
        self._deltas = deltas

    def simulate(self, intent: EvaluateIntentRequest) -> SimulationResult:
        return SimulationResult(
            success=True,
            gas_used=60_000,
            balance_deltas=self._deltas,
        )


def test_hidden_drain_outflow_exceeding_declared_value_blocked(
    client: TestClient, agent_id: str
) -> None:
    """Hidden drain where simulated USD outflow exceeds declared value_usd is blocked."""
    _upsert_policy(client, agent_id, max_tx_usd="100.00", max_daily_usd="500.00")
    app.dependency_overrides[get_simulator] = lambda: _DrainStubSimulator(
        [
            BalanceDelta(
                address=AGENT_WALLET.lower(),
                asset=APPROVED_CONTRACT.lower(),
                delta_raw=-250_000_000,
                delta_usd=Decimal("-250.00"),
                recipient=APPROVED_CONTRACT.lower(),
            )
        ]
    )

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "from_address": AGENT_WALLET,
            "to": APPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": SAFE_SWAP_CALLDATA,
            "reasoning": "Claimed $10 transfer actually drains $250",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert "Hidden drain detected" in body["reason"]

    audit = _get_audit_log(body["audit_id"])
    assert audit.simulation_status == "BLOCKED"
    assert get_redis_client().zcard(spend_key(agent_id)) == 0


def test_hidden_drain_unapproved_recipient_blocked(
    client: TestClient, agent_id: str
) -> None:
    """Outflow transferred to an unapproved recipient is blocked even at $0 delta."""
    _upsert_policy(client, agent_id)
    app.dependency_overrides[get_simulator] = lambda: _DrainStubSimulator(
        [
            BalanceDelta(
                address=AGENT_WALLET.lower(),
                asset="NATIVE",
                delta_raw=-1_000_000_000_000_000,
                delta_usd=Decimal("-2.00"),
                recipient=ATTACKER_SPENDER.lower(),
            )
        ]
    )

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "from_address": AGENT_WALLET,
            "to": APPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": SAFE_SWAP_CALLDATA,
            "reasoning": "Hidden internal transfer to attacker",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert "unapproved recipient" in body["reason"]

    audit = _get_audit_log(body["audit_id"])
    assert audit.simulation_status == "BLOCKED"


def test_simulator_timeout_fails_closed(client: TestClient, agent_id: str) -> None:
    """RPC timeout fails closed with BLOCK, SIMULATION_UNAVAILABLE, and ERROR status."""
    _upsert_policy(client, agent_id)
    mock_w3 = _make_mock_web3(call_side_effect=TimeoutError("RPC timed out"))
    app.dependency_overrides[get_simulator] = lambda: AnvilSimulator(
        rpc_url="http://localhost:8545",
        web3_client=mock_w3,
    )

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "from_address": AGENT_WALLET,
            "to": APPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Transfer when simulator RPC times out",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert body["reason"] == "SIMULATION_UNAVAILABLE"

    audit = _get_audit_log(body["audit_id"])
    assert audit.decision == "BLOCK"
    assert audit.simulation_status == "ERROR"
    assert audit.simulation_summary is not None
    assert "timed out" in audit.simulation_summary["error"]
    assert get_redis_client().zcard(spend_key(agent_id)) == 0


class _FailIfCalledSimulator(TransactionSimulator):
    def simulate(self, intent: EvaluateIntentRequest) -> SimulationResult:
        raise AssertionError("Simulator must be skipped when Phase 1 blocks")


def test_phase1_block_skips_simulation(client: TestClient, agent_id: str) -> None:
    """Phase 1 block short-circuits Phase 2 and persists simulation_status=SKIPPED."""
    _upsert_policy(client, agent_id)
    app.dependency_overrides[get_simulator] = lambda: _FailIfCalledSimulator()

    resp = client.post(
        "/v1/evaluate-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "from_address": AGENT_WALLET,
            "to": UNAPPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Unapproved contract must skip simulation",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"

    audit = _get_audit_log(body["audit_id"])
    assert audit.simulation_status == "SKIPPED"
    assert audit.simulation_summary is None


def test_tenderly_simulator_adapter_parses_and_handles_timeouts() -> None:
    """TenderlySimulator maps asset_changes/logs and fails closed on HTTP timeout."""
    intent = EvaluateIntentRequest(
        agent_id="tenderly-test",
        chain_id=1,
        from_address=AGENT_WALLET,
        to=APPROVED_CONTRACT,
        value_usd=Decimal("10.0"),
        data=SAFE_SWAP_CALLDATA,
        reasoning="Tenderly adapter test",
    )

    owner_topic = "0x" + AGENT_WALLET[2:].rjust(64, "0")
    spender_topic = "0x" + ATTACKER_SPENDER[2:].rjust(64, "0")
    mock_http = MagicMock()
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "transaction": {
            "status": True,
            "gas_used": 88_123,
            "transaction_info": {
                "asset_changes": [
                    {
                        "from": AGENT_WALLET,
                        "to": APPROVED_CONTRACT,
                        "raw_amount": "10000000",
                        "dollar_value": "10.00",
                        "token_info": {"contract_address": APPROVED_CONTRACT},
                    }
                ],
                "logs": [
                    {
                        "raw": {
                            "address": APPROVED_CONTRACT.lower(),
                            "topics": [APPROVAL_TOPIC, owner_topic, spender_topic],
                            "data": "0x" + "ff" * 32,
                        }
                    }
                ],
            },
        }
    }
    mock_http.post.return_value = mock_resp

    simulator = TenderlySimulator(
        access_key="dummy-placeholder",
        account="acct",
        project="proj",
        http_client=mock_http,
    )
    result = simulator.simulate(intent)
    assert result.success is True
    assert result.gas_used == 88_123
    assert len(result.balance_deltas) == 1
    assert result.balance_deltas[0].delta_usd == Decimal("-10.00")
    assert len(result.approvals) == 1
    assert result.approvals[0].amount == 2**256 - 1

    mock_http.post.side_effect = httpx.TimeoutException("Tenderly timed out")
    with pytest.raises(SimulationUnavailableError):
        simulator.simulate(intent)
