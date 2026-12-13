"""Strict Pydantic schemas and deterministic hex validators for proxy-api."""

import re
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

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
    hitl_threshold_usd: Decimal | None = Field(default=None, ge=Decimal("0"))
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

    @field_validator("hitl_threshold_usd")
    @classmethod
    def _ensure_finite_hitl(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not value.is_finite():
            raise ValueError("HITL threshold must be a finite decimal")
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
    hitl_threshold_usd: Decimal | None = None
    allowed_contracts: list[str]
    allowed_selectors: list[str]
    max_tx_per_minute: int
    is_frozen: bool


class PolicyWithSpendResponse(PolicyResponse):
    """Policy summary enriched with live 24-hour rolling USD spend."""

    daily_spent_usd: Decimal


class FreezeResponse(BaseModel):
    """Kill-switch freeze/unfreeze response."""

    agent_id: str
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

    decision: Literal["ALLOW", "BLOCK", "PENDING_APPROVAL"]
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

    decision: Literal["ALLOW", "BLOCK", "PENDING_APPROVAL"]
    reason: str
    audit_id: str
    signed_tx: SignedTxSchema | None = None


class AuditLogResponse(BaseModel):
    """Serialized immutable audit log entry."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    timestamp: datetime
    agent_id: str
    chain_id: int
    to_address: str
    value_usd: Decimal
    data: str
    reasoning: str
    decision: str
    reason: str
    simulation_status: str
    simulation_summary: dict[str, Any] | None = None


class AuditLogListResponse(BaseModel):
    """Paginated audit log query response."""

    items: list[AuditLogResponse]
    total: int
    limit: int
    offset: int


class PendingApprovalResponse(BaseModel):
    """Pending HITL approval combined with original evaluation details."""

    audit_id: str
    agent_id: str
    status: str
    created_at: datetime
    chain_id: int
    to_address: str
    value_usd: Decimal
    data: str
    reasoning: str
    reason: str
    simulation_status: str
    simulation_summary: dict[str, Any] | None = None


class ApprovalResolveRequest(BaseModel):
    """Operator action resolving a pending HITL approval."""

    action: Literal["APPROVE", "REJECT"]
    note: str | None = None


class ApprovalResolveResponse(BaseModel):
    """Result of resolving a pending HITL approval."""

    audit_id: str
    agent_id: str
    status: Literal["APPROVED", "REJECTED"]
    decision: Literal["ALLOW", "BLOCK"]
    resolution_audit_id: str
    resolved_at: datetime
