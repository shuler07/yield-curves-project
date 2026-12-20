from datetime import date
from decimal import Decimal
from io import BytesIO, StringIO
import csv
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.custom_storage import CustomCurveResult, CustomScenario, CustomScenarioVersion
from src.db.session import get_db

custom_export_router = APIRouter(prefix="/custom", tags=["custom-curves"])
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _build_export(session: Session, scenario_ids: list[UUID], date_from: date,
                  date_to: date, file_format: str) -> Response:
    if date_from > date_to:
        raise HTTPException(422, "Начало периода не может быть позже конца")
    if not scenario_ids:
        raise HTTPException(422, "Укажите хотя бы один scenario_id")

    unique_ids = list(dict.fromkeys(scenario_ids))
    scenarios = {row.id: row for row in session.scalars(
        select(CustomScenario).where(CustomScenario.id.in_(unique_ids))
    ).all()}
    missing = [str(scenario_id) for scenario_id in unique_ids if scenario_id not in scenarios]
    if missing:
        raise HTTPException(404, f"Пользовательские сценарии не найдены: {', '.join(missing)}")

    rows = session.scalars(
        select(CustomCurveResult)
        .join(CustomScenarioVersion, CustomScenarioVersion.id == CustomCurveResult.version_id)
        .where(CustomScenarioVersion.scenario_id.in_(unique_ids),
               CustomCurveResult.curve_date >= date_from,
               CustomCurveResult.curve_date <= date_to)
        .order_by(CustomCurveResult.curve_date, CustomCurveResult.quote_time,
                  CustomScenarioVersion.scenario_id, CustomCurveResult.version_id,
                  CustomCurveResult.bucket_index)
    ).all()
    if not rows:
        raise HTTPException(404, "Нет сохранённых расчётов за выбранный период")

    headers = ["scenario_id", "scenario_name", "scenario_version", "curve_date", "quote_time",
               "bucket_index", "lower_years", "upper_years", "absolute_rate_pct", "shock_bps",
               "stressed_yield", "discount_factor"]
    data = []
    for row in rows:
        version = session.get(CustomScenarioVersion, row.version_id)
        scenario = scenarios[version.scenario_id]
        data.append([
            str(scenario.id), scenario.name, version.version, str(row.curve_date),
            str(row.quote_time), row.bucket_index, str(row.lower_years), str(row.upper_years),
            str(row.absolute_rate * Decimal(100)), str(row.shock * Decimal(10000)),
            str(row.stressed_yield), str(row.discount_factor),
        ])

    if file_format == "csv":
        output = StringIO(newline="")
        writer = csv.writer(output, delimiter=";", lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(data)
        content = output.getvalue().encode("utf-8-sig")
        media_type = "text/csv"
        filename = f"custom-curves-{date_from}-{date_to}.csv"
    else:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Custom Curves"
        sheet.append(headers)
        for values in data:
            sheet.append(values)
        output = BytesIO()
        workbook.save(output)
        content = output.getvalue()
        media_type = XLSX_MEDIA_TYPE
        filename = f"custom-curves-{date_from}-{date_to}.xlsx"

    return Response(content, media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@custom_export_router.get("/export", summary="Выгрузка нескольких пользовательских кривых")
def export_custom_curves(
    date_from: date,
    date_to: date,
    scenario_id: Annotated[list[UUID] | None, Query()] = None,
    file_format: Annotated[str, Query(alias="format", pattern="^(csv|xlsx)$")] = "csv",
    session: Session = Depends(get_db),
):
    return _build_export(session, list(scenario_id or []), date_from, date_to, file_format)


@custom_export_router.get("/scenarios/{scenario_id}/export", include_in_schema=False)
def export_single_custom_curve(
    scenario_id: UUID,
    date_from: date,
    date_to: date,
    file_format: Annotated[str, Query(alias="format", pattern="^(csv|xlsx)$")] = "csv",
    session: Session = Depends(get_db),
):
    return _build_export(session, [scenario_id], date_from, date_to, file_format)
