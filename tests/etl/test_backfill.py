from datetime import date
from uuid import uuid4

from click.testing import CliRunner

from src.etl import backfill
from src.etl.common import DateRange
from src.etl.pipeline import RunResult


def test_window_covers_calendar_months_and_batches_only_weekdays():
    window = backfill.six_month_window(date(2024, 8, 31))
    assert window == DateRange(date(2024, 2, 29), date(2024, 8, 31))
    batches = list(backfill.weekday_batches(window))
    assert batches[0] == DateRange(date(2024, 2, 29), date(2024, 3, 1))
    assert batches[-1].end == date(2024, 8, 30)
    assert [day for batch in batches for day in batch.days()] == [
        day for day in window.days() if day.weekday() < 5
    ]


def test_dry_run_does_not_invoke_etl(monkeypatch):
    def unexpected_run(*args, **kwargs):
        raise AssertionError("Dry run contacted the ETL")

    monkeypatch.setattr(backfill, "run_pipeline", unexpected_run)
    result = CliRunner().invoke(backfill.main, ["--as-of", "2024-08-31", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "2024-02-29 — 2024-03-01" in result.output
    assert "2024-08-26 — 2024-08-30" in result.output


def test_backfill_continues_after_errors_and_lists_missing_quotes(monkeypatch):
    attempted = []

    def run(batch, *, run_type, timeout):
        assert run_type == "manual" and timeout == 300
        attempted.append(batch)
        match len(attempted):
            case 1:
                return RunResult(uuid4(), status="failed", errors={"source": "timeout"})
            case 2:
                return RunResult(uuid4(), status="no_data", missing_dates=list(batch.days()))
            case _:
                return RunResult(uuid4(), status="success", saved_dates=list(batch.days()))

    monkeypatch.setattr(backfill, "run_pipeline", run)
    result = CliRunner().invoke(backfill.main, ["--as-of", "2024-08-31", "--timeout", "300"])
    assert result.exit_code == 1
    assert attempted[-1].end == date(2024, 8, 30)
    assert "Выгрузок с ошибками: 1" in result.output
    assert "Даты без котировок: 2024-03-04" in result.output
