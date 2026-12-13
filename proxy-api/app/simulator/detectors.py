"""Deterministic fail-closed exploit detectors for simulated transactions."""

from decimal import Decimal

from eth_abi import decode as abi_decode

from app.db.models import AgentPolicy
from app.schemas import EvaluateIntentRequest
from app.simulator.base import SimulationResult

UNLIMITED_APPROVAL_THRESHOLD = 2**255
_APPROVAL_SELECTORS = {"0x095ea7b3", "0x39509351"}  # approve, increaseAllowance


def evaluate_simulation(
    intent: EvaluateIntentRequest,
    policy: AgentPolicy,
    result: SimulationResult,
) -> tuple[bool, str]:
    """Run fail-closed exploit detectors over simulation output.

    Returns (True, reason) if safe, or (False, block_reason) on the first violation.
    """
    # 1. Revert Check
    if not result.success:
        reason = result.revert_reason or "execution reverted"
        return False, f"Simulated transaction reverted: {reason}"

    # 2. Unlimited ERC-20 Approval Check (calldata + simulated Approval logs)
    calldata = intent.data.lower()
    if len(calldata) >= 10 and calldata[:10] in _APPROVAL_SELECTORS:
        raw_args = calldata[10:]
        try:
            spender, amount = abi_decode(
                ["address", "uint256"],
                bytes.fromhex(raw_args),
            )
        except Exception:
            return False, "Malformed ERC-20 approval calldata"
        if int(amount) >= UNLIMITED_APPROVAL_THRESHOLD:
            return (
                False,
                f"Unlimited ERC-20 approval detected in calldata for spender {str(spender).lower()}",
            )

    for approval in result.approvals:
        if approval.amount >= UNLIMITED_APPROVAL_THRESHOLD:
            return (
                False,
                f"Unlimited ERC-20 approval detected in simulation for spender {approval.spender.lower()}",
            )

    # 3. Hidden Drain / Value Mismatch Check
    allowed_contracts = {addr.lower() for addr in (policy.allowed_contracts or [])}
    approved_targets = allowed_contracts | {intent.to.lower()}
    sender = intent.from_address.lower() if intent.from_address else None
    total_outflow_usd = Decimal("0")

    for delta in result.balance_deltas:
        is_outflow = delta.delta_raw < 0 or (
            delta.delta_usd is not None and delta.delta_usd < Decimal("0")
        )
        if not is_outflow:
            continue

        if sender is not None and delta.address.lower() != sender:
            continue

        if delta.recipient and delta.recipient.lower() not in approved_targets:
            return (
                False,
                f"Hidden drain detected: outflow to unapproved recipient {delta.recipient.lower()}",
            )

        if delta.delta_usd is not None and delta.delta_usd < Decimal("0"):
            total_outflow_usd += -delta.delta_usd

    if total_outflow_usd > intent.value_usd:
        return (
            False,
            (
                f"Hidden drain detected: simulated outflow ${total_outflow_usd} "
                f"exceeds declared intent value ${intent.value_usd}"
            ),
        )

    max_tx_usd = Decimal(policy.max_tx_usd)
    if total_outflow_usd > max_tx_usd:
        return (
            False,
            (
                f"Simulated outflow ${total_outflow_usd} "
                f"exceeds per-transaction cap of ${max_tx_usd}"
            ),
        )

    return True, "All policy and simulation checks passed"
