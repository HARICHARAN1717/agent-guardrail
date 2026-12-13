"""Remote enclave signer adapter for AWS KMS and Turnkey."""

from typing import Any, Protocol

from app.signer.base import SignedTx, SignerUnavailableError, TransactionSigner


class RemoteEnclaveClient(Protocol):
    """Protocol for an injected AWS KMS or Turnkey signing transport."""

    def sign_transaction(self, tx_dict: dict[str, Any]) -> SignedTx:
        """Sign a transaction remotely inside an HSM or enclave."""


class KMSSigner(TransactionSigner):
    """Key-isolated signer delegating to AWS KMS or Turnkey enclaves."""

    def __init__(
        self,
        *,
        provider: str,
        aws_kms_key_id: str = "",
        aws_region: str = "",
        turnkey_organization_id: str = "",
        turnkey_api_public_key: str = "",
        turnkey_sign_with: str = "",
        enclave_client: RemoteEnclaveClient | None = None,
    ) -> None:
        self.provider = provider
        self.aws_kms_key_id = aws_kms_key_id
        self.aws_region = aws_region
        self.turnkey_organization_id = turnkey_organization_id
        self.turnkey_api_public_key = turnkey_api_public_key
        self.turnkey_sign_with = turnkey_sign_with
        self._enclave_client = enclave_client

    def _validate_configuration(self) -> None:
        if self.provider == "aws_kms":
            if not self.aws_kms_key_id or not self.aws_region:
                raise SignerUnavailableError(
                    "AWS KMS signer requires AWS_KMS_KEY_ID and AWS_REGION"
                )
            return
        if self.provider == "turnkey":
            if (
                not self.turnkey_organization_id
                or not self.turnkey_api_public_key
                or not self.turnkey_sign_with
            ):
                raise SignerUnavailableError(
                    "Turnkey signer requires TURNKEY_ORGANIZATION_ID, "
                    "TURNKEY_API_PUBLIC_KEY, and TURNKEY_SIGN_WITH"
                )
            return
        raise SignerUnavailableError(f"Unsupported KMS provider: {self.provider!r}")

    def sign_transaction(self, tx_dict: dict[str, Any]) -> SignedTx:
        """Delegate transaction signing to the configured remote enclave."""
        self._validate_configuration()
        if self._enclave_client is None:
            raise SignerUnavailableError(
                f"Remote enclave transport not connected for provider={self.provider}"
            )
        try:
            return self._enclave_client.sign_transaction(tx_dict)
        except SignerUnavailableError:
            raise
        except Exception as exc:
            raise SignerUnavailableError(
                f"Remote enclave signing failed ({self.provider}): {exc}"
            ) from exc
