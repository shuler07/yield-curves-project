import csv
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, time
from decimal import Decimal
from io import BytesIO, StringIO
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import sessionmaker

from src.api import loading
from src.api.main import create_app
from src.api.settings import Settings
from src.db.models import EtlRun, ProcessedCurvePoint, RawCurvePoint
from src.db.session import get_db
from src.etl import pipeline
from src.etl.calculations import SCENARIOS, ScenarioParameters
from src.etl.common import SOURCE_TERMS, DateRange, write_manifest
from src.etl.merge import merge_run

DAY = date(2026, 10, 30)


@pytest.fixture
def api(migrated_db, tmp_path, monkeypatch):
    engine, _ = migrated_db
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    calls = []
    control = {"empty": set(), "sparse": False, "error": None, "wait": None}

    def collect(dates, run_dir, timeout):
        calls.append(dates)
        if control["wait"]:
            control["wait"]()
        if control["error"]:
            raise control["error"]
        folder = tmp_path / uuid4().hex
        folder.mkdir()
        path = folder / "curve.csv"
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter=";")
            writer.writerow(
                ["tradedate", "tradetime", *(f"period_{t}" for t in SOURCE_TERMS)]
            )
            for day in dates.days():
                if day not in control["empty"]:
                    rates = ["10"] + ["NA"] * 11 if control["sparse"] else ["10"] * 12
                    writer.writerow([day.strftime("%d.%m.%Y"), "18:00:00", *rates])
        write_manifest(folder, dates, [path])
        return merge_run(folder)

    monkeypatch.setattr(pipeline, "collect_curves", collect)
    app = create_app(Settings(scheduler_enabled=False, timeout_seconds=3))

    def database():
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = database
    try:
        with TestClient(app) as http:
            yield http, factory, calls, control, app
    finally:
        with engine.begin() as connection:
            assert connection.scalar(text("SELECT current_schema()")).startswith(
                "test_db_"
            )
            connection.execute(
                text(
                    "TRUNCATE processed_curve_points, raw_curve_points, stress_shocks, etl_runs"
                )
            )


@pytest.mark.parametrize("path", ["raw", "processed"])
def test_missing_date_is_loaded_calculated_and_then_served_without_refetch(api, path):
    http, factory, calls, _, _ = api
    result = http.get(f"/curves/{path}", params={"date": str(DAY)})
    assert result.status_code == 200, result.text
    assert result.json()["missing_dates"] == []
    assert len(result.json()["snapshots"]) == 1
    assert calls == [DateRange(DAY, DAY)]
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(RawCurvePoint)) == 12
        assert (
            session.scalar(select(func.count()).select_from(ProcessedCurvePoint)) == 133
        )
        run = session.scalar(select(EtlRun))
        assert run.run_type == "manual" and run.status == "success"
    # Loading either endpoint populates both the original and processed data.
    for endpoint in ("raw", "processed"):
        result = http.get(f"/curves/{endpoint}", params={"date": str(DAY)})
        assert result.status_code == 200 and result.json()["missing_dates"] == []
    assert len(calls) == 1


def test_only_missing_contiguous_ranges_are_fetched(api):
    http, _, calls, _, _ = api
    assert http.get("/curves/raw", params={"date": "2026-10-29"}).status_code == 200
    result = http.get(
        "/curves/processed", params={"date_from": "2026-10-27", "date_to": "2026-10-31"}
    )
    assert result.status_code == 200 and len(result.json()["snapshots"]) == 5
    assert calls[1:] == [
        DateRange(date(2026, 10, 27), date(2026, 10, 28)),
        DateRange(DAY, date(2026, 10, 31)),
    ]


def test_read_only_dashboard_query_and_manual_run(api):
    http, factory, calls, _, _ = api
    params = {"date": str(DAY), "load_missing": "false"}
    response = http.get("/curves/processed", params=params)
    assert response.status_code == 200
    assert response.json()["snapshots"] == []
    assert response.json()["missing_dates"] == [str(DAY)] and calls == []

    result = http.post("/etl/runs", json={"curve_date": str(DAY)})
    assert result.status_code == 200, result.text
    with factory() as session:
        run = session.scalar(select(EtlRun))
        assert run.run_type == "manual"
        assert result.json() == {
            "curve_date": str(DAY),
            "etl_run_id": str(run.id),
            "status": "success",
            "snapshot_count": 1,
            "rows_saved": 145,
        }
    response = http.get("/curves/processed", params=params)
    assert len(response.json()["snapshots"][0]["curves"]) == 7
    assert calls == [DateRange(DAY, DAY)]


@pytest.mark.parametrize("status", ["no_data", "failed"])
def test_manual_run_reports_terminal_outcome(api, status):
    http, _, calls, control, _ = api
    if status == "no_data":
        control["empty"].add(DAY)
    else:
        control["error"] = TimeoutError("private source diagnostic")
    result = http.post("/etl/runs", json={"curve_date": str(DAY)})
    assert result.status_code == 200
    assert result.json()["status"] == status
    assert result.json()["snapshot_count"] == 0
    assert "private source diagnostic" not in result.text
    assert calls == [DateRange(DAY, DAY)]


def test_raw_data_can_be_read_without_loading_missing_dates(api):
    http, _, calls, _, _ = api
    assert http.post("/etl/runs", json={"curve_date": str(DAY)}).json()["status"] == "success"
    response = http.get(
        "/curves/raw",
        params={"date_from": "2026-10-29", "date_to": str(DAY), "load_missing": "false"},
    )
    assert response.status_code == 200
    assert response.json()["missing_dates"] == ["2026-10-29"]
    assert len(response.json()["snapshots"][0]["points"]) == 12
    assert calls == [DateRange(DAY, DAY)]


@pytest.mark.parametrize("day", ["2013-12-31", "9999-12-31", "2026-02-30"])
def test_manual_run_rejects_dates_outside_archive(api, day):
    http, _, calls, _, _ = api
    assert http.post("/etl/runs", json={"curve_date": day}).status_code == 422
    assert calls == []


def test_processed_curve_downloads_use_the_selected_scenario(api):
    http, _, calls, _, _ = api
    assert http.post("/etl/runs", json={"curve_date": str(DAY)}).json()["status"] == "success"
    for curve, expected_rate in (("Baseline", "10"), ("Parallel_Up", "14")):
        params = {"date": str(DAY), "curve": curve}
        csv_response = http.get("/curves/export", params={**params, "format": "csv"})
        assert csv_response.status_code == 200
        assert csv_response.headers["content-type"].startswith("text/csv")
        assert csv_response.headers["content-disposition"] == (
            f'attachment; filename="curve-{DAY}-{curve}.csv"'
        )
        rows = list(csv.DictReader(
            StringIO(csv_response.content.decode("utf-8-sig")), delimiter=";"
        ))
        assert len(rows) == 19 and {row["scenario"] for row in rows} == {curve}
        assert Decimal(rows[0]["yield_rate_pct"]) == Decimal(expected_rate)
        assert rows[0]["is_interpolated"] == "no"
        assert rows[0]["is_extrapolated"] == "yes"
        assert rows[0]["scenario_version"] == (
            "" if curve == "Baseline" else ScenarioParameters().version
        )

        xlsx_response = http.get("/curves/export", params={**params, "format": "xlsx"})
        assert xlsx_response.status_code == 200
        assert xlsx_response.headers["content-type"].endswith("spreadsheetml.sheet")
        workbook = load_workbook(BytesIO(xlsx_response.content))
        sheet = workbook["Curve"]
        assert sheet.max_row == 20
        assert sheet["A2"].value == datetime.combine(DAY, time())
        assert sheet["B2"].value == time(18)
        assert sheet["C2"].value == pytest.approx(0.002740)
        assert sheet["D2"].value == int(expected_rate)
        assert sheet["E2"].value == curve
        assert sheet["H2"].value == "no"
        assert sheet["I2"].value == "yes"
    assert calls == [DateRange(DAY, DAY)]


def test_raw_download_remains_available_when_calculation_fails(api):
    http, _, calls, control, _ = api
    control["sparse"] = True
    assert http.post("/etl/runs", json={"curve_date": str(DAY)}).json()["status"] == "failed"

    params = {"date": str(DAY)}
    raw = http.get("/curves/export", params={**params, "curve": "raw", "format": "csv"})
    assert raw.status_code == 200
    rows = list(csv.DictReader(StringIO(raw.content.decode("utf-8-sig")), delimiter=";"))
    assert len(rows) == 1
    assert set(rows[0]) == {"curve_date", "quote_time", "tenor_years", "yield_rate_pct"}
    assert Decimal(rows[0]["tenor_years"]) == Decimal("0.25")
    assert Decimal(rows[0]["yield_rate_pct"]) == Decimal(10)

    workbook = load_workbook(BytesIO(http.get(
        "/curves/export", params={**params, "curve": "raw", "format": "xlsx"}
    ).content))
    assert workbook["Curve"].dimensions == "A1:D2"
    assert workbook["Curve"]["D2"].value == 10
    assert http.get("/curves/export", params=params).status_code == 404
    assert http.get("/curves/export", params={**params, "curve": "unknown"}).status_code == 422
    assert http.get("/curves/export", params={**params, "format": "pdf"}).status_code == 422
    assert http.get("/curves/export", params={**params, "date": "2026-10-29", "curve": "raw"}).status_code == 404
    assert calls == [DateRange(DAY, DAY)]


def test_export_period_can_combine_all_curves_in_one_file(api):
    http, _, calls, _, _ = api
    start = date(2026, 10, 29)
    for day in (start, DAY):
        assert http.post("/etl/runs", json={"curve_date": str(day)}).json()["status"] == "success"

    bounds = {"date_from": str(start), "date_to": str(DAY)}
    coverage = http.get("/curves/availability", params=bounds)
    assert coverage.json() == {
        "raw_dates": [str(start), str(DAY)],
        "processed_dates": [str(start), str(DAY)],
    }
    selected = ["raw", "Baseline", *SCENARIOS]
    params = {**bounds, "curve": selected}
    csv_file = http.get("/curves/export", params={**params, "format": "csv"})
    assert csv_file.status_code == 200
    assert 'filename="curves-2026-10-29_2026-10-30.csv"' in csv_file.headers["content-disposition"]
    rows = list(csv.DictReader(StringIO(csv_file.content.decode("utf-8-sig")), delimiter=";"))
    assert len(rows) == 290
    for day in (start, DAY):
        day_rows = [row for row in rows if row["curve_date"] == str(day)]
        assert {row["scenario"] for row in day_rows} == set(selected)
        raw_rows = [row for row in day_rows if row["scenario"] == "raw"]
        assert len(raw_rows) == 12
        assert all(row["discount_factor"] == row["is_extrapolated"] == "" for row in raw_rows)

    excel_file = http.get("/curves/export", params={**params, "format": "xlsx"})
    assert excel_file.status_code == 200
    sheet = load_workbook(BytesIO(excel_file.content))["Curve"]
    assert sheet.dimensions == "A1:I291"
    assert sheet["E2"].value == "raw"
    assert sheet["I2"].value is None
    assert sheet["E14"].value == "Baseline" and sheet["I14"].value == "yes"
    assert calls == [DateRange(start, start), DateRange(DAY, DAY)]


def test_period_with_a_gap_is_not_exported(api):
    http, _, calls, _, _ = api
    start, end = date(2026, 10, 28), DAY
    for day in (start, end):
        assert http.post("/etl/runs", json={"curve_date": str(day)}).json()["status"] == "success"
    result = http.get(
        "/curves/export", params={"date_from": str(start), "date_to": str(end), "curve": "Baseline"}
    )
    assert result.status_code == 404
    assert "29.10.2026" in result.json()["detail"]
    assert calls == [DateRange(start, start), DateRange(end, end)]


def test_export_allows_empty_weekends_and_keeps_saved_weekend_quotes(api):
    http, _, calls, _, _ = api
    saturday = date(2026, 10, 31)
    sunday = date(2026, 11, 1)
    monday = date(2026, 11, 2)
    for day in (DAY, monday):
        assert http.post("/etl/runs", json={"curve_date": str(day)}).json()["status"] == "success"

    params = {"date_from": str(DAY), "date_to": str(monday), "curve": ["raw", "Baseline"]}
    result = http.get("/curves/export", params=params)
    assert result.status_code == 200
    rows = list(csv.DictReader(StringIO(result.content.decode("utf-8-sig")), delimiter=";"))
    assert {row["curve_date"] for row in rows} == {str(DAY), str(monday)}

    empty = http.get("/curves/export", params={"date_from": str(saturday), "date_to": str(sunday)})
    assert empty.status_code == 404
    assert empty.json()["detail"] == "Нет данных для выгрузки за выбранный период"

    assert http.post("/etl/runs", json={"curve_date": str(sunday)}).json()["status"] == "success"
    result = http.get("/curves/export", params={**params, "format": "xlsx"})
    assert result.status_code == 200
    rows = list(load_workbook(BytesIO(result.content))["Curve"].values)[1:]
    assert {row[0].date() for row in rows} == {DAY, sunday, monday}
    assert calls == [DateRange(day, day) for day in (DAY, monday, sunday)]


def test_source_without_quotes_returns_missing_dates_and_no_data_audit(api):
    http, factory, _, control, _ = api
    control["empty"].add(DAY)
    result = http.get("/curves/processed", params={"date": str(DAY)})
    assert result.status_code == 200
    assert result.json()["snapshots"] == [] and result.json()["missing_dates"] == [
        str(DAY)
    ]
    with factory() as session:
        run = session.scalar(select(EtlRun))
        assert run.status == "no_data" and run.run_type == "manual"
        assert session.scalar(select(func.count()).select_from(RawCurvePoint)) == 0


def test_source_failure_is_not_silently_reported_as_missing_data(api):
    http, factory, _, control, _ = api
    control["error"] = TimeoutError("private source diagnostic")
    result = http.get("/curves/raw", params={"date": str(DAY)})
    assert result.status_code == 502 and "private source diagnostic" not in result.text
    with factory() as session:
        run = session.scalar(select(EtlRun))
        assert run.status == "failed" and "private source diagnostic" in run.error
        assert result.json()["detail"]["runs"][0]["etl_run_id"] == str(run.id)
    control["error"] = None
    assert http.get("/curves/raw", params={"date": str(DAY)}).status_code == 200


def test_raw_observations_are_returned_even_if_there_are_too_few_to_calculate(api):
    http, factory, _, control, _ = api
    control["sparse"] = True
    result = http.get("/curves/raw", params={"date": str(DAY)})
    assert (
        result.status_code == 200 and len(result.json()["snapshots"][0]["points"]) == 1
    )
    result = http.get("/curves/processed", params={"date": str(DAY)})
    assert result.status_code == 502
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(RawCurvePoint)) == 1
        assert (
            session.scalar(select(func.count()).select_from(ProcessedCurvePoint)) == 0
        )


def test_incomplete_processed_date_is_repaired(api):
    http, factory, calls, _, _ = api
    http.get("/curves/processed", params={"date": str(DAY)})
    with factory.begin() as session:
        session.execute(
            delete(ProcessedCurvePoint).where(
                ProcessedCurvePoint.scenario == "Short_Up",
                ProcessedCurvePoint.tenor == 1,
            )
        )
    assert http.get("/curves/availability", params={"date": str(DAY)}).json() == {
        "raw_dates": [str(DAY)],
        "processed_dates": [],
    }
    result = http.get("/curves/processed", params={"date": str(DAY)})
    assert (
        result.status_code == 200 and len(result.json()["snapshots"][0]["curves"]) == 7
    )
    assert len(calls) == 2


def test_known_calibration_is_reused_and_unknown_version_does_not_fetch_source(api):
    http, factory, calls, _, _ = api
    custom = ScenarioParameters(parallel_bps=500)
    pipeline.run_pipeline(
        DateRange(DAY, DAY), parameters=custom, session_factory=factory
    )
    previous = date(2026, 10, 29)
    result = http.get(
        "/curves/processed",
        params={"date": str(previous), "scenario_version": custom.version},
    )
    assert result.status_code == 200
    assert {
        curve["scenario_version"] for curve in result.json()["snapshots"][0]["curves"]
    } == {None, custom.version}
    count = len(calls)
    result = http.get(
        "/curves/processed",
        params={"date": "2026-10-28", "scenario_version": "unknown"},
    )
    assert result.status_code == 404 and len(calls) == count


def test_parallel_requests_recheck_after_lock_instead_of_downloading_twice(
    api, monkeypatch
):
    http, _, calls, control, _ = api
    collecting, second_waiting, release = Event(), Event(), Event()

    def wait():
        collecting.set()
        assert release.wait(3)

    control["wait"] = wait
    original_lock = loading._collector_lock
    attempts = []

    @contextmanager
    def lock(*args):
        attempts.append(1)
        if len(attempts) == 2:
            second_waiting.set()
        with original_lock(*args):
            yield

    monkeypatch.setattr(loading, "_collector_lock", lock)
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(
            http.get, "/curves/processed", params={"date": str(DAY)}
        )
        assert collecting.wait(3)
        second = executor.submit(http.get, "/curves/raw", params={"date": str(DAY)})
        try:
            assert second_waiting.wait(3)
        finally:
            release.set()
        assert (
            first.result(timeout=5).status_code
            == second.result(timeout=5).status_code
            == 200
        )
    assert len(calls) == 1


def test_waiting_for_another_collector_has_a_timeout(api):
    http, factory, calls, _, app = api
    app.state.settings = Settings(scheduler_enabled=False, timeout_seconds=0.02)
    with factory.kw["bind"].connect() as guard:
        guard.execute(text("SELECT pg_advisory_lock(206, 1)"))
        guard.commit()
        try:
            result = http.get("/curves/raw", params={"date": str(DAY)})
            assert result.status_code == 504 and calls == []
            result = http.post("/etl/runs", json={"curve_date": str(DAY)})
            assert result.status_code == 504 and calls == []
        finally:
            guard.execute(text("SELECT pg_advisory_unlock(206, 1)"))
            guard.commit()
