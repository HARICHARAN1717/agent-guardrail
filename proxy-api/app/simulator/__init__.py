"""Pluggable pre-execution transaction simulator factory."""

from app.core.config import get_settings
from app.simulator.anvil_simulator import AnvilSimulator
from app.simulator.base import SimulationUnavailableError, TransactionSimulator
from app.simulator.tenderly_simulator import TenderlySimulator


def get_simulator() -> TransactionSimulator:
    """Return the configured TransactionSimulator instance."""
    settings = get_settings()
    if settings.simulator_provider == "anvil":
        return AnvilSimulator(
            rpc_url=settings.anvil_rpc_url,
            timeout_seconds=settings.simulator_timeout_seconds,
        )
    if settings.simulator_provider == "tenderly":
        return TenderlySimulator(
            access_key=settings.tenderly_access_key,
            account=settings.tenderly_account,
            project=settings.tenderly_project,
            timeout_seconds=settings.simulator_timeout_seconds,
        )
    raise SimulationUnavailableError(
        f"Unsupported SIMULATOR_PROVIDER: {settings.simulator_provider!r}"
    )
