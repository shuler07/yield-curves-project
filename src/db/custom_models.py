from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Identity, Index, Integer, Numeric, String, Text, Time, UniqueConstraint, false, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class CustomBase(DeclarativeBase):
    pass


class CustomScenario(CustomBase):
    __tablename__ = "custom_scenarios"
    __table_args__ = (UniqueConstraint("name", name="uq_custom_scenarios_name"),)
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CustomScenarioVersion(CustomBase):
    __tablename__ = "custom_scenario_versions"
    __table_args__ = (UniqueConstraint("scenario_id", "version", name="uq_custom_scenario_versions_version"),)
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4, server_default=text("gen_random_uuid()"))
    scenario_id: Mapped[UUID] = mapped_column(ForeignKey("custom_scenarios.id", ondelete="CASCADE"))
    version: Mapped[str] = mapped_column(String(64))
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CustomScenarioBucket(CustomBase):
    __tablename__ = "custom_scenario_buckets"
    id: Mapped[int] = mapped_column(BigInteger := Identity(), Identity(), primary_key=True)
