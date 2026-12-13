"""Unit and integration tests for key-isolated signers and /v1/execute-intent."""

import uuid
from collections.abc import Generator
from typing import Any

import pytest
from eth_account import Account
from fastapi.testclient import TestClient

from app.db.models import AgentPolicy, AuditLog
from app.db.session import get_redis_client, get_session_factory, init_db
from app.engine.policy_engine import freeze_key, spend_key, velocity_key
from app.main import app
from app.routes.intent import _EXECUTE_AS_AGENT_SELECTOR
from app.schemas import EvaluateIntentRequest
from app.signer import get_signer
from app.signer.base import (
    MainnetSigningBlockedError,
    SignedTx,
    SignerUnavailableError,
    TransactionSigner,
)
from app.signer.kms_signer import KMSSigner
from app.signer.local_anvil_signer import LocalAnvilSigner
from app.simulator import get_simulator
from app.simulator.base import SimulationResult, TransactionSimulator

APPROVED_CONTRACT = "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48"
UNAPPROVED_CONTRACT = "0x1111111111111111111111111111111111111111"
VAULT_ADDRESS = "0x4444444444444444444444444444444444444444"
APPROVED_SELECTOR = "0xa9059cbb"
TRANSFER_CALLDATA = (
    "0xa9059cbb"
    "0000000000000000000000002222222222222222222222222222222222222222"
    "00000000000000000000000000000000000000000000000000000000000f4240"
)


@pytest.fixture(scope="module")
def client() -> Generator[TestClient, None, None]:
    """Ensure DB tables exist and yield a FastAPI TestClient."""
    init_db()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def agent_id() -> Generator[str, None, None]:
    """Provide an isolated agent_id and clean up DB, Redis, and overrides."""
    uid = f"signer-agent-{uuid.uuid4()}"
    yield uid

    app.dependency_overrides.pop(get_simulator, None)
    app.dependency_overrides.pop(get_signer, None)
    redis_client = get_redis_client()
    redis_client.delete(freeze_key(uid), spend_key(uid), velocity_key(uid))

    db = get_session_factory()()
    try:
        db.query(AuditLog).filter(AuditLog.agent_id == uid).delete()
        db.query(AgentPolicy).filter(AgentPolicy.agent_id == uid).delete()
        db.commit()
    finally:
        db.close()


def _upsert_policy(client: TestClient, agent_id: str) -> None:
    resp = client.post(
        "/v1/policies",
        json={
            "agent_id": agent_id,
            "max_tx_usd": "100.00",
            "max_daily_usd": "500.00",
            "allowed_contracts": [APPROVED_CONTRACT],
            "allowed_selectors": [APPROVED_SELECTOR],
            "max_tx_per_minute": 10,
            "is_frozen": False,
        },
    )
    assert resp.status_code == 200, resp.text


class _PassingSimulator(TransactionSimulator):
    def simulate(self, intent: EvaluateIntentRequest) -> SimulationResult:
        return SimulationResult(success=True, gas_used=45_000)


class _RevertingSimulator(TransactionSimulator):
    def simulate(self, intent: EvaluateIntentRequest) -> SimulationResult:
        return SimulationResult(
            success=False, revert_reason="execution reverted: simulated failure"
        )


class _FailIfSignedSigner(TransactionSigner):
    def sign_transaction(self, tx_dict: dict[str, Any]) -> SignedTx:
        raise AssertionError("Signer must never be invoked when evaluation blocks")


def test_local_anvil_signer_signs_non_mainnet_transaction() -> None:
    """LocalAnvilSigner generates an ephemeral key and signs local testnet txs."""
    signer = LocalAnvilSigner()
    tx = {
        "type": 2,
        "chainId": 31337,
        "nonce": 0,
        "to": APPROVED_CONTRACT,
        "value": 0,
        "data": TRANSFER_CALLDATA,
        "gas": 100_000,
        "maxFeePerGas": 1_000_000_000,
        "maxPriorityFeePerGas": 100_000_000,
    }
    signed = signer.sign_transaction(tx)
    assert signed.provider == "local_ephemeral"
    assert signed.raw_transaction.startswith("0x")
    assert signed.tx_hash.startswith("0x")
    recovered = Account.recover_transaction(signed.raw_transaction).lower()
    assert recovered == signer.address == signed.signer_address


@pytest.mark.parametrize("chain_id", [1, 10, 56, 137, 8453, 42161, 43114])
def test_local_anvil_signer_blocks_mainnet_chains(chain_id: int) -> None:
    """LocalAnvilSigner refuses to sign transactions targeting mainnet chain IDs."""
    signer = LocalAnvilSigner()
    with pytest.raises(MainnetSigningBlockedError):
        signer.sign_transaction(
            {
                "type": 2,
                "chainId": chain_id,
                "nonce": 0,
                "to": APPROVED_CONTRACT,
                "value": 0,
                "data": "0x",
                "gas": 21_000,
                "maxFeePerGas": 1_000_000_000,
                "maxPriorityFeePerGas": 100_000_000,
            }
        )


def test_kms_signer_fails_closed_and_delegates_to_enclave() -> None:
    """KMSSigner rejects missing config/transport and delegates when configured."""
    unconfigured = KMSSigner(provider="aws_kms")
    with pytest.raises(SignerUnavailableError):
        unconfigured.sign_transaction({"chainId": 1})

    turnkey_unconfigured = KMSSigner(provider="turnkey", turnkey_organization_id="org")
    with pytest.raises(SignerUnavailableError):
        turnkey_unconfigured.sign_transaction({"chainId": 1})

    no_transport = KMSSigner(
        provider="aws_kms",
        aws_kms_key_id="arn:aws:kms:us-east-1:000000000000:key/test",
        aws_region="us-east-1",
    )
    with pytest.raises(SignerUnavailableError):
        no_transport.sign_transaction({"chainId": 1})

    class _MockEnclaveClient:
        def sign_transaction(self, tx_dict: dict[str, Any]) -> SignedTx:
            return SignedTx(
                raw_transaction="0xdeadbeef",
                tx_hash="0x1234",
                signer_address="0x5555555555555555555555555555555555555555",
                provider="aws_kms",
            )

    configured = KMSSigner(
        provider="aws_kms",
        aws_kms_key_id="arn:aws:kms:us-east-1:000000000000:key/test",
        aws_region="us-east-1",
        enclave_client=_MockEnclaveClient(),
    )
    result = configured.sign_transaction({"chainId": 1, "to": APPROVED_CONTRACT})
    assert result.provider == "aws_kms"
    assert result.raw_transaction == "0xdeadbeef"


def test_execute_intent_signs_only_when_allowed(
    client: TestClient, agent_id: str
) -> None:
    """POST /v1/execute-intent signs via vault_address when Phase 1 + 2 ALLOW."""
    _upsert_policy(client, agent_id)
    signer = LocalAnvilSigner()
    app.dependency_overrides[get_simulator] = lambda: _PassingSimulator()
    app.dependency_overrides[get_signer] = lambda: signer

    resp = client.post(
        "/v1/execute-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 31337,
            "vault_address": VAULT_ADDRESS,
            "to": APPROVED_CONTRACT,
            "value_usd": 20.0,
            "value_wei": 1000,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Approved vault-routed transfer",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["decision"] == "ALLOW"
    assert body["signed_tx"] is not None
    assert body["signed_tx"]["provider"] == "local_ephemeral"
    assert body["signed_tx"]["signer_address"] == signer.address
    recovered = Account.recover_transaction(
        body["signed_tx"]["raw_transaction"]
    ).lower()
    assert recovered == signer.address
    assert _EXECUTE_AS_AGENT_SELECTOR.hex() in body["signed_tx"]["raw_transaction"]


def test_execute_intent_never_signs_when_phase1_blocks(
    client: TestClient, agent_id: str
) -> None:
    """Signer is never invoked when Phase 1 policy engine blocks."""
    _upsert_policy(client, agent_id)
    app.dependency_overrides[get_simulator] = lambda: _PassingSimulator()
    app.dependency_overrides[get_signer] = lambda: _FailIfSignedSigner()

    resp = client.post(
        "/v1/execute-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 31337,
            "to": UNAPPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Unapproved target must not reach signer",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert body["signed_tx"] is None


def test_execute_intent_never_signs_when_phase2_blocks(
    client: TestClient, agent_id: str
) -> None:
    """Signer is never invoked when Phase 2 simulation blocks."""
    _upsert_policy(client, agent_id)
    app.dependency_overrides[get_simulator] = lambda: _RevertingSimulator()
    app.dependency_overrides[get_signer] = lambda: _FailIfSignedSigner()

    resp = client.post(
        "/v1/execute-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 31337,
            "to": APPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Reverting tx must not reach signer",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "BLOCK"
    assert body["signed_tx"] is None


def test_execute_intent_blocks_mainnet_for_local_ephemeral_signer(
    client: TestClient, agent_id: str
) -> None:
    """LocalAnvilSigner blocks mainnet chain_id=1 with HTTP 403 even after ALLOW."""
    _upsert_policy(client, agent_id)
    app.dependency_overrides[get_simulator] = lambda: _PassingSimulator()
    app.dependency_overrides[get_signer] = lambda: LocalAnvilSigner()

    resp = client.post(
        "/v1/execute-intent",
        json={
            "agent_id": agent_id,
            "chain_id": 1,
            "to": APPROVED_CONTRACT,
            "value_usd": 10.0,
            "data": TRANSFER_CALLDATA,
            "reasoning": "Mainnet attempt with ephemeral local signer",
        },
    )
    assert resp.status_code == 403
    assert "mainnet chain_id=1" in resp.json()["detail"]
