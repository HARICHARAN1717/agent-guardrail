"""Fail-closed exceptions raised by the Agent Guardrail Python SDK."""

from __future__ import annotations


class GuardrailError(Exception):
    """Base exception for guardrail policy, simulation, and transport errors."""

    def __init__(
        self,
        message: str,
        *,
        reason: str | None = None,
        audit_id: str | None = None,
        decision: str | None = None,
    ) -> None:
        super().__init__(message)
        self.reason = reason or message
        self.audit_id = audit_id
        self.decision = decision


class GuardrailBlockedError(GuardrailError):
    """Raised when the guardrail blocks a transaction or the proxy is unreachable."""


class GuardrailPendingApprovalError(GuardrailError):
    """Raised when a transaction requires human-in-the-loop (HITL) approval."""
