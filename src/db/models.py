"""Storage contract. Rates are decimal fractions; tenors are years.

Discount factors use annual MOEX compounding: (1 + rate) ** (-tenor).
The calculation layer supplies discount factors and versioned scenario parameters.
"""

from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class EtlRun(Base):
    __tablename__ = "etl_runs"
    __table_args__ = (
        CheckConstraint("run_type IN ('manual', 'scheduled')", name="ck_etl_runs_type"),
        CheckConstraint(
            "status IN ('running', 'success', 'partial_success', 'failed', "
            "'skipped_calendar', 'no_data')",
            name="ck_etl_runs_status",
        ),
        CheckConstraint("date_from <= date_to", name="ck_etl_runs_date_range"),
        CheckConstraint(
            "rows_processed >= 0 AND rows_saved >= 0", name="ck_etl_runs_counts"
        ),
        CheckConstraint(
            "finished_at IS NULL OR finished_at >= started_at", name="ck_etl_runs_times"
        ),
        CheckConstraint(
            "(status = 'running' AND finished_at IS NULL) OR "
            "(status <> 'running' AND finished_at IS NOT NULL)",
            name="ck_etl_runs_finished",
        ),
        CheckConstraint(
            "status NOT IN ('skipped_calendar', 'no_data') OR "
            "(reason IS NOT NULL AND length(btrim(reason)) > 0)",
            name="ck_etl_runs_reason",
        ),
        CheckConstraint(
            "status NOT IN ('failed', 'partial_success') OR "
            "(error IS NOT NULL AND length(btrim(error)) > 0)",
            name="ck_etl_runs_error",
        ),
        Index("ix_etl_runs_started_at", "started_at"),
        Index("ix_etl_runs_status_started_at", "status", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        server_default=text("gen_random_uuid()"),
    )
    run_type: Mapped[str] = mapped_column(String(16))
    date_from: Mapped[date] = mapped_column(Date)
    date_to: Mapped[date] = mapped_column(Date)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(24), server_default=text("'running'"))
    rows_processed: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    rows_saved: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    reason: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)


class RawCurvePoint(Base):
    """One original, observed MOEX rate; no interpolated or missing values."""

    __tablename__ = "raw_curve_points"
    __table_args__ = (
        UniqueConstraint(
            "curve_date",
            "quote_time",
            "tenor",
            name="uq_raw_curve_points_snapshot_tenor",
        ),
        CheckConstraint(
            "tenor > 0 AND tenor < 'Infinity'::numeric",
            name="ck_raw_curve_points_tenor",
        ),
        CheckConstraint(
            "yield_rate > '-Infinity'::numeric AND yield_rate < 'Infinity'::numeric",
            name="ck_raw_curve_points_yield",
        ),
        Index("ix_raw_curve_points_etl_run_id", "etl_run_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    curve_date: Mapped[date] = mapped_column(Date)
    quote_time: Mapped[time] = mapped_column(Time(timezone=False))
    tenor: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    yield_rate: Mapped[Decimal] = mapped_column(Numeric())
    etl_run_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "etl_runs.id", name="fk_raw_curve_points_etl_run", ondelete="RESTRICT"
        )
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ProcessedCurvePoint(Base):
    """A baseline or stress point, with its own date/time/tenor and rate."""

    __tablename__ = "processed_curve_points"
    __table_args__ = (
        UniqueConstraint(
            "curve_date",
            "quote_time",
            "tenor",
            "scenario",
            "scenario_version",
            name="uq_processed_curve_points_key",
            postgresql_nulls_not_distinct=True,
        ),
        ForeignKeyConstraint(
            ["scenario", "scenario_version"],
            ["stress_shocks.scenario", "stress_shocks.version"],
            name="fk_processed_curve_points_scenario",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "scenario IN ('Baseline', 'Parallel_Up', 'Parallel_Down', 'Short_Up', 'Short_Down', 'Steepener', 'Flattener')",
            name="ck_processed_curve_points_scenario",
        ),
        CheckConstraint(
            "(scenario = 'Baseline' AND scenario_version IS NULL) OR (scenario <> 'Baseline' AND scenario_version IS NOT NULL)",
            name="ck_processed_curve_points_version",
        ),
        CheckConstraint(
            "tenor > 0 AND tenor < 'Infinity'::numeric",
            name="ck_processed_curve_points_tenor",
        ),
        CheckConstraint(
            "yield_rate > '-Infinity'::numeric AND yield_rate < 'Infinity'::numeric",
            name="ck_processed_curve_points_yield",
        ),
        CheckConstraint(
            "discount_factor > 0 AND discount_factor < 'Infinity'::numeric",
            name="ck_processed_curve_points_discount",
        ),
        Index("ix_processed_curve_points_etl_run_id", "etl_run_id"),
        Index(
            "ix_processed_curve_points_scenario",
            "scenario",
            "scenario_version",
            "curve_date",
            "quote_time",
            "tenor",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    curve_date: Mapped[date] = mapped_column(Date)
    quote_time: Mapped[time] = mapped_column(Time(timezone=False))
    tenor: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    scenario: Mapped[str] = mapped_column(String(32))
    scenario_version: Mapped[str | None] = mapped_column(String(64))
    yield_rate: Mapped[Decimal] = mapped_column(Numeric(18, 10))
    discount_factor: Mapped[Decimal] = mapped_column(Numeric(28, 18))
    etl_run_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "etl_runs.id", name="fk_processed_curve_points_etl_run", ondelete="RESTRICT"
        )
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    is_interpolated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    is_extrapolated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    is_deleted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )


class StressShock(Base):
    """One immutable scenario parameter set. New calibration = new version."""

    __tablename__ = "stress_shocks"
    __table_args__ = (
        UniqueConstraint(
            "scenario", "version", name="uq_stress_shocks_scenario_version"
        ),
        CheckConstraint(
            "scenario IN ('Parallel_Up', 'Parallel_Down', 'Short_Up', "
            "'Short_Down', 'Steepener', 'Flattener')",
            name="ck_stress_shocks_scenario",
        ),
        CheckConstraint("length(btrim(version)) > 0", name="ck_stress_shocks_version"),
        CheckConstraint(
            "jsonb_typeof(parameters) = 'object' AND parameters <> '{}'::jsonb",
            name="ck_stress_shocks_parameters",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    scenario: Mapped[str] = mapped_column(String(32))
    version: Mapped[str] = mapped_column(String(64))
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class UserScenario(Base):
    __tablename__ = "user_scenarios"

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))


class UserScenarioVersion(Base):
    """A saved revision includes its own bucket grid and calculation parameters."""

    __tablename__ = "user_scenario_versions"
    __table_args__ = (
        CheckConstraint("version > 0", name="ck_user_scenario_version_positive"),
        CheckConstraint(
            "legacy_grid OR valid_user_scenario_grid(buckets)", name="ck_user_scenario_version_grid",
        ),
    )

    scenario_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_scenarios.id", name="fk_user_scenario_version_scenario", ondelete="RESTRICT"),
        primary_key=True,
    )
    version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    legacy_grid: Mapped[bool] = mapped_column(Boolean, server_default=false())
    curve_date: Mapped[date] = mapped_column(Date)
    buckets: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class UserScenarioCurve(Base):
    """Immutable calculation for a scenario version and valuation date/time."""

    __tablename__ = "user_scenario_curves"
    __table_args__ = (
        ForeignKeyConstraint(
            ["scenario_id", "version"], ["user_scenario_versions.scenario_id", "user_scenario_versions.version"],
            name="fk_user_scenario_curve_version", ondelete="RESTRICT",
        ),
    )

    scenario_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    curve_date: Mapped[date] = mapped_column(Date, primary_key=True)
    quote_time: Mapped[time] = mapped_column(Time(timezone=False), primary_key=True)
    methodology_version: Mapped[str] = mapped_column(String(64))
    points: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
