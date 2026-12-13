"""Local JSON-RPC / Anvil transaction simulator using web3.py."""

from typing import TYPE_CHECKING, Any

from web3 import Web3
from web3.exceptions import ContractLogicError, Web3Exception, Web3RPCError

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


def _extract_revert_reason(exc: Exception) -> str:
    """Extract a clean human-readable revert message from Web3 exceptions."""
    if hasattr(exc, "message") and getattr(exc, "message"):
        return str(getattr(exc, "message"))
    return str(exc) or "execution reverted"


def _collect_trace_logs_and_transfers(
    node: dict[str, Any],
    logs: list[dict[str, Any]],
    native_deltas: list[BalanceDelta],
) -> None:
    """Recursively gather event logs and native value transfers from a callTracer tree."""
    for log in node.get("logs") or []:
        logs.append(log)

    raw_value = node.get("value")
    if raw_value and raw_value != "0x0" and raw_value != "0x":
        amount = int(raw_value, 16) if isinstance(raw_value, str) else int(raw_value)
        if amount > 0:
            sender = str(node.get("from") or "").lower()
            recipient = str(node.get("to") or "").lower()
            native_deltas.append(
                BalanceDelta(
                    address=sender,
                    asset="NATIVE",
                    delta_raw=-amount,
                    delta_usd=None,
                    recipient=recipient or None,
                )
            )

    for child in node.get("calls") or []:
        if isinstance(child, dict):
            _collect_trace_logs_and_transfers(child, logs, native_deltas)


class AnvilSimulator(TransactionSimulator):
    """Transaction simulator backed by a local Anvil or EVM JSON-RPC node."""

    def __init__(
        self,
        rpc_url: str,
        timeout_seconds: float = 5.0,
        web3_client: Web3 | None = None,
    ) -> None:
        self.rpc_url = rpc_url
        self.timeout_seconds = timeout_seconds
        self._web3_client = web3_client

    def _get_web3(self) -> Web3:
        if self._web3_client is not None:
            return self._web3_client
        return Web3(
            Web3.HTTPProvider(
                self.rpc_url,
                request_kwargs={"timeout": self.timeout_seconds},
            )
        )

    def simulate(self, intent: "EvaluateIntentRequest") -> SimulationResult:
        """Simulate the transaction via eth_call, eth_estimateGas, and debug_traceCall."""
        w3 = self._get_web3()
        sender = intent.from_address or _ZERO_ADDRESS
        tx_params: dict[str, Any] = {
            "from": Web3.to_checksum_address(sender),
            "to": Web3.to_checksum_address(intent.to),
            "data": intent.data,
        }

        try:
            w3.eth.call(tx_params, "latest")
        except ContractLogicError as exc:
            return SimulationResult(
                success=False,
                revert_reason=_extract_revert_reason(exc),
                gas_used=0,
                raw_trace={"error": _extract_revert_reason(exc)},
            )
        except Web3RPCError as exc:
            msg = str(exc).lower()
            if "revert" in msg or "execution" in msg:
                return SimulationResult(
                    success=False,
                    revert_reason=_extract_revert_reason(exc),
                    gas_used=0,
                    raw_trace={"error": _extract_revert_reason(exc)},
                )
            raise SimulationUnavailableError(f"RPC error during eth_call: {exc}") from exc
        except (OSError, TimeoutError, Web3Exception) as exc:
            raise SimulationUnavailableError(f"Simulator RPC unavailable: {exc}") from exc

        try:
            gas_used = int(w3.eth.estimate_gas(tx_params))
        except ContractLogicError as exc:
            return SimulationResult(
                success=False,
                revert_reason=_extract_revert_reason(exc),
                gas_used=0,
                raw_trace={"error": _extract_revert_reason(exc)},
            )
        except (OSError, TimeoutError, Web3Exception) as exc:
            raise SimulationUnavailableError(
                f"Simulator RPC unavailable during gas estimation: {exc}"
            ) from exc

        raw_trace: dict[str, Any] = {}
        logs: list[dict[str, Any]] = []
        native_deltas: list[BalanceDelta] = []

        try:
            trace_params: dict[str, Any] = {
                "from": sender,
                "to": intent.to,
                "data": intent.data,
            }
            trace_response = w3.manager.request_blocking(
                "debug_traceCall",
                [
                    trace_params,
                    "latest",
                    {"tracer": "callTracer", "tracerConfig": {"withLog": True}},
                ],
            )
            if isinstance(trace_response, dict):
                raw_trace = trace_response
                if trace_response.get("error"):
                    return SimulationResult(
                        success=False,
                        revert_reason=str(
                            trace_response.get("revertReason")
                            or trace_response["error"]
                        ),
                        gas_used=gas_used,
                        raw_trace=raw_trace,
                    )
                _collect_trace_logs_and_transfers(trace_response, logs, native_deltas)
        except Web3RPCError:
            # Some JSON-RPC nodes disable debug_traceCall; eth_call already passed.
            raw_trace = {"tracing": "unsupported"}
        except (OSError, TimeoutError, Web3Exception) as exc:
            raise SimulationUnavailableError(
                f"Simulator RPC unavailable during tracing: {exc}"
            ) from exc

        approvals, erc20_deltas = parse_erc20_logs(logs)
        return SimulationResult(
            success=True,
            revert_reason=None,
            gas_used=gas_used,
            balance_deltas=native_deltas + erc20_deltas,
            approvals=approvals,
            raw_trace=raw_trace,
        )
