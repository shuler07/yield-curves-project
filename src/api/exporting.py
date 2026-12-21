import csv
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal, localcontext
from io import BytesIO, StringIO
from typing import TYPE_CHECKING, Literal

from fastapi import Response
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from src.api.schemas import ProcessedPoint, RawPoint
from src.etl.common import DateRange

if TYPE_CHECKING:
    from src.api.scenarios import Curve

ExportFormat = Literal["csv", "xlsx"]
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
BASE_HEADERS = ("curve_date", "quote_time", "tenor_years", "yield_rate_pct")
PROCESSED_HEADERS = (
    "scenario",
    "scenario_version",
    "discount_factor",
    "is_interpolated",
    "is_extrapolated",
)
ExcelValue = date | time | Decimal | str | int | None


@dataclass(frozen=True)
class ExportSnapshot:
    day: date
    quote_time: time
    curve: str
    points: Sequence[RawPoint]
    scenario_version: str | None = None


def _export_rows(
    snapshots: Sequence[ExportSnapshot], *, with_scenarios: bool
) -> Iterable[tuple[ExcelValue, ...]]:
    for snapshot in snapshots:
        for point in snapshot.points:
            # Shift the decimal point without rounding long source rates.
            with localcontext() as context:
                context.prec = max(context.prec, len(point.yield_rate.as_tuple().digits))
                rate_pct = point.yield_rate.scaleb(2)
            row = (snapshot.day, snapshot.quote_time, point.tenor, rate_pct)
            if isinstance(point, ProcessedPoint):
                yield row + (
                    snapshot.curve,
                    snapshot.scenario_version,
                    point.discount_factor,
                    "yes" if point.is_interpolated else "no",
                    "yes" if point.is_extrapolated else "no",
                )
            elif with_scenarios:
                yield row + ("raw", None, None, None, None)
            else:
                yield row


def _xlsx(
    headers, rows, *, row_count: int,
    formats=("yyyy-mm-dd", "hh:mm:ss", "0.000000", "0.00######"),
) -> bytes:
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Curve")
    sheet.sheet_view.showGridLines = False
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{row_count + 1}"

    font = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="203754")
    centered = Alignment(horizontal="center")
    widths = (15, 14, 16, 20, 18, 30, 23, 20, 20)
    heading = []
    for index, header in enumerate(headers, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = max(
            len(header) + 2, widths[index - 1] if index <= len(widths) else 22
        )
        cell = WriteOnlyCell(sheet, value=header)
        cell.font = font
        cell.fill = fill
        cell.alignment = centered
        heading.append(cell)
    sheet.append(heading)

    left_aligned = Alignment(horizontal="left", indent=1)
    for row in rows:
        cells = []
        for value, number_format in zip(row[:len(formats)], formats, strict=True):
            cell = WriteOnlyCell(sheet, value=value)
            cell.number_format = number_format
            cells.append(cell)
        for value in row[len(formats):]:
            if isinstance(value, str):
                cell = WriteOnlyCell(sheet, value=value)
                cell.data_type = "s"
                cell.alignment = left_aligned
                cells.append(cell)
            else:
                cells.append(value)
        sheet.append(cells)

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def curve_download(
    dates: DateRange,
    selected: Sequence[str],
    snapshots: Sequence[ExportSnapshot],
    file_format: ExportFormat,
) -> Response:
    with_scenarios = any(curve != "raw" for curve in selected)
    headers = BASE_HEADERS + PROCESSED_HEADERS if with_scenarios else BASE_HEADERS
    rows = _export_rows(snapshots, with_scenarios=with_scenarios)

    if file_format == "csv":
        output = StringIO(newline="")
        writer = csv.writer(output, delimiter=";")
        writer.writerow(headers)
        writer.writerows(
            [format(value, "f") if isinstance(value, Decimal) else value for value in row]
            for row in rows
        )
        content = output.getvalue().encode("utf-8-sig")
        media_type = "text/csv"
    else:
        content = _xlsx(headers, rows, row_count=sum(len(snap.points) for snap in snapshots))
        media_type = XLSX_MEDIA_TYPE

    period = str(dates.start)
    if dates.end != dates.start:
        period += f"_{dates.end}"
    filename = f"curve-{period}-{selected[0]}" if len(selected) == 1 else f"curves-{period}"
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}.{file_format}"'},
    )


CUSTOM_HEADERS = (
    "curve_date", "quote_time", "scenario_id", "scenario_name", "scenario_version",
    "methodology_version", "bucket_index", "lower_years", "upper_years",
    "absolute_rate_pct", "shock_bps", "stressed_rate_pct", "discount_factor",
)


def _custom_rows(curves: Sequence["Curve"], file_format: ExportFormat):
    for curve in curves:
        name = curve.scenario_name
        if file_format == "csv" and name.lstrip()[:1] in ("=", "+", "-", "@"):
            name = "'" + name
        prefix = (
            curve.curve_date, curve.quote_time, str(curve.scenario_id), name,
            curve.version, curve.methodology_version,
        )
        for point in curve.points:
            yield prefix + (
                point.bucket_index, point.lower_years, point.upper_years,
                point.absolute_rate_pct, point.shock_bps, point.stressed_rate_pct,
                # Excel only retains 15 significant digits in numeric cells.
                format(point.discount_factor, "f"),
            )


def custom_curve_download(
    date_from: date, date_to: date, curves: Sequence["Curve"], file_format: ExportFormat,
) -> Response:
    rows = _custom_rows(curves, file_format)
    if file_format == "csv":
        output = StringIO(newline="")
        writer = csv.writer(output, delimiter=";")
        writer.writerow(CUSTOM_HEADERS)
        writer.writerows(
            [format(value, "f") if isinstance(value, Decimal) else value for value in row]
            for row in rows
        )
        content = output.getvalue().encode("utf-8-sig")
        media_type = "text/csv"
    else:
        content = _xlsx(
            CUSTOM_HEADERS, rows, formats=("yyyy-mm-dd", "hh:mm:ss"),
            row_count=sum(len(curve.points) for curve in curves),
        )
        media_type = XLSX_MEDIA_TYPE
    filename = f"custom-curves-{date_from}_{date_to}.{file_format}"
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
    })
