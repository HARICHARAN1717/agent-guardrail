"""Strict Pydantic schemas and deterministic hex validators for proxy-api."""

import re
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_EVM_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_SELECTOR_RE = re.compile(r"^0x[0-9a-fA-F]{8}$")
_HEX_DATA_RE = re.compile(r"^0x(?:[0-9a-fA-F]{2})*$")


def _validate_and_normalize_address(value: str) -> str:
    if not _EVM_ADDRESS_RE.match(value):
        raise ValueError(f"Invalid EVM address: {value!r}")
    return value.lower()


def _validate_and_normalize_selector(value: str) -> str:
    if not _SELECTOR_RE.match(value):
        raise ValueError(f"Invalid 4-byte ABI selector: {value!r}")
    return value.lower()


def _validate_and_normalize_hex_data(value: str) -> str:
    if not _HEX_DATA_RE.match(value):
        raise ValueError("Calldata must be 0x-prefixed even-length hex string")
    return value.lower()


class PolicyUpsertRequest(BaseModel):
    """Request payload for creating or updating an agent security policy."""

    agent_id: str = Field(..., min_length=1, max_length=128)
    max_tx_usd: Decimal = Field(..., ge=Decimal("0"))
    max_daily_usd: Decimal = Field(..., ge=Decimal("0"))
    allowed_contracts: list[str] = Field(default_factory=list)
    allowed_selectors: list[str] = Field(default_factory=list)
    max_tx_per_minute: int = Field(..., ge=1)
    is_frozen: bool = False

    @field_validator("max_tx_usd", "max_daily_usd")
    @classmethod
    def _ensure_finite_decimal(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("Spend cap must be a finite decimal")
        return value

    @field_validator("allowed_contracts")
    @classmethod
    def _normalize_contracts(cls, values: list[str]) -> list[str]:
        return [_validate_and_normalize_address(v) for v in values]

    @field_validator("allowed_selectors")
    @classmethod
    def _normalize_selectors(cls, values: list[str]) -> list[str]:
        return [_validate_and_normalize_selector(v) for v in values]


class PolicyResponse(BaseModel):
    """Response payload representing a stored agent security policy."""

    model_config = ConfigDict(from_attributes=True)

    agent_id: str
    max_tx_usd: Decimal
    max_daily_usd: Decimal
    allowed_contracts: list[str]
    allowed_selectors: list[str]
    max_tx_per_minute: int
    is_frozen: bool


class EvaluateIntentRequest(BaseModel):
    """Strict schema for AI agent transaction intent evaluation."""

    agent_id: str = Field(..., min_length=1, max_length=128)
    chain_id: int = Field(..., gt=0)
    from_address: str | None = None
    to: str
    value_usd: Decimal = Field(..., ge=Decimal("0"))
    data: str = "0x"
    reasoning: str

    @field_validator("from_address")
    @classmethod
    def _validate_from_address(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_and_normalize_address(value)

    @field_validator("to")
    @classmethod
    def _validate_to(cls, value: str) -> str:
        return _validate_and_normalize_address(value)

    @field_validator("value_usd")
    @classmethod
    def _validate_value_usd(cls, value: Decimal) -> Decimal:
        if not value.is_finite():
            raise ValueError("value_usd must be a finite decimal")
        return value

    @field_validator("data")
    @classmethod
    def _validate_data(cls, value: str) -> str:
        return _validate_and_normalize_hex_data(value)


class EvaluateIntentResponse(BaseModel):
    """Deterministic evaluation result backed by an immutable audit record."""

    decision: Literal["ALLOW", "BLOCK"]
    reason: str
    audit_id: str


class ExecuteIntentRequest(EvaluateIntentRequest):
    """Request payload for gated evaluation and key-isolated transaction signing."""

    vault_address: str | None = None
    value_wei: int = Field(default=0, ge=0)
    nonce: int = Field(default=0, ge=0)
    gas_limit: int = Field(default=210_000, gt=0)
    max_fee_per_gas_wei: int = Field(default=1_000_000_000, gt=0)
    max_priority_fee_per_gas_wei: int = Field(default=100_000_000, ge=0)

    @field_validator("vault_address")
    @classmethod
    def _validate_vault_address(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_and_normalize_address(value)


class SignedTxSchema(BaseModel):
    """Signed transaction payload returned only after Phase 1 and Phase 2 ALLOW."""

    raw_transaction: str
    tx_hash: str
    signer_address: str
    provider: str


class ExecuteIntentResponse(BaseModel):
    """Execution gate response combining audit decision and optional signed tx."""

    decision: Literal["ALLOW", "BLOCK"]
    reason: str
    audit_id: str
    signed_tx: SignedTxSchema | None = None
