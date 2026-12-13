"""Base interfaces, typed results, and shared log parsers for transaction simulation."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from app.schemas import EvaluateIntentRequest

APPROVAL_TOPIC = (
    "0x8c5be1e5ebec7d5bd14f71427d1e84f3dd0314c0f7b2291e5b200ac8c7c3b925"
)
TRANSFER_TOPIC = (
    "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
)


class SimulationUnavailableError(Exception):
    """Raised when the configured simulator RPC/API cannot complete a simulation."""


@dataclass(frozen=True)
class BalanceDelta:
    """Simulated asset balance change for an address."""

    address: str
    asset: str
    delta_raw: int
    delta_usd: Decimal | None = None
    recipient: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "asset": self.asset,
            "delta_raw": str(self.delta_raw),
            "delta_usd": str(self.delta_usd) if self.delta_usd is not None else None,
            "recipient": self.recipient,
        }


@dataclass(frozen=True)
class TokenApproval:
    """Simulated or calldata-decoded ERC-20 token approval."""

    token: str
    owner: str
    spender: str
    amount: int
    source: Literal["calldata", "event"] = "event"

    def to_dict(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "owner": self.owner,
            "spender": self.spender,
            "amount": str(self.amount),
            "source": self.source,
        }


@dataclass
class SimulationResult:
    """Normalized pre-execution simulation output across simulator providers."""

    success: bool
    revert_reason: str | None = None
    gas_used: int = 0
    balance_deltas: list[BalanceDelta] = field(default_factory=list)
    approvals: list[TokenApproval] = field(default_factory=list)
    raw_trace: dict[str, Any] = field(default_factory=dict)

    def to_summary(self) -> dict[str, Any]:
        """Return a JSON-serializable summary suitable for audit_logs."""
        return {
            "success": self.success,
            "revert_reason": self.revert_reason,
            "gas_used": self.gas_used,
            "balance_deltas": [d.to_dict() for d in self.balance_deltas],
            "approvals": [a.to_dict() for a in self.approvals],
        }


def _topic_to_address(topic: str) -> str:
    """Extract a 20-byte lowercase EVM address from a 32-byte hex topic."""
    cleaned = topic.lower().removeprefix("0x")
    return "0x" + cleaned[-40:].zfill(40)


def _hex_to_int(value: str | None) -> int:
    if not value or value == "0x":
        return 0
    return int(value, 16)


def parse_erc20_logs(
    logs: list[dict[str, Any]],
) -> tuple[list[TokenApproval], list[BalanceDelta]]:
    """Parse ERC-20 Approval and Transfer events from raw EVM event logs."""
    approvals: list[TokenApproval] = []
    deltas: list[BalanceDelta] = []

    for log in logs:
        topics = [str(t).lower() for t in (log.get("topics") or [])]
        if not topics:
            continue
        address = str(log.get("address") or "").lower()
        data_hex = str(log.get("data") or "0x")
        topic0 = topics[0]

        if topic0 == APPROVAL_TOPIC and len(topics) >= 3:
            approvals.append(
                TokenApproval(
                    token=address,
                    owner=_topic_to_address(topics[1]),
                    spender=_topic_to_address(topics[2]),
                    amount=_hex_to_int(data_hex),
                    source="event",
                )
            )
        elif topic0 == TRANSFER_TOPIC and len(topics) >= 3:
            sender = _topic_to_address(topics[1])
            recipient = _topic_to_address(topics[2])
            amount = _hex_to_int(data_hex)
            deltas.append(
                BalanceDelta(
                    address=sender,
                    asset=address,
                    delta_raw=-amount,
                    delta_usd=None,
                    recipient=recipient,
                )
            )

    return approvals, deltas


class TransactionSimulator(ABC):
    """Abstract interface for pre-execution blockchain transaction simulators."""

    @abstractmethod
    def simulate(self, intent: "EvaluateIntentRequest") -> SimulationResult:
        """Dry-run the intent transaction and return normalized simulation data."""
