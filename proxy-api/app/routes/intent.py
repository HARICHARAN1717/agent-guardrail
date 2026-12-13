"""Transaction intent evaluation and gated signing endpoints."""

from typing import Any

import redis
from eth_abi import encode as abi_encode
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from web3 import Web3

from app.db.session import get_db, get_redis
from app.engine.policy_engine import PolicyEngine
from app.notifications.webhook import WebhookNotifier, get_notifier
from app.schemas import (
    EvaluateIntentRequest,
    EvaluateIntentResponse,
    ExecuteIntentRequest,
    ExecuteIntentResponse,
    SignedTxSchema,
)
from app.signer import get_signer
from app.signer.base import (
    MainnetSigningBlockedError,
    SignerUnavailableError,
    TransactionSigner,
)
from app.simulator import get_simulator
from app.simulator.base import TransactionSimulator

router = APIRouter(prefix="/v1", tags=["intent"])
_policy_engine = PolicyEngine()
_EXECUTE_AS_AGENT_SELECTOR = Web3.keccak(
    text="executeAsAgent(address,uint256,bytes)"
)[:4]


def _build_unsigned_tx(payload: ExecuteIntentRequest) -> dict[str, Any]:
    """Construct an unsigned EIP-1559 transaction dict for the approved intent."""
    if payload.vault_address is not None:
        encoded_args = abi_encode(
            ["address", "uint256", "bytes"],
            [
                Web3.to_checksum_address(payload.to),
                payload.value_wei,
                bytes.fromhex(payload.data[2:]),
            ],
        )
        tx_to = payload.vault_address
        tx_value = 0
        tx_data = "0x" + (_EXECUTE_AS_AGENT_SELECTOR + encoded_args).hex()
    else:
        tx_to = payload.to
        tx_value = payload.value_wei
        tx_data = payload.data

    return {
        "type": 2,
        "chainId": payload.chain_id,
        "nonce": payload.nonce,
        "to": tx_to,
        "value": tx_value,
        "data": tx_data,
        "gas": payload.gas_limit,
        "maxFeePerGas": payload.max_fee_per_gas_wei,
        "maxPriorityFeePerGas": payload.max_priority_fee_per_gas_wei,
    }


@router.post("/evaluate-intent", response_model=EvaluateIntentResponse)
def evaluate_intent(
    payload: EvaluateIntentRequest,
    db: Session = Depends(get_db),
    redis_client: redis.Redis = Depends(get_redis),
    simulator: TransactionSimulator = Depends(get_simulator),
    notifier: WebhookNotifier = Depends(get_notifier),
) -> EvaluateIntentResponse:
    """Evaluate a proposed transaction intent through policy rules and simulation."""
    return _policy_engine.evaluate_intent(
        payload, db, redis_client, simulator=simulator, notifier=notifier
    )


@router.post("/execute-intent", response_model=ExecuteIntentResponse)
def execute_intent(
    payload: ExecuteIntentRequest,
    db: Session = Depends(get_db),
    redis_client: redis.Redis = Depends(get_redis),
    simulator: TransactionSimulator = Depends(get_simulator),
    signer: TransactionSigner = Depends(get_signer),
    notifier: WebhookNotifier = Depends(get_notifier),
) -> ExecuteIntentResponse:
    """Evaluate an intent through Phase 1 + Phase 2 and sign only if ALLOWed."""
    eval_result = _policy_engine.evaluate_intent(
        payload, db, redis_client, simulator=simulator, notifier=notifier
    )
    if eval_result.decision != "ALLOW":
        return ExecuteIntentResponse(
            decision=eval_result.decision,
            reason=eval_result.reason,
            audit_id=eval_result.audit_id,
            signed_tx=None,
        )

    unsigned_tx = _build_unsigned_tx(payload)
    try:
        signed = signer.sign_transaction(unsigned_tx)
    except MainnetSigningBlockedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc
    except SignerUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc

    return ExecuteIntentResponse(
        decision="ALLOW",
        reason=eval_result.reason,
        audit_id=eval_result.audit_id,
        signed_tx=SignedTxSchema(
            raw_transaction=signed.raw_transaction,
            tx_hash=signed.tx_hash,
            signer_address=signed.signer_address,
            provider=signed.provider,
        ),
    )
