"""Key-isolated transaction signer factory."""

from app.core.config import get_settings
from app.signer.base import SignerUnavailableError, TransactionSigner
from app.signer.kms_signer import KMSSigner
from app.signer.local_anvil_signer import LocalAnvilSigner


def get_signer() -> TransactionSigner:
    """Return the configured TransactionSigner instance."""
    settings = get_settings()
    if settings.signer_provider == "local_ephemeral":
        return LocalAnvilSigner()
    if settings.signer_provider in ("aws_kms", "turnkey"):
        return KMSSigner(
            provider=settings.signer_provider,
            aws_kms_key_id=settings.aws_kms_key_id,
            aws_region=settings.aws_region,
            turnkey_organization_id=settings.turnkey_organization_id,
            turnkey_api_public_key=settings.turnkey_api_public_key,
            turnkey_sign_with=settings.turnkey_sign_with,
        )
    raise SignerUnavailableError(
        f"Unsupported SIGNER_PROVIDER: {settings.signer_provider!r}"
    )
