from datetime import date, datetime, time
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class RawPoint(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    tenor: Decimal
    yield_rate: Decimal
    etl_run_id: UUID


class ProcessedPoint(RawPoint):
    discount_factor: Decimal
    is_interpolated: bool
    is_extrapolated: bool


class RawSnapshotResponse(BaseModel):
    curve_date: date
    quote_time: time
    points: list[RawPoint]


class CurveResponse(BaseModel):
    scenario: str
    scenario_version: str | None
    points: list[ProcessedPoint]


class ProcessedSnapshotResponse(BaseModel):
    curve_date: date
    quote_time: time
    curves: list[CurveResponse]


class RawHistoryResponse(BaseModel):
    date_from: date
    date_to: date
    missing_dates: list[date]
    snapshots: list[RawSnapshotResponse]


class ProcessedHistoryResponse(BaseModel):
    date_from: date
    date_to: date
    missing_dates: list[date]
    snapshots: list[ProcessedSnapshotResponse]


class CurveAvailability(BaseModel):
    raw_dates: list[date]
    processed_dates: list[date]


class ManualEtlRequest(BaseModel):
    curve_date: date


class ManualEtlResponse(BaseModel):
    curve_date: date
    etl_run_id: UUID
    status: Literal["success", "no_data", "failed", "partial_success"]
    snapshot_count: int
    rows_saved: int


class EtlRunEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    run_type: Literal["manual", "scheduled"]
    date_from: date
    date_to: date
    started_at: datetime
    finished_at: datetime | None
    status: Literal[
        "running", "success", "partial_success", "failed", "skipped_calendar", "no_data"
    ]
    rows_processed: int
    rows_saved: int
    reason: str | None
    error: str | None


class EtlRunHistory(BaseModel):
    runs: list[EtlRunEntry]
    has_more: bool
