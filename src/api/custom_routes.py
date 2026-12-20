from datetime import date, time
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.db.custom_models import CustomCurveResult, CustomScenario, CustomScenarioBucket, CustomScenarioVersion
from src.db.session import get_db
from src.etl.common import DataValidationError
from src.etl.custom_calculations import CustomBucket, CustomScenario as CalculationScenario, calculate_custom_curve

custom_router = APIRouter(prefix="/custom", tags=["custom-curves"])


class BucketInput(BaseModel):
    lower_years: Decimal = Field(ge=0, le=100)
    upper_years: Decimal = Field(gt=0, le=100)
    absolute_rate_pct: Decimal = Field(ge=-99, le=100)
    shock_bps: Decimal = Field(default=Decimal(0), ge=-10000, le=10000)


class ScenarioInput(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    buckets: list[BucketInput] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_contiguous(self):
        ordered = sorted(self.buckets, key=lambda item: item.lower_years)
        if ordered[0].lower_years != 0:
            raise ValueError("Первый бакет должен начинаться с нуля лет")
        previous = Decimal(0)
        for bucket in ordered:
            if bucket.lower_years != previous:
                raise ValueError("Границы бакетов должны образовывать непрерывную сетку")
            if bucket.upper_years <= bucket.lower_years:
                raise ValueError("Верхняя граница должна быть больше нижней")
            previous = bucket.upper_years
        return self


class ScenarioResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    description: str | None
    is_active: bool
    version: str
    buckets: list[BucketInput]


class CalculateInput(BaseModel):
    curve_date: date
    quote_time: time = time(0)


class CustomPointResponse(BaseModel):
    bucket_index: int
    lower_years: Decimal
    upper_years: Decimal
    absolute_rate: Decimal
    shock: Decimal
    stressed_yield: Decimal
    discount_factor: Decimal


class CalculateResponse(BaseModel):
    scenario_id: UUID
    scenario_name: str
    version: str
    curve_date: date
    quote_time: time
    points: list[CustomPointResponse]


def _calculation(scenario_name: str, input_buckets: list[BucketInput]) -> CalculationScenario:
    buckets = tuple(CustomBucket(item.lower_years, item.upper_years,
                                 item.absolute_rate_pct, item.shock_bps)
                    for item in sorted(input_buckets, key=lambda item: item.lower_years))
    return CalculationScenario(scenario_name, buckets)


def _save_version(session: Session, scenario: CustomScenario, payload: ScenarioInput,
                  calculation: CalculationScenario) -> CustomScenarioVersion:
    version = CustomScenarioVersion(scenario_id=scenario.id, version=calculation.version,
                                    parameters=calculation.payload())
    session.add(version)
    session.flush()
    for index, bucket in enumerate(calculation.buckets):
        session.add(CustomScenarioBucket(version_id=version.id, bucket_index=index,
                                         lower_years=bucket.lower_years,
                                         upper_years=bucket.upper_years,
                                         absolute_rate_pct=bucket.absolute_rate_pct,
                                         shock_bps=bucket.shock_bps))
    return version


def _serialize(session: Session, scenario: CustomScenario) -> ScenarioResponse:
    version = session.scalar(select(CustomScenarioVersion).where(
        CustomScenarioVersion.scenario_id == scenario.id
    ).order_by(CustomScenarioVersion.created_at.desc(), CustomScenarioVersion.id.desc()))
    if version is None:
        raise HTTPException(404, "У сценария нет сохранённых версий")
    buckets = [BucketInput(lower_years=row.lower_years, upper_years=row.upper_years,
                           absolute_rate_pct=row.absolute_rate_pct, shock_bps=row.shock_bps)
               for row in session.scalars(select(CustomScenarioBucket).where(
                   CustomScenarioBucket.version_id == version.id
               ).order_by(CustomScenarioBucket.bucket_index))]
    return ScenarioResponse(id=scenario.id, name=scenario.name, description=scenario.description,
                           is_active=scenario.is_active, version=version.version, buckets=buckets)


@custom_router.post("/scenarios", response_model=ScenarioResponse, status_code=201)
def create_scenario(payload: ScenarioInput, session: Session = __import__("fastapi").Depends(get_db)):
    try:
        calculation = _calculation(payload.name, payload.buckets)
    except DataValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    existing = session.scalar(select(CustomScenario).where(CustomScenario.name == calculation.name))
    if existing is not None:
        raise HTTPException(409, "Сценарий с таким именем уже существует")
    scenario = CustomScenario(name=calculation.name, description=payload.description)
    session.add(scenario)
    session.flush()
    _save_version(session, scenario, payload, calculation)
    session.commit()
    session.refresh(scenario)
    return _serialize(session, scenario)


@custom_router.get("/scenarios", response_model=list[ScenarioResponse])
def list_scenarios(session: Session = __import__("fastapi").Depends(get_db)):
    scenarios = session.scalars(select(CustomScenario).order_by(CustomScenario.created_at, CustomScenario.name)).all()
    return [_serialize(session, scenario) for scenario in scenarios]


@custom_router.get("/scenarios/{scenario_id}", response_model=ScenarioResponse)
def get_scenario(scenario_id: UUID, session: Session = __import__("fastapi").Depends(get_db)):
    scenario = session.get(CustomScenario, scenario_id)
    if scenario is None:
        raise HTTPException(404, "Пользовательский сценарий не найден")
    return _serialize(session, scenario)


@custom_router.put("/scenarios/{scenario_id}", response_model=ScenarioResponse)
def edit_scenario(scenario_id: UUID, payload: ScenarioInput,
                  session: Session = __import__("fastapi").Depends(get_db)):
    scenario = session.get(CustomScenario, scenario_id)
    if scenario is None:
        raise HTTPException(404, "Пользовательский сценарий не найден")
    try:
        calculation = _calculation(payload.name, payload.buckets)
    except DataValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    scenario.name = calculation.name
    scenario.description = payload.description
    _save_version(session, scenario, payload, calculation)
    session.commit()
    session.refresh(scenario)
    return _serialize(session, scenario)


@custom_router.post("/scenarios/{scenario_id}/calculate", response_model=CalculateResponse)
def calculate_scenario(scenario_id: UUID, payload: CalculateInput,
                       session: Session = __import__("fastapi").Depends(get_db)):
    scenario = session.get(CustomScenario, scenario_id)
    if scenario is None:
        raise HTTPException(404, "Пользовательский сценарий не найден")
    version = session.scalar(select(CustomScenarioVersion).where(
        CustomScenarioVersion.scenario_id == scenario.id
    ).order_by(CustomScenarioVersion.created_at.desc(), CustomScenarioVersion.id.desc()))
    if version is None:
        raise HTTPException(404, "У сценария нет сохранённых версий")
    rows = session.scalars(select(CustomScenarioBucket).where(
        CustomScenarioBucket.version_id == version.id
    ).order_by(CustomScenarioBucket.bucket_index)).all()
    calculation = _calculation(scenario.name, [BucketInput(lower_years=row.lower_years,
                                                          upper_years=row.upper_years,
                                                          absolute_rate_pct=row.absolute_rate_pct,
                                                          shock_bps=row.shock_bps)
                                                for row in rows])
    try:
        result = calculate_custom_curve(calculation)
    except DataValidationError as exc:
        raise HTTPException(422, str(exc)) from exc
    session.execute(delete(CustomCurveResult).where(
        CustomCurveResult.curve_date == payload.curve_date,
        CustomCurveResult.quote_time == payload.quote_time,
        CustomCurveResult.version_id == version.id,
    ))
    points = []
    for point in result.points:
        session.add(CustomCurveResult(curve_date=payload.curve_date, quote_time=payload.quote_time,
                                      version_id=version.id, bucket_index=point.bucket_index,
                                      lower_years=point.lower_years, upper_years=point.upper_years,
                                      absolute_rate=point.absolute_rate, shock=point.shock,
                                      stressed_yield=point.stressed_yield,
                                      discount_factor=point.discount_factor))
        points.append(CustomPointResponse(bucket_index=point.bucket_index,
                                          lower_years=point.lower_years,
                                          upper_years=point.upper_years,
                                          absolute_rate=point.absolute_rate,
                                          shock=point.shock,
                                          stressed_yield=point.stressed_yield,
                                          discount_factor=point.discount_factor))
    session.commit()
    return CalculateResponse(scenario_id=scenario.id, scenario_name=scenario.name,
                             version=version.version, curve_date=payload.curve_date,
                             quote_time=payload.quote_time, points=points)


@custom_router.get("/scenarios/{scenario_id}/curves", response_model=list[CalculateResponse])
def get_custom_curves(scenario_id: UUID, session: Session = __import__("fastapi").Depends(get_db),
                     date_from: date | None = None, date_to: date | None = None):
    scenario = session.get(CustomScenario, scenario_id)
    if scenario is None:
        raise HTTPException(404, "Пользовательский сценарий не найден")
    statement = select(CustomCurveResult).where(CustomCurveResult.version_id.in_(
        select(CustomScenarioVersion.id).where(CustomScenarioVersion.scenario_id == scenario.id)
    ))
    if date_from is not None:
        statement = statement.where(CustomCurveResult.curve_date >= date_from)
    if date_to is not None:
        statement = statement.where(CustomCurveResult.curve_date <= date_to)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "Начало периода не может быть позже конца")
    rows = session.scalars(statement.order_by(CustomCurveResult.curve_date, CustomCurveResult.quote_time,
                                               CustomCurveResult.version_id, CustomCurveResult.bucket_index)).all()
    grouped: dict[tuple[date, time, UUID], list[CustomCurveResult]] = {}
    for row in rows:
        grouped.setdefault((row.curve_date, row.quote_time, row.version_id), []).append(row)
    output = []
    for (day, quote, version_id), points in grouped.items():
        version = session.get(CustomScenarioVersion, version_id)
        output.append(CalculateResponse(scenario_id=scenario.id, scenario_name=scenario.name,
                                        version=version.version, curve_date=day, quote_time=quote,
                                        points=[CustomPointResponse(bucket_index=row.bucket_index,
                                                                   lower_years=row.lower_years,
                                                                   upper_years=row.upper_years,
                                                                   absolute_rate=row.absolute_rate,
                                                                   shock=row.shock,
                                                                   stressed_yield=row.stressed_yield,
                                                                   discount_factor=row.discount_factor)
                                                for row in points]))
    return output
