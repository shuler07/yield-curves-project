"""Load six calendar months of MOEX weekday curves into PostgreSQL."""

import math
from calendar import monthrange
from collections.abc import Iterator
from datetime import date, datetime
from itertools import groupby

import click
from sqlalchemy.exc import SQLAlchemyError

from src.etl.common import MIN_SOURCE_DATE, DateRange
from src.etl.pipeline import run_pipeline
from src.etl.scheduler import MOSCOW


def six_month_window(end: date) -> DateRange:
    year, month_index = divmod(end.year * 12 + end.month - 1 - 6, 12)
    month = month_index + 1
    start = date(year, month, min(end.day, monthrange(year, month)[1]))
    return DateRange(max(start, MIN_SOURCE_DATE), end)


def weekday_batches(window: DateRange) -> Iterator[DateRange]:
    for is_weekday, days in groupby(window.days(), key=lambda day: day.weekday() < 5):
        if is_weekday:
            batch = list(days)
            yield DateRange(batch[0], batch[-1])


@click.command()
@click.option(
    "--as-of",
    type=click.DateTime(formats=["%Y-%m-%d"]),
    help="Последняя дата периода. По умолчанию текущая дата по Москве.",
)
@click.option(
    "--timeout",
    type=click.FloatRange(min=0, min_open=True),
    default=180,
    show_default=True,
    help="Бюджет скачивания одного диапазона, в секундах.",
)
@click.option("--dry-run", is_flag=True, help="Показать диапазоны для загрузки.")
def main(as_of: datetime | None, timeout: float, dry_run: bool) -> None:
    """Загрузить кривые за будни последних шести календарных месяцев."""
    today = datetime.now(MOSCOW).date()
    end = today if as_of is None else as_of.date()
    if not MIN_SOURCE_DATE <= end <= today:
        raise click.BadParameter(
            f"Выберите дату с {MIN_SOURCE_DATE} по {today}", param_hint="--as-of"
        )
    if not math.isfinite(timeout):
        raise click.BadParameter("Укажите конечный таймаут", param_hint="--timeout")

    window = six_month_window(end)
    batches = list(weekday_batches(window))
    weekdays = sum((batch.end - batch.start).days + 1 for batch in batches)
    click.echo(
        f"Период {window.start} — {window.end}. Будней: {weekdays}, выгрузок: {len(batches)}."
    )
    if dry_run:
        for batch in batches:
            click.echo(f"{batch.start} — {batch.end}")
        return

    saved = 0
    failures = 0
    missing = []
    for number, batch in enumerate(batches, start=1):
        click.echo(f"[{number}/{len(batches)}] {batch.start} — {batch.end}")
        try:
            result = run_pipeline(batch, run_type="manual", timeout=timeout)
        except SQLAlchemyError as exc:
            raise click.ClickException(
                "Не удалось записать журнал ETL. Проверьте PostgreSQL и миграции Alembic."
            ) from exc
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc

        saved += len(result.saved_dates)
        missing.extend(result.missing_dates)
        if result.status in {"failed", "partial_success"}:
            failures += 1
        click.echo(
            f"{result.status}, сохранено дат: {len(result.saved_dates)}, запуск: {result.run_id}"
        )
        for day, message in result.errors.items():
            click.echo(f"Ошибка [{day}]: {message}", err=True)

    click.echo(f"Сохранено дат: {saved} из {weekdays}. Выгрузок с ошибками: {failures}.")
    if missing:
        click.echo("Даты без котировок: " + ", ".join(map(str, missing)))
    if failures or not saved:
        raise click.exceptions.Exit(1)


if __name__ == "__main__":
    main()
