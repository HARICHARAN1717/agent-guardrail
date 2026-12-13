"""SQLAlchemy ORM models for agent policies and immutable audit logs."""

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, JSON, Numeric, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


class AgentPolicy(Base):
    """Deterministic security and spend policy per AI agent."""

    __tablename__ = "agent_policies"

    agent_id: Mapped[str] = mapped_column(String(128), primary_key=True, index=True)
    max_tx_usd: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    max_daily_usd: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    allowed_contracts: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    allowed_selectors: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    max_tx_per_minute: Mapped[int] = mapped_column(Integer, nullable=False)
    is_frozen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )


class AuditLog(Base):
    """Immutable append-only audit trail for every evaluated transaction intent."""

    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, default=_utc_now
    )
    agent_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    chain_id: Mapped[int] = mapped_column(Integer, nullable=False)
    to_address: Mapped[str] = mapped_column(String(42), nullable=False)
    value_usd: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    data: Mapped[str] = mapped_column(Text, nullable=False)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    simulation_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="SKIPPED"
    )
    simulation_summary: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )
