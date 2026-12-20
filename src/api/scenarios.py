from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Self
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.models import UserScenarioVersion
from src.db.session import get_db

router = APIRouter(prefix="/scenarios", tags=["user scenarios"])
Database = Annotated[Session, Depends(get_db)]
Tenor = Annotated[Decimal, Field(ge=0, le=Decimal("999999.999999"), decimal_places=6)]
RateInput = Annotated[Decimal, Field(max_digits=16, decimal_places=6)]
Version = Annotated[int, Field(gt=0)]


class Bucket(BaseModel):
    start_years: Tenor
    end_years: Tenor
    rate_pct: RateInput
    shift_bps: RateInput

    @model_validator(mode="after")
    def check_bounds(self) -> Self:
        if self.start_years >= self.end_years:
            raise ValueError("Начало бакета должно быть меньше конца")
        return self


class CalculationRequest(BaseModel):
    buckets: Annotated[list[Bucket], Field(min_length=1)]

    @model_validator(mode="after")
    def check_grid(self) -> Self:
        self.buckets.sort(key=lambda bucket: bucket.start_years)
        if any(
            left.end_years > right.start_years
            for left, right in zip(self.buckets, self.buckets[1:])
        ):
            raise ValueError("Границы бакетов пересекаются")
        return self


class BucketResult(Bucket):
    stressed_rate_pct: Decimal


class CalculationResponse(BaseModel):
    buckets: list[BucketResult]


class ScenarioInput(CalculationRequest):
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
    ]
    curve_date: date


class ScenarioUpdate(ScenarioInput):
    expected_version: Version


class ScenarioSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    scenario_id: UUID
    version: int
    name: str
    curve_date: date
    created_at: datetime


class ScenarioRevision(ScenarioSummary):
    buckets: list[Bucket]


@router.post(
    "/calculate",
    response_model=CalculationResponse,
    summary="Рассчитать ставки по бакетам",
)
def calculate(payload: CalculationRequest):
    return CalculationResponse(
        buckets=[
            BucketResult(
                **bucket.model_dump(),
                stressed_rate_pct=bucket.rate_pct + bucket.shift_bps / Decimal(100),
            )
            for bucket in payload.buckets
        ]
    )


@router.get(
    "",
    response_model=list[ScenarioSummary],
    summary="Список пользовательских сценариев",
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
                latest.c.curve_date,
                latest.c.created_at,
            ).order_by(latest.c.created_at.desc(), latest.c.scenario_id)
        )
        .mappings()
        .all()
    )


@router.get(
    "/{scenario_id}/versions",
    response_model=list[ScenarioRevision],
    summary="Версии сценария",
)
def list_versions(scenario_id: UUID, session: Database):
    versions = session.scalars(
        select(UserScenarioVersion)
        .where(UserScenarioVersion.scenario_id == scenario_id)
        .order_by(UserScenarioVersion.version.desc())
    ).all()
    if not versions:
        raise HTTPException(404, "Сценарий не найден")
    return versions


@router.get(
    "/{scenario_id}/versions/{version}/curve",
    response_model=CalculationResponse,
    summary="Рассчитать кривую сохранённой версии",
)
def saved_curve(
    scenario_id: UUID, version: Annotated[int, Path(gt=0)], session: Database
):
    row = session.get(UserScenarioVersion, (scenario_id, version))
    if row is None:
        raise HTTPException(404, "Версия сценария не найдена")
    return calculate(CalculationRequest(buckets=row.buckets))


def save_revision(
    payload: ScenarioInput, scenario_id: UUID, version: int, session: Session
):
    row = UserScenarioVersion(
        scenario_id=scenario_id,
        version=version,
        name=payload.name,
        curve_date=payload.curve_date,
        buckets=[bucket.model_dump(mode="json") for bucket in payload.buckets],
    )
    session.add(row)
    session.flush()
    result = ScenarioRevision.model_validate(row)
    session.commit()
    return result


@router.post(
    "",
    response_model=ScenarioRevision,
    status_code=201,
    summary="Сохранить новый сценарий",
)
def create_scenario(payload: ScenarioInput, session: Database):
    return save_revision(payload, uuid4(), 1, session)


@router.put(
    "/{scenario_id}",
    response_model=ScenarioRevision,
    summary="Создать новую версию сценария",
)
def edit_scenario(scenario_id: UUID, payload: ScenarioUpdate, session: Database):
    # All writers lock revision 1 before reading the current revision.
    initial = session.get(UserScenarioVersion, (scenario_id, 1), with_for_update=True)
    if initial is None:
        raise HTTPException(404, "Сценарий не найден")
    latest = session.scalar(
        select(UserScenarioVersion.version)
        .where(UserScenarioVersion.scenario_id == scenario_id)
        .order_by(UserScenarioVersion.version.desc())
        .limit(1)
    )
    if latest != payload.expected_version:
        raise HTTPException(
            409, "Сценарий изменён. Откройте актуальную версию в справочнике"
        )
    return save_revision(payload, scenario_id, payload.expected_version + 1, session)
