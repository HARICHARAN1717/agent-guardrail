"""Base interfaces and error types for key-isolated transaction signing."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


class MainnetSigningBlockedError(Exception):
    """Raised when an ephemeral local signer is invoked for a mainnet chain ID."""


class SignerUnavailableError(Exception):
    """Raised when the configured remote/local signer cannot sign safely."""


@dataclass(frozen=True)
class SignedTx:
    """Normalized signed transaction output returned by a TransactionSigner."""

    raw_transaction: str
    tx_hash: str
    signer_address: str
    provider: str


class TransactionSigner(ABC):
    """Abstract key-isolated transaction signer interface."""

    @abstractmethod
    def sign_transaction(self, tx_dict: dict[str, Any]) -> SignedTx:
        """Sign an unsigned EVM transaction dict without exposing raw keys."""
