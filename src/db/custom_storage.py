from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Identity, Index, Integer, Numeric, String, Text, Time, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func


class CustomBase(DeclarativeBase):
    pass


class CustomScenario(CustomBase):
    __tablename__ = "custom_scenarios"
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
                                     server_default=text("gen_random_uuid()"))
    name: Mapped[str] = mapped_column(String(64), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True,
                                           server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CustomScenarioVersion(CustomBase):
    __tablename__ = "custom_scenario_versions"
    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4,
                                     server_default=text("gen_random_uuid()"))
    scenario_id: Mapped[UUID] = mapped_column(ForeignKey("custom_scenarios.id", ondelete="CASCADE"))
    version: Mapped[str] = mapped_column(String(64))
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CustomScenarioBucket(CustomBase):
    __tablename__ = "custom_scenario_buckets"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    version_id: Mapped[UUID] = mapped_column(ForeignKey("custom_scenario_versions.id", ondelete="CASCADE"))
    bucket_index: Mapped[int] = mapped_column(Integer)
    lower_years: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    upper_years: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    absolute_rate_pct: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    shock_bps: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default=text("0"))


class CustomCurveResult(CustomBase):
    __tablename__ = "custom_curve_results"
    __table_args__ = (Index("ix_custom_curve_results_lookup_v2", "curve_date", "quote_time", "version_id"),)
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    curve_date: Mapped[date] = mapped_column(Date)
    quote_time: Mapped[time] = mapped_column(Time(timezone=False), server_default=text("'00:00:00'::time"))
    version_id: Mapped[UUID] = mapped_column(ForeignKey("custom_scenario_versions.id", ondelete="RESTRICT"))
    bucket_index: Mapped[int] = mapped_column(Integer)
    lower_years: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    upper_years: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    absolute_rate: Mapped[Decimal] = mapped_column(Numeric(18, 10))
    shock: Mapped[Decimal] = mapped_column(Numeric(18, 10))
    stressed_yield: Mapped[Decimal] = mapped_column(Numeric(18, 10))
    discount_factor: Mapped[Decimal] = mapped_column(Numeric(28, 18))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
