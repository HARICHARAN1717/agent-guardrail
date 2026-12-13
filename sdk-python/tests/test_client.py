"""Unit tests for the agent-guardrail Python SDK."""

import json
import httpx
import pytest

from agent_guardrail import (
    GuardrailBlockedError,
    GuardrailClient,
    GuardrailPendingApprovalError,
)

TARGET = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"


def test_evaluate_intent_allow_and_api_key_header() -> None:
    """ALLOW response returns IntentDecision and forwards optional X-API-Key."""
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        return httpx.Response(
            200,
            json={
                "decision": "ALLOW",
                "reason": "All policy and simulation checks passed",
                "audit_id": "audit-allow-1",
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = GuardrailClient(
        base_url="http://guardrail.local",
        agent_id="agent-1",
        api_key="test-key-placeholder",
        http_client=http_client,
    )
    res = client.evaluate_intent(
        chain_id=31337,
        to=TARGET,
        value_usd=50.0,
        data="0xa9059cbb",
        reasoning="Routine swap",
    )
    assert res.decision == "ALLOW"
    assert res.audit_id == "audit-allow-1"
    assert captured_headers.get("x-api-key") == "test-key-placeholder"


def test_evaluate_intent_block_raises_blocked_error() -> None:
    """BLOCK decision raises GuardrailBlockedError with audit_id and reason."""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "decision": "BLOCK",
                "reason": "Target contract not in allowed_contracts",
                "audit_id": "audit-block-1",
            },
        )

    client = GuardrailClient(
        base_url="http://guardrail.local",
        agent_id="agent-1",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(GuardrailBlockedError) as exc_info:
        client.evaluate_intent(chain_id=31337, to=TARGET, value_usd=50.0)
    assert exc_info.value.audit_id == "audit-block-1"
    assert "allowed_contracts" in exc_info.value.reason


def test_evaluate_intent_pending_raises_pending_error() -> None:
    """PENDING_APPROVAL raises GuardrailPendingApprovalError."""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "decision": "PENDING_APPROVAL",
                "reason": "Exceeds HITL threshold",
                "audit_id": "audit-hitl-1",
            },
        )

    client = GuardrailClient(
        base_url="http://guardrail.local",
        agent_id="agent-1",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(GuardrailPendingApprovalError) as exc_info:
        client.evaluate_intent(chain_id=31337, to=TARGET, value_usd=400.0)
    assert exc_info.value.audit_id == "audit-hitl-1"


def test_execute_intent_allow_returns_signed_tx() -> None:
    """execute_intent returns ExecuteResult with signed_tx on ALLOW."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode())
        assert body["agent_id"] == "agent-1"
        return httpx.Response(
            200,
            json={
                "decision": "ALLOW",
                "reason": "All policy and simulation checks passed",
                "audit_id": "audit-exec-1",
                "signed_tx": {
                    "raw_transaction": "0x02f8...",
                    "tx_hash": "0xabc...",
                    "signer_address": "0x3333333333333333333333333333333333333333",
                    "provider": "local_ephemeral",
                },
            },
        )

    client = GuardrailClient(
        base_url="http://guardrail.local",
        agent_id="agent-1",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    res = client.execute_intent(chain_id=31337, to=TARGET, value_usd=25.0)
    assert res.decision == "ALLOW"
    assert res.signed_tx is not None
    assert res.signed_tx["provider"] == "local_ephemeral"


def test_unreachable_proxy_or_timeout_fails_closed() -> None:
    """Timeouts and HTTP 500 errors fail closed with GuardrailBlockedError."""

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out", request=request)

    timeout_client = GuardrailClient(
        base_url="http://guardrail.local",
        agent_id="agent-1",
        http_client=httpx.Client(transport=httpx.MockTransport(timeout_handler)),
    )
    with pytest.raises(GuardrailBlockedError):
        timeout_client.evaluate_intent(chain_id=31337, to=TARGET, value_usd=10.0)

    def error_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "Service unavailable"})

    error_client = GuardrailClient(
        base_url="http://guardrail.local",
        agent_id="agent-1",
        http_client=httpx.Client(transport=httpx.MockTransport(error_handler)),
    )
    with pytest.raises(GuardrailBlockedError):
        error_client.execute_intent(chain_id=31337, to=TARGET, value_usd=10.0)
