from collections import defaultdict
from collections.abc import Callable
from datetime import date as Date
from datetime import datetime
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.availability import curve_availability
from src.api.exporting import (
    XLSX_MEDIA_TYPE,
    ExportFormat,
    ExportSnapshot,
    curve_download,
)
from src.api.loading import get_history_loader, run_manual_etl
from src.api.schemas import (
    CurveAvailability,
    CurveResponse,
    EtlRunHistory,
    ManualEtlRequest,
    ManualEtlResponse,
    ProcessedHistoryResponse,
    ProcessedPoint,
    ProcessedSnapshotResponse,
    RawHistoryResponse,
    RawPoint,
    RawSnapshotResponse,
)
from src.db.models import EtlRun, ProcessedCurvePoint, RawCurvePoint
from src.db.session import get_db
from src.etl.calculations import SCENARIOS
from src.etl.common import MIN_SOURCE_DATE, TARGET_TERMS, DateRange
from src.etl.scheduler import MOSCOW

router = APIRouter(prefix="/curves", tags=["curves"])
etl_router = APIRouter(prefix="/etl", tags=["etl"])


def requested_dates(
    date: Date | None = None,
    date_from: Date | None = None,
    date_to: Date | None = None,
) -> DateRange:
    if date is not None and date_from is None and date_to is None:
        return DateRange(date, date)
    if (
        date is None
        and date_from is not None
        and date_to is not None
        and date_from <= date_to
    ):
        return DateRange(date_from, date_to)
    raise HTTPException(
        422, "Нужен date либо date_from и date_to; начало не позже конца"
    )


Dates = Annotated[DateRange, Depends(requested_dates)]
Database = Annotated[Session, Depends(get_db)]
Loader = Annotated[Callable, Depends(get_history_loader)]
LoadMissing = Annotated[bool, Query(description="Загрузить пропуски с MOEX")]


@router.get("/raw", response_model=RawHistoryResponse, summary="Исходные ставки MOEX")
def raw_curves(
    dates: Dates,
    session: Database,
    request: Request,
    loader: Loader,
    load_missing: LoadMissing = True,
):
    if not load_missing:
        return read_raw_curves(dates, session)
    return loader(
        partial(read_raw_curves, dates, session),
        session,
        timeout=request.app.state.settings.timeout_seconds,
    )


def read_raw_snapshots(dates: DateRange, session: Session) -> list[RawSnapshotResponse]:
    rows = session.scalars(
        select(RawCurvePoint)
        .where(RawCurvePoint.curve_date.between(dates.start, dates.end))
        .order_by(
            RawCurvePoint.curve_date, RawCurvePoint.quote_time, RawCurvePoint.tenor
        )
    )
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row.curve_date, row.quote_time)].append(RawPoint.model_validate(row))
    return [
        RawSnapshotResponse(curve_date=day, quote_time=time, points=points)
        for (day, time), points in grouped.items()
    ]


def read_raw_curves(dates: DateRange, session: Session):
    snapshots = read_raw_snapshots(dates, session)
    available = {snapshot.curve_date for snapshot in snapshots}
    return RawHistoryResponse(
        date_from=dates.start,
        date_to=dates.end,
        missing_dates=[day for day in dates.days() if day not in available],
        snapshots=snapshots,
    )


@router.get(
    "/processed",
    response_model=ProcessedHistoryResponse,
    summary="Базовая и шесть стрессовых кривых",
)
def processed_curves(
    dates: Dates,
    session: Database,
    request: Request,
    loader: Loader,
    scenario_version: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
    load_missing: LoadMissing = True,
):
    if not load_missing:
        return read_processed_curves(dates, session, scenario_version)
    return loader(
        partial(read_processed_curves, dates, session, scenario_version),
        session,
        timeout=request.app.state.settings.timeout_seconds,
        version=scenario_version,
    )


@router.get(
    "/availability",
    response_model=CurveAvailability,
    summary="Даты с сохранёнными исходными и рассчитанными кривыми",
)
def available_curve_dates(dates: Dates, session: Database):
    return curve_availability(dates, session)


@router.get(
    "/export",
    response_class=Response,
    summary="Скачать выбранные кривые за период",
    responses={
        200: {
            "content": {
                "text/csv": {"schema": {"type": "string", "format": "binary"}},
                XLSX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}},
            }
        },
        404: {"description": "Нет данных для выгрузки или есть пропуск в будний день"},
    },
)
def export_curve(
    dates: Dates,
    session: Database,
    curve: Annotated[
        list[str] | None, Query(description="raw, Baseline или имена стресс-сценариев")
    ] = None,
    file_format: Annotated[ExportFormat, Query(alias="format")] = "csv",
):
    selected = list(dict.fromkeys(curve or ["Baseline"]))
    if set(selected).difference(("raw", "Baseline", *SCENARIOS)):
        raise HTTPException(422, "Неизвестная кривая для выгрузки")

    # Readers return snapshots in time order. Keep the latest available per day.
    want_raw = "raw" in selected
    want_processed = any(name != "raw" for name in selected)
    raw = {}
    if want_raw:
        raw = {snap.curve_date: snap for snap in read_raw_snapshots(dates, session)}
    processed = {}
    if want_processed:
        processed = {
            snap.curve_date: snap for snap in read_processed_snapshots(dates, session)
        }

    snapshots = []
    for day in dates.days():
        missing_raw = want_raw and day not in raw
        missing_processed = want_processed and day not in processed
        if missing_raw or missing_processed:
            if day.weekday() >= 5:
                continue
            description = "исходных данных" if missing_raw else "рассчитанных кривых"
            raise HTTPException(404, f"Нет {description} за {day:%d.%m.%Y}")

        for name in selected:
            if name == "raw":
                original = raw[day]
                snapshots.append(
                    ExportSnapshot(day, original.quote_time, name, original.points)
                )
            else:
                calculated = processed[day]
                series = next(item for item in calculated.curves if item.scenario == name)
                snapshots.append(
                    ExportSnapshot(
                        day,
                        calculated.quote_time,
                        name,
                        series.points,
                        series.scenario_version,
                    )
                )
    if not snapshots:
        raise HTTPException(404, "Нет данных для выгрузки за выбранный период")
    return curve_download(dates, selected, snapshots, file_format)


@etl_router.get("/runs", response_model=EtlRunHistory, summary="История запусков ETL")
def list_etl_runs(
    session: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    runs = session.scalars(
        select(EtlRun)
        .order_by(EtlRun.started_at.desc(), EtlRun.id.desc())
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return {"runs": runs[:limit], "has_more": len(runs) > limit}


@etl_router.post(
    "/runs", response_model=ManualEtlResponse, summary="Запустить ETL за дату"
)
def create_etl_run(payload: ManualEtlRequest, session: Database, request: Request):
    day = payload.curve_date
    if not MIN_SOURCE_DATE <= day <= datetime.now(MOSCOW).date():
        raise HTTPException(422, "Выберите дату с 2014-01-01 по сегодня включительно")
    result = run_manual_etl(
        day, session, timeout=request.app.state.settings.timeout_seconds
    )
    return ManualEtlResponse(
        curve_date=day,
        etl_run_id=result.run_id,
        status=result.status,
        snapshot_count=result.snapshot_count,
        rows_saved=result.rows_saved,
    )


def read_processed_snapshots(
    dates: DateRange, session: Session, scenario_version: str | None = None
) -> list[ProcessedSnapshotResponse]:
    statement = (
        select(ProcessedCurvePoint, EtlRun.started_at)
        .join(EtlRun, EtlRun.id == ProcessedCurvePoint.etl_run_id)
        .where(
            ProcessedCurvePoint.curve_date.between(dates.start, dates.end),
            ProcessedCurvePoint.is_deleted.is_(False),
        )
        .order_by(
            ProcessedCurvePoint.curve_date,
            ProcessedCurvePoint.quote_time,
            ProcessedCurvePoint.tenor,
        )
    )
    if scenario_version is not None:
        statement = statement.where(
            (ProcessedCurvePoint.scenario == "Baseline")
            | (ProcessedCurvePoint.scenario_version == scenario_version)
        )
    grouped = defaultdict(list)
    for row, started_at in session.execute(statement):
        grouped[(row.curve_date, row.quote_time)].append((row, started_at))
    snapshots = []
    target = set(TARGET_TERMS)
    for (day, time), entries in grouped.items():
        baseline = [row for row, _ in entries if row.scenario == "Baseline"]
        if {row.tenor for row in baseline} != target:
            continue
        versions = defaultdict(lambda: defaultdict(list))
        latest = {}
        for row, started_at in entries:
            if row.scenario != "Baseline":
                versions[row.scenario_version][row.scenario].append(row)
                latest[row.scenario_version] = max(
                    latest.get(row.scenario_version, started_at), started_at
                )
        complete = [
            version
            for version, scenarios in versions.items()
            if set(scenarios) == set(SCENARIOS)
            and all(
                {row.tenor for row in scenarios[name]} == target for name in SCENARIOS
            )
        ]
        if not complete:
            continue
        # Select one complete calibration, never mix scenarios from different versions.
        version = max(complete, key=lambda item: (latest[item], item))
        curves = [
            CurveResponse(
                scenario="Baseline",
                scenario_version=None,
                points=[ProcessedPoint.model_validate(row) for row in baseline],
            )
        ]
        curves.extend(
            CurveResponse(
                scenario=name,
                scenario_version=version,
                points=[
                    ProcessedPoint.model_validate(row)
                    for row in versions[version][name]
                ],
            )
            for name in SCENARIOS
        )
        snapshots.append(
            ProcessedSnapshotResponse(curve_date=day, quote_time=time, curves=curves)
        )
    return snapshots


def read_processed_curves(
    dates: DateRange, session: Session, scenario_version: str | None = None
):
    snapshots = read_processed_snapshots(dates, session, scenario_version)
    available = {snapshot.curve_date for snapshot in snapshots}
    return ProcessedHistoryResponse(
        date_from=dates.start,
        date_to=dates.end,
        missing_dates=[day for day in dates.days() if day not in available],
        snapshots=snapshots,
    )
