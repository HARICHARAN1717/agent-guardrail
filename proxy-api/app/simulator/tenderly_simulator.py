"""Tenderly Simulation API adapter."""

from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

import httpx

from app.simulator.base import (
    BalanceDelta,
    SimulationResult,
    SimulationUnavailableError,
    TransactionSimulator,
    parse_erc20_logs,
)

if TYPE_CHECKING:
    from app.schemas import EvaluateIntentRequest

_ZERO_ADDRESS = "0x0000000000000000000000000000000000000000"


def _parse_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


class TenderlySimulator(TransactionSimulator):
    """Transaction simulator backed by the Tenderly REST Simulation API."""

    def __init__(
        self,
        access_key: str,
        account: str,
        project: str,
        timeout_seconds: float = 5.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.access_key = access_key
        self.account = account
        self.project = project
        self.timeout_seconds = timeout_seconds
        self._http_client = http_client

    def simulate(self, intent: "EvaluateIntentRequest") -> SimulationResult:
        """Simulate the transaction via Tenderly's simulate endpoint."""
        if not self.access_key or not self.account or not self.project:
            raise SimulationUnavailableError(
                "Tenderly simulator selected but credentials are not configured"
            )

        url = (
            f"https://api.tenderly.co/api/v1/account/{self.account}"
            f"/project/{self.project}/simulate"
        )
        payload = {
            "network_id": str(intent.chain_id),
            "from": intent.from_address or _ZERO_ADDRESS,
            "to": intent.to,
            "input": intent.data,
            "value": 0,
            "save": False,
            "save_if_fails": False,
        }
        headers = {"X-Access-Key": self.access_key}

        try:
            if self._http_client is not None:
                response = self._http_client.post(url, json=payload, headers=headers)
            else:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SimulationUnavailableError(
                f"Tenderly simulation request failed: {exc}"
            ) from exc

        tx = body.get("transaction") or {}
        tx_info = tx.get("transaction_info") or {}
        success = bool(tx.get("status", False))
        revert_reason = tx.get("error_message") or None
        gas_used = int(tx.get("gas_used") or 0)

        balance_deltas: list[BalanceDelta] = []
        for change in tx_info.get("asset_changes") or []:
            sender = str(change.get("from") or "").lower()
            recipient = str(change.get("to") or "").lower() or None
            token_info = change.get("token_info") or {}
            asset = str(token_info.get("contract_address") or "NATIVE").lower()
            raw_amount = int(change.get("raw_amount") or 0)
            usd_val = _parse_decimal(change.get("dollar_value"))
            if sender:
                balance_deltas.append(
                    BalanceDelta(
                        address=sender,
                        asset=asset,
                        delta_raw=-abs(raw_amount),
                        delta_usd=-abs(usd_val) if usd_val is not None else None,
                        recipient=recipient,
                    )
                )

        raw_logs = [
            log.get("raw") if isinstance(log, dict) and "raw" in log else log
            for log in (tx_info.get("logs") or [])
            if isinstance(log, dict)
        ]
        approvals, log_deltas = parse_erc20_logs(raw_logs)
        if not balance_deltas:
            balance_deltas = log_deltas

        return SimulationResult(
            success=success,
            revert_reason=revert_reason if not success else None,
            gas_used=gas_used,
            balance_deltas=balance_deltas,
            approvals=approvals,
            raw_trace=body,
        )
