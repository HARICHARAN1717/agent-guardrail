"""5-line example showing how to wrap an AI agent / LangChain blockchain tool."""

import os

from agent_guardrail import (
    GuardrailBlockedError,
    GuardrailClient,
    GuardrailPendingApprovalError,
)

guardrail = GuardrailClient(
    base_url=os.getenv("GUARDRAIL_PROXY_URL", "http://localhost:8000"),
    agent_id="langchain-treasury-agent",
)


def safe_send_transaction(to: str, value_usd: float, data: str, reasoning: str) -> str:
    """Wrap any LangChain/agent blockchain tool with 5 lines of guardrail protection."""
    try:
        decision = guardrail.evaluate_intent(
            chain_id=31337, to=to, value_usd=value_usd, data=data, reasoning=reasoning
        )
        return f"Approved ({decision.audit_id}) — ready to broadcast."
    except GuardrailPendingApprovalError as exc:
        return f"Paused for human approval ({exc.audit_id}): {exc.reason}"
    except GuardrailBlockedError as exc:
        return f"Blocked by guardrail ({exc.audit_id}): {exc.reason}"
