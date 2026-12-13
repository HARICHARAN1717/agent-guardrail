"""Local ephemeral signer restricted strictly to non-mainnet chains."""

import os
from typing import Any

from eth_account import Account
from web3 import Web3

from app.signer.base import (
    MainnetSigningBlockedError,
    SignedTx,
    SignerUnavailableError,
    TransactionSigner,
)

# Production mainnet chain IDs strictly disallowed for local ephemeral signing.
BLOCKED_MAINNET_CHAIN_IDS = frozenset({1, 10, 56, 137, 8453, 42161, 43114})


class LocalAnvilSigner(TransactionSigner):
    """Ephemeral in-memory signer for local Anvil and non-mainnet test environments."""

    def __init__(self, private_key_env_var: str = "LOCAL_EPHEMERAL_PRIVATE_KEY") -> None:
        # Never hardcode private keys: read optional runtime env var or generate ephemeral key.
        runtime_key = os.getenv(private_key_env_var, "").strip()
        if runtime_key:
            self._account = Account.from_key(runtime_key)
        else:
            self._account = Account.create()

    @property
    def address(self) -> str:
        """Return the lowercase EVM address for this ephemeral signer."""
        return str(self._account.address).lower()

    def sign_transaction(self, tx_dict: dict[str, Any]) -> SignedTx:
        """Sign a transaction strictly for non-mainnet chains."""
        chain_id = tx_dict.get("chainId")
        if not isinstance(chain_id, int) or chain_id <= 0:
            raise SignerUnavailableError("Transaction must include a positive integer chainId")
        if chain_id in BLOCKED_MAINNET_CHAIN_IDS:
            raise MainnetSigningBlockedError(
                f"LocalAnvilSigner refuses to sign on mainnet chain_id={chain_id}"
            )

        normalized_tx = dict(tx_dict)
        if "to" in normalized_tx and isinstance(normalized_tx["to"], str):
            normalized_tx["to"] = Web3.to_checksum_address(normalized_tx["to"])

        signed = Account.sign_transaction(normalized_tx, self._account.key)
        raw_hex = "0x" + signed.raw_transaction.hex()
        tx_hash_hex = "0x" + signed.hash.hex()
        return SignedTx(
            raw_transaction=raw_hex,
            tx_hash=tx_hash_hex,
            signer_address=self.address,
            provider="local_ephemeral",
        )
