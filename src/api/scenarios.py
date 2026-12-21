from collections.abc import Sequence
from dataclasses import asdict
from datetime import date, datetime, time
from decimal import Decimal
from typing import Annotated, Self
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import (
    AliasChoices,
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.api.exporting import XLSX_MEDIA_TYPE, ExportFormat, custom_curve_download
from src.db.models import UserScenario, UserScenarioCurve, UserScenarioVersion
from src.db.session import get_db
from src.etl.common import DataValidationError
from src.etl.custom_calculations import (
    MAX_BUCKETS,
    MAX_RATE_PCT,
    MAX_SHOCK_BPS,
    MAX_TENOR,
    METHODOLOGY_VERSION,
    MIN_RATE_PCT,
    CustomBucket,
    CustomPoint,
    calculate_custom_curve,
    custom_points_at,
    ordered_grid,
)
from src.etl.scheduler import MOSCOW

router = APIRouter(prefix="/custom", tags=["custom curves"])
Database = Annotated[Session, Depends(get_db)]
Version = Annotated[int, Field(gt=0)]
MIDNIGHT = time(0)


class BucketFields(BaseModel):
    # Versions saved before /custom use the original field names in JSONB.
    lower_years: Decimal = Field(
        validation_alias=AliasChoices("lower_years", "start_years")
    )
    upper_years: Decimal = Field(
        validation_alias=AliasChoices("upper_years", "end_years")
    )
    absolute_rate_pct: Decimal = Field(
        validation_alias=AliasChoices("absolute_rate_pct", "rate_pct")
    )
    shock_bps: Decimal = Field(validation_alias=AliasChoices("shock_bps", "shift_bps"))


class BucketInput(BaseModel):
    lower_years: Decimal = Field(ge=0, lt=MAX_TENOR, decimal_places=6)
    upper_years: Decimal = Field(gt=0, le=MAX_TENOR, decimal_places=6)
    absolute_rate_pct: Decimal = Field(
        ge=MIN_RATE_PCT, le=MAX_RATE_PCT, decimal_places=6
    )
    shock_bps: Decimal = Field(
        default=Decimal(0), ge=-MAX_SHOCK_BPS, le=MAX_SHOCK_BPS, decimal_places=6
    )


class CalculationRequest(BaseModel):
    buckets: Annotated[list[BucketInput], Field(min_length=1, max_length=MAX_BUCKETS)]


class ScenarioInput(CalculationRequest):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    description: Annotated[str | None, Field(max_length=2000)] = None
    curve_date: date | None = None

    @model_validator(mode="after")
    def reject_nul(self) -> Self:
        if "\x00" in self.name or "\x00" in (self.description or ""):
            raise ValueError("Текст поля содержит недопустимый нулевой символ")
        return self


class ScenarioUpdate(ScenarioInput):
    expected_version: Version | None = None


class ScenarioStatus(BaseModel):
    is_active: bool


class ScenarioSummary(ScenarioStatus):
    scenario_id: UUID
    version: int
    name: str
    description: str | None
    curve_date: date
    created_at: datetime


class ScenarioRevision(ScenarioSummary):
    buckets: list[BucketFields]


class Point(BucketFields):
    bucket_index: int
    tenor_years: Decimal
    stressed_rate_pct: Decimal
    discount_factor: Decimal


class Preview(BaseModel):
    methodology_version: str
    points: list[Point]


class Curve(Preview):
    scenario_id: UUID
    scenario_name: str
    version: int
    curve_date: date
    quote_time: time


class SnapshotRequest(BaseModel):
    curve_date: date
    quote_time: time = MIDNIGHT
    version: Version | None = None

    @field_validator("quote_time")
    @classmethod
    def local_quote_time(cls, value: time) -> time:
        if value.tzinfo is not None:
            raise ValueError("Время котировки задаётся без часового пояса")
        return value


class Period(BaseModel):
    date_from: date | None = None
    date_to: date | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("Начало периода не может быть позже конца")
        return self


def _grid(buckets: Sequence[BucketInput | BucketFields]) -> tuple[CustomBucket, ...]:
    try:
        return ordered_grid([CustomBucket(**bucket.model_dump()) for bucket in buckets])
    except DataValidationError as exc:
        raise HTTPException(422, str(exc)) from exc


def _points(points: list[CustomPoint]) -> list[Point]:
    return [
        Point(
            **asdict(point.bucket),
            bucket_index=point.bucket_index,
            tenor_years=point.tenor,
            stressed_rate_pct=point.bucket.stressed_rate_pct,
            discount_factor=point.discount_factor,
        )
        for point in points
    ]


def _calculate(buckets: Sequence[CustomBucket]) -> list[Point]:
    try:
        return _points(calculate_custom_curve(buckets))
    except DataValidationError as exc:
        raise HTTPException(422, str(exc)) from exc


def _scenario(
    session: Session, scenario_id: UUID, *, lock: bool = False
) -> UserScenario:
    scenario = session.get(UserScenario, scenario_id, with_for_update=lock)
    if scenario is None:
        raise HTTPException(404, "Пользовательский сценарий не найден")
    return scenario


def _revision(
    session: Session, scenario_id: UUID, version: int | None = None
) -> UserScenarioVersion:
    statement = select(UserScenarioVersion).where(
        UserScenarioVersion.scenario_id == scenario_id
    )
    if version is not None:
        statement = statement.where(UserScenarioVersion.version == version)
    row = session.scalar(
        statement.order_by(UserScenarioVersion.version.desc()).limit(1)
    )
    if row is None:
        raise HTTPException(404, "Версия сценария не найдена")
    return row


def _buckets(row: UserScenarioVersion) -> list[BucketFields]:
    return [BucketFields.model_validate(bucket) for bucket in row.buckets]


def _revision_response(
    scenario: UserScenario, row: UserScenarioVersion
) -> ScenarioRevision:
    return ScenarioRevision(
        scenario_id=scenario.id,
        is_active=scenario.is_active,
        version=row.version,
        name=row.name,
        description=row.description,
        curve_date=row.curve_date,
        created_at=row.created_at,
        buckets=_buckets(row),
    )


def _add_revision(
    session: Session,
    scenario: UserScenario,
    payload: ScenarioInput,
    version: int,
    curve_date: date,
    grid: Sequence[CustomBucket],
) -> UserScenarioVersion:
    row = UserScenarioVersion(
        scenario_id=scenario.id,
        version=version,
        name=payload.name,
        description=payload.description,
        curve_date=curve_date,
        buckets=[
            BucketFields(**asdict(bucket)).model_dump(mode="json") for bucket in grid
        ],
    )
    session.add(row)
    session.flush()
    return row


def _add_curve(
    session: Session,
    row: UserScenarioVersion,
    day: date,
    quote_time: time,
    points: list[Point],
) -> UserScenarioCurve:
    snapshot = UserScenarioCurve(
        scenario_id=row.scenario_id,
        version=row.version,
        curve_date=day,
        quote_time=quote_time,
        methodology_version=METHODOLOGY_VERSION,
        points=[point.model_dump(mode="json") for point in points],
    )
    session.add(snapshot)
    return snapshot


def _curve_response(snapshot: UserScenarioCurve, name: str) -> Curve:
    return Curve(
        scenario_id=snapshot.scenario_id,
        scenario_name=name,
        version=snapshot.version,
        curve_date=snapshot.curve_date,
        quote_time=snapshot.quote_time,
        methodology_version=snapshot.methodology_version,
        points=snapshot.points,
    )


def _curves(
    session: Session, ids: Sequence[UUID], period: Period, version: int | None = None
):
    snapshot = UserScenarioCurve
    revision = UserScenarioVersion
    statement = (
        select(snapshot, revision.name)
        .join(revision)
        .where(snapshot.scenario_id.in_(ids))
    )
    if period.date_from is not None:
        statement = statement.where(snapshot.curve_date >= period.date_from)
    if period.date_to is not None:
        statement = statement.where(snapshot.curve_date <= period.date_to)
    if version is not None:
        statement = statement.where(snapshot.version == version)
    return session.execute(
        statement.order_by(
            snapshot.curve_date,
            snapshot.quote_time,
            snapshot.scenario_id,
            snapshot.version,
        )
    )


@router.post(
    "/scenarios/calculate", response_model=Preview, summary="Предпросмотр расчёта"
)
def preview(payload: CalculationRequest):
    return Preview(
        methodology_version=METHODOLOGY_VERSION,
        points=_calculate(_grid(payload.buckets)),
    )


@router.post(
    "/scenarios",
    response_model=ScenarioRevision,
    status_code=201,
    summary="Создать сценарий",
)
def create_scenario(payload: ScenarioInput, session: Database):
    grid = _grid(payload.buckets)
    points = _calculate(grid)
    scenario = UserScenario(id=uuid4(), is_active=True)
    session.add(scenario)
    session.flush()
    day = payload.curve_date or datetime.now(MOSCOW).date()
    row = _add_revision(session, scenario, payload, 1, day, grid)
    _add_curve(session, row, day, MIDNIGHT, points)
    result = _revision_response(scenario, row)
    session.commit()
    return result


@router.get(
    "/scenarios", response_model=list[ScenarioSummary], summary="Список сценариев"
)
def list_scenarios(session: Database):
    latest = (
        select(UserScenarioVersion)
        .distinct(UserScenarioVersion.scenario_id)
        .order_by(UserScenarioVersion.scenario_id, UserScenarioVersion.version.desc())
        .subquery()
    )
    return (
        session.execute(
            select(
                latest.c.scenario_id,
                latest.c.version,
                latest.c.name,
                latest.c.description,
                latest.c.curve_date,
                latest.c.created_at,
                UserScenario.is_active,
            )
            .join(UserScenario, UserScenario.id == latest.c.scenario_id)
            .order_by(latest.c.created_at.desc(), latest.c.scenario_id)
        )
        .mappings()
        .all()
    )


@router.get(
    "/scenarios/{scenario_id}",
    response_model=ScenarioRevision,
    summary="Актуальная версия",
)
def get_scenario(scenario_id: UUID, session: Database):
    return _revision_response(
        _scenario(session, scenario_id), _revision(session, scenario_id)
    )


@router.get(
    "/scenarios/{scenario_id}/versions",
    response_model=list[ScenarioRevision],
    summary="Все версии",
)
def list_versions(scenario_id: UUID, session: Database):
    scenario = _scenario(session, scenario_id)
    rows = session.scalars(
        select(UserScenarioVersion)
        .where(UserScenarioVersion.scenario_id == scenario_id)
        .order_by(UserScenarioVersion.version.desc())
    )
    return [_revision_response(scenario, row) for row in rows]


@router.put(
    "/scenarios/{scenario_id}",
    response_model=ScenarioRevision,
    summary="Редактировать сценарий",
)
def edit_scenario(scenario_id: UUID, payload: ScenarioUpdate, session: Database):
    scenario = _scenario(session, scenario_id, lock=True)
    current = _revision(session, scenario_id)
    if not scenario.is_active:
        raise HTTPException(
            409, "Восстановите сценарий из архива перед редактированием"
        )
    if (
        payload.expected_version is not None
        and payload.expected_version != current.version
    ):
        raise HTTPException(
            409, "Сценарий изменён. Откройте актуальную версию в справочнике"
        )
    grid = _grid(payload.buckets)
    day = payload.curve_date or current.curve_date
    comparable_buckets = [BucketFields(**asdict(bucket)) for bucket in grid]
    changed = (
        current.name,
        current.description,
        current.curve_date,
        _buckets(current),
    ) != (
        payload.name,
        payload.description,
        day,
        comparable_buckets,
    )
    row = current
    if changed:
        row = _add_revision(session, scenario, payload, current.version + 1, day, grid)
    if (
        changed
        or session.get(UserScenarioCurve, (scenario_id, current.version, day, MIDNIGHT))
        is None
    ):
        _add_curve(session, row, day, MIDNIGHT, _calculate(grid))
    result = _revision_response(scenario, row)
    session.commit()
    return result


@router.patch(
    "/scenarios/{scenario_id}",
    response_model=ScenarioRevision,
    summary="Архивировать или восстановить",
)
def set_status(scenario_id: UUID, payload: ScenarioStatus, session: Database):
    scenario = _scenario(session, scenario_id, lock=True)
    scenario.is_active = payload.is_active
    result = _revision_response(scenario, _revision(session, scenario_id))
    session.commit()
    return result


@router.post(
    "/scenarios/{scenario_id}/calculate",
    response_model=Curve,
    summary="Рассчитать и сохранить кривую за дату",
)
def calculate_saved(scenario_id: UUID, payload: SnapshotRequest, session: Database):
    scenario = _scenario(session, scenario_id, lock=True)
    row = _revision(session, scenario_id, payload.version)
    snapshot = session.get(
        UserScenarioCurve,
        (scenario_id, row.version, payload.curve_date, payload.quote_time),
    )
    if snapshot is not None:
        return _curve_response(snapshot, row.name)
    if not scenario.is_active:
        raise HTTPException(409, "Восстановите сценарий из архива для нового расчёта")
    points = _calculate(_grid(_buckets(row)))
    snapshot = _add_curve(session, row, payload.curve_date, payload.quote_time, points)
    result = _curve_response(snapshot, row.name)
    session.commit()
    return result


@router.get(
    "/scenarios/{scenario_id}/curves",
    response_model=list[Curve],
    summary="Сохранённые расчёты за период",
)
def list_curves(
    scenario_id: UUID,
    session: Database,
    period: Annotated[Period, Query()],
    version: Version | None = None,
):
    _scenario(session, scenario_id)
    if version is not None:
        _revision(session, scenario_id, version)
    return [
        _curve_response(snapshot, name)
        for snapshot, name in _curves(session, [scenario_id], period, version)
    ]


@router.get(
    "/scenarios/{scenario_id}/tenors",
    response_model=Preview,
    summary="Ставки и дисконтирование для заданных теноров",
)
def lookup_tenors(
    scenario_id: UUID,
    session: Database,
    tenor: Annotated[list[Decimal], Query(min_length=1)],
    version: Version | None = None,
):
    row = _revision(session, scenario_id, version)
    grid = _grid(_buckets(row))
    try:
        return Preview(
            methodology_version=METHODOLOGY_VERSION,
            points=_points(custom_points_at(grid, tenor)),
        )
    except DataValidationError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get(
    "/export",
    summary="Скачать сохранённые пользовательские кривые",
    response_class=Response,
    responses={
        200: {
            "content": {
                "text/csv": {"schema": {"type": "string", "format": "binary"}},
                XLSX_MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}},
            }
        }
    },
)
def export_curves(
    session: Database,
    scenario_id: Annotated[list[UUID], Query(min_length=1)],
    date_from: date,
    date_to: date,
    file_format: Annotated[ExportFormat, Query(alias="format")] = "csv",
):
    if date_from > date_to:
        raise HTTPException(422, "Начало периода не может быть позже конца")
    ids = list(dict.fromkeys(scenario_id))
    found = set(
        session.scalars(select(UserScenario.id).where(UserScenario.id.in_(ids)))
    )
    if found != set(ids):
        raise HTTPException(404, "Один или несколько сценариев не найдены")
    curves = [
        _curve_response(snapshot, name)
        for snapshot, name in _curves(
            session, ids, Period(date_from=date_from, date_to=date_to)
        )
    ]
    if not curves:
        raise HTTPException(404, "Нет сохранённых расчётов за выбранный период")
    return custom_curve_download(date_from, date_to, curves, file_format)


@router.get(
    "/scenarios/{scenario_id}/export",
    response_class=Response,
    summary="Выгрузить один сценарий",
)
def export_scenario(
    scenario_id: UUID,
    session: Database,
    date_from: date,
    date_to: date,
    file_format: Annotated[ExportFormat, Query(alias="format")] = "csv",
):
    return export_curves(session, [scenario_id], date_from, date_to, file_format)
