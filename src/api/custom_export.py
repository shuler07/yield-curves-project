from datetime import date
from decimal import Decimal
from io import BytesIO, StringIO
import csv

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.custom_storage import CustomCurveResult, CustomScenario, CustomScenarioVersion
from src.db.session import get_db

export_router = APIRouter(prefix="/custom", tags=["custom-curves"])


@export_router.get("/scenarios/{scenario_id}/export")
def export_custom_curve(scenario_id: str, date_from: date, date_to: date,
                        file_format: str = Query("csv", pattern="^(csv|xlsx)$"),
                        session: Session = Depends(get_db)):
    if date_from > date_to:
        raise HTTPException(422, "Начало периода не может быть позже конца")
    scenario = session.get(CustomScenario, scenario_id)
    if scenario is None:
        raise HTTPException(404, "Пользовательский сценарий не найден")
    statement = select(CustomCurveResult).join(
        CustomScenarioVersion, CustomScenarioVersion.id == CustomCurveResult.version_id
    ).where(CustomScenarioVersion.scenario_id == scenario.id,
            CustomCurveResult.curve_date >= date_from,
            CustomCurveResult.curve_date <= date_to).order_by(
                CustomCurveResult.curve_date, CustomCurveResult.quote_time,
                CustomCurveResult.version_id, CustomCurveResult.bucket_index)
    rows = session.scalars(statement).all()
    if not rows:
        raise HTTPException(404, "Нет сохранённых расчётов за выбранный период")
    header = ["scenario_id", "scenario_name", "scenario_version", "curve_date", "quote_time",
              "bucket_index", "lower_years", "upper_years", "absolute_rate", "shock_bps",
              "stressed_yield", "discount_factor"]
    versions = {row.version_id: session.get(CustomScenarioVersion, row.version_id).version for row in rows}
    data = []
    for row in rows:
        data.append([str(scenario.id), scenario.name, versions[row.version_id], str(row.curve_date),
                     str(row.quote_time), row.bucket_index, str(row.lower_years), str(row.upper_years),
                     str(row.absolute_rate), str(row.shock * Decimal(10000)), str(row.stressed_yield),
                     str(row.discount_factor)])
    if file_format == "csv":
        output = StringIO(newline="")
        writer = csv.writer(output, delimiter=";", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(data)
        content = output.getvalue().encode("utf-8-sig")
        media = "text/csv"
        filename = f"custom-curves-{date_from}-{date_to}.csv"
    else:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Custom Curves"
        sheet.append(header)
        for row in data:
            sheet.append(row)
        output = BytesIO()
        workbook.save(output)
        content = output.getvalue()
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = f"custom-curves-{date_from}-{date_to}.xlsx"
    return Response(content, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
