"""5-line fail-closed Python client for the AI Agent Blockchain Guardrail Proxy."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from agent_guardrail.exceptions import (
    GuardrailBlockedError,
    GuardrailPendingApprovalError,
)


@dataclass(frozen=True)
class IntentDecision:
    """Result returned when a transaction intent is ALLOWed."""

    decision: str
    reason: str
    audit_id: str


@dataclass(frozen=True)
class ExecuteResult:
    """Result returned when /v1/execute-intent ALLOWs and signs a transaction."""

    decision: str
    reason: str
    audit_id: str
    signed_tx: dict[str, Any] | None = None


class GuardrailClient:
    """Fail-closed client for evaluating and gating AI agent blockchain intents."""

    def __init__(
        self,
        base_url: str,
        agent_id: str,
        api_key: str | None = None,
        *,
        timeout: float = 10.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.agent_id = agent_id
        self.api_key = api_key
        self.timeout = timeout
        self._http_client = http_client

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["X-API-Key"] = self.api_key
        return headers

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        try:
            if self._http_client is not None:
                response = self._http_client.post(
                    url, json=payload, headers=self._headers()
                )
            else:
                with httpx.Client(timeout=self.timeout) as client:
                    response = client.post(
                        url, json=payload, headers=self._headers()
                    )
            response.raise_for_status()
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise GuardrailBlockedError(
                f"Guardrail proxy unavailable or failed closed: {exc}",
                reason=f"PROXY_UNAVAILABLE: {exc}",
                decision="BLOCK",
            ) from exc

        if not isinstance(data, dict):
            raise GuardrailBlockedError(
                "Invalid response format from guardrail proxy",
                reason="INVALID_PROXY_RESPONSE",
                decision="BLOCK",
            )
        return data

    def _handle_decision(self, data: dict[str, Any]) -> None:
        decision = str(data.get("decision", "BLOCK"))
        reason = str(data.get("reason", "Blocked by guardrail"))
        audit_id = data.get("audit_id")

        if decision == "ALLOW":
            return
        if decision == "PENDING_APPROVAL":
            raise GuardrailPendingApprovalError(
                f"Guardrail HITL approval required: {reason}",
                reason=reason,
                audit_id=audit_id,
                decision=decision,
            )
        raise GuardrailBlockedError(
            f"Guardrail blocked transaction: {reason}",
            reason=reason,
            audit_id=audit_id,
            decision=decision,
        )

    def upsert_policy(
        self,
        *,
        max_tx_usd: str | float,
        max_daily_usd: str | float,
        allowed_contracts: list[str],
        allowed_selectors: list[str],
        max_tx_per_minute: int = 10,
        hitl_threshold_usd: str | float | None = None,
        is_frozen: bool = False,
    ) -> dict[str, Any]:
        """Create or update the policy for this client's agent_id."""
        payload = {
            "agent_id": self.agent_id,
            "max_tx_usd": str(max_tx_usd),
            "max_daily_usd": str(max_daily_usd),
            "hitl_threshold_usd": (
                str(hitl_threshold_usd) if hitl_threshold_usd is not None else None
            ),
            "allowed_contracts": allowed_contracts,
            "allowed_selectors": allowed_selectors,
            "max_tx_per_minute": max_tx_per_minute,
            "is_frozen": is_frozen,
        }
        return self._post("/v1/policies", payload)

    def evaluate_intent(
        self,
        *,
        chain_id: int,
        to: str,
        value_usd: float | str,
        data: str = "0x",
        reasoning: str = "",
        from_address: str | None = None,
    ) -> IntentDecision:
        """Evaluate an intent and raise fail-closed errors unless ALLOWed."""
        payload: dict[str, Any] = {
            "agent_id": self.agent_id,
            "chain_id": chain_id,
            "to": to,
            "value_usd": value_usd,
            "data": data,
            "reasoning": reasoning,
        }
        if from_address is not None:
            payload["from_address"] = from_address

        body = self._post("/v1/evaluate-intent", payload)
        self._handle_decision(body)
        return IntentDecision(
            decision=str(body["decision"]),
            reason=str(body["reason"]),
            audit_id=str(body["audit_id"]),
        )

    def execute_intent(
        self,
        *,
        chain_id: int,
        to: str,
        value_usd: float | str,
        data: str = "0x",
        reasoning: str = "",
        from_address: str | None = None,
        vault_address: str | None = None,
        value_wei: int = 0,
        nonce: int = 0,
        gas_limit: int = 210_000,
        max_fee_per_gas_wei: int = 1_000_000_000,
        max_priority_fee_per_gas_wei: int = 100_000_000,
    ) -> ExecuteResult:
        """Evaluate and sign a transaction via /v1/execute-intent if ALLOWed."""
        payload: dict[str, Any] = {
            "agent_id": self.agent_id,
            "chain_id": chain_id,
            "to": to,
            "value_usd": value_usd,
            "data": data,
            "reasoning": reasoning,
            "value_wei": value_wei,
            "nonce": nonce,
            "gas_limit": gas_limit,
            "max_fee_per_gas_wei": max_fee_per_gas_wei,
            "max_priority_fee_per_gas_wei": max_priority_fee_per_gas_wei,
        }
        if from_address is not None:
            payload["from_address"] = from_address
        if vault_address is not None:
            payload["vault_address"] = vault_address

        body = self._post("/v1/execute-intent", payload)
        self._handle_decision(body)
        return ExecuteResult(
            decision=str(body["decision"]),
            reason=str(body["reason"]),
            audit_id=str(body["audit_id"]),
            signed_tx=body.get("signed_tx"),
        )
