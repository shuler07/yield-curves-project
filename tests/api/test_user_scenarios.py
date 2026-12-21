import csv
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO, StringIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy.orm import Session

from src.api.main import create_app
from src.api.settings import Settings
from src.db.models import EtlRun, UserScenario, UserScenarioVersion
from src.db.session import get_db

FIRST = {
    "lower_years": "0",
    "upper_years": "1",
    "absolute_rate_pct": "9.875",
    "shock_bps": "12.5",
}
SECOND = {
    "lower_years": "1",
    "upper_years": "2",
    "absolute_rate_pct": "10",
    "shock_bps": "-50",
}
PATH = "/custom/scenarios"


@pytest.fixture
def api():
    return create_app(Settings(scheduler_enabled=False))


def test_calculate_sorts_touching_buckets_and_applies_signed_shifts(api):
    with TestClient(api) as client:
        response = client.post(f"{PATH}/calculate", json={"buckets": [SECOND, FIRST]})
    assert response.status_code == 200
    result = response.json()["points"]
    assert [Decimal(row["stressed_rate_pct"]) for row in result] == [
        Decimal(10),
        Decimal("9.5"),
    ]
    assert [Decimal(row["tenor_years"]) for row in result] == [Decimal(1), Decimal(2)]
    assert Decimal(result[0]["discount_factor"]) == Decimal(
        "0.90909090909090909090909090909090909091"
    )


@pytest.mark.parametrize(
    "buckets",
    [
        [],
        [FIRST | {"lower_years": "-0.1"}],
        [FIRST | {"lower_years": "0.1"}],
        [FIRST | {"upper_years": "0"}],
        [FIRST, SECOND | {"lower_years": "0.999999"}],
        [FIRST, SECOND | {"lower_years": "1.000001"}],
        [FIRST | {"upper_years": "0.1234567"}],
        [FIRST | {"upper_years": "100.000001"}],
        [FIRST | {"shock_bps": "Infinity"}],
        [FIRST | {"shock_bps": "10000.000001"}],
        [FIRST | {"absolute_rate_pct": "-99.000001"}],
        [FIRST | {"absolute_rate_pct": "-99", "shock_bps": "-100"}],
        [FIRST | {"absolute_rate_pct": "100", "shock_bps": "0.000001"}],
        [FIRST] * 101,
    ],
)
def test_calculate_rejects_invalid_grids_and_parameters(api, buckets):
    with TestClient(api) as client:
        assert (
            client.post(f"{PATH}/calculate", json={"buckets": buckets}).status_code
            == 422
        )


@pytest.fixture
def persisted_api(api, db):
    def database():
        with Session(bind=db) as session:
            yield session

    api.dependency_overrides[get_db] = database
    with TestClient(api) as client:
        yield client


def test_edits_preserve_previous_revision_and_reject_stale_writes(persisted_api):
    client = persisted_api
    draft = {
        "name": "  Первая кривая  ",
        "curve_date": "2026-10-30",
        "buckets": [FIRST],
    }
    response = client.post(PATH, json=draft)
    assert response.status_code == 201
    original = response.json()
    assert original["version"] == 1
    assert original["name"] == "Первая кривая"
    url = f"{PATH}/{original['scenario_id']}"
    update = draft | {
        "name": "Обновление",
        "description": "Описание",
        "expected_version": 1,
        "buckets": [FIRST, SECOND],
    }
    response = client.put(url, json=update)
    assert response.status_code == 200
    assert response.json()["version"] == 2
    assert client.put(url, json=update).status_code == 409
    versions = client.get(f"{url}/versions").json()
    assert [entry["version"] for entry in versions] == [2, 1]
    assert versions[1] == original
    summary = client.get(PATH).json()
    assert len(summary) == 1 and summary[0]["version"] == 2
    assert client.get(url).json() == response.json()
    assert client.put(url, json=update | {"expected_version": 2}).json()["version"] == 2
    curve = client.get(f"{url}/curves", params={"version": 1}).json()[0]
    assert curve["scenario_name"] == original["name"]
    assert curve["methodology_version"] == "custom_buckets_v1"
    assert Decimal(curve["points"][0]["stressed_rate_pct"]) == Decimal(10)


def test_tenor_lookup_uses_right_bucket_and_includes_last_endpoint(persisted_api):
    client = persisted_api
    response = client.post(PATH, json={"name": "Границы", "buckets": [FIRST, SECOND]})
    assert response.status_code == 201
    url = f"{PATH}/{response.json()['scenario_id']}/tenors"
    response = client.get(
        url, params=[("tenor", term) for term in ("0", "0.5", "1", "2")]
    )
    assert response.status_code == 200
    points = response.json()["points"]
    assert [point["bucket_index"] for point in points] == [0, 0, 1, 1]
    assert [Decimal(point["tenor_years"]) for point in points] == [
        0,
        Decimal("0.5"),
        1,
        2,
    ]
    assert Decimal(points[0]["discount_factor"]) == 1
    assert client.get(url, params={"tenor": "2.000001"}).status_code == 422


def test_legacy_grid_can_be_viewed_and_corrected(persisted_api, db):
    with Session(bind=db) as session:
        scenario = UserScenario()
        session.add(scenario)
        session.flush()
        scenario_id = scenario.id
        session.add(UserScenarioVersion(
            scenario_id=scenario_id, version=1, name="Старый сценарий", curve_date=date(2026, 10, 30),
            legacy_grid=True,
            buckets=[{"start_years": "1", "end_years": "2", "rate_pct": "5", "shift_bps": "0"}],
        ))
        session.commit()

    url = f"{PATH}/{scenario_id}"
    old = persisted_api.get(url).json()
    assert old["buckets"][0] == {
        "lower_years": "1", "upper_years": "2", "absolute_rate_pct": "5", "shock_bps": "0",
    }
    assert persisted_api.post(f"{url}/calculate", json={"curve_date": old["curve_date"]}).status_code == 422
    response = persisted_api.put(url, json={
        "name": old["name"], "expected_version": 1, "buckets": [FIRST, SECOND],
    })
    assert response.status_code == 200 and response.json()["version"] == 2
    assert persisted_api.get(f"{url}/versions").json()[1] == old


def test_dated_calculation_is_immutable_and_archive_keeps_history(persisted_api):
    client = persisted_api
    scenario = client.post(
        PATH,
        json={
            "name": "Сценарий",
            "buckets": [FIRST],
            "curve_date": "2026-10-30",
        },
    ).json()
    url = f"{PATH}/{scenario['scenario_id']}"
    day = {"curve_date": "2026-11-02", "quote_time": "18:15:00", "version": 1}
    assert (
        client.post(
            f"{url}/calculate", json=day | {"quote_time": "18:15:00+03:00"}
        ).status_code
        == 422
    )
    response = client.post(f"{url}/calculate", json=day)
    assert response.status_code == 200
    calculated = response.json()
    assert client.post(f"{url}/calculate", json=day).json() == calculated
    assert client.get(
        f"{url}/curves", params={"date_from": day["curve_date"]}
    ).json() == [calculated]
    assert (
        client.get(
            f"{url}/curves", params={"date_from": "2026-11-02", "date_to": "2026-11-01"}
        ).status_code
        == 422
    )
    assert client.patch(url, json={"is_active": False}).json()["is_active"] is False
    assert client.post(f"{url}/calculate", json=day).json() == calculated
    assert (
        client.post(
            f"{url}/calculate", json=day | {"curve_date": "2026-11-03"}
        ).status_code
        == 409
    )
    assert client.patch(url, json={"is_active": True}).json()["is_active"] is True
    assert (
        client.post(
            f"{url}/calculate", json=day | {"curve_date": "2026-11-03"}
        ).status_code
        == 200
    )


def test_export_multiple_scenarios_by_period_with_exact_df(persisted_api):
    client = persisted_api
    ids = [
        client.post(
            PATH,
            json={
                "name": name,
                "buckets": [FIRST],
                "curve_date": "2026-10-30",
            },
        ).json()["scenario_id"]
        for name in ("=SUM(1,1)", "Другой сценарий")
    ]
    assert (
        client.post(
            f"{PATH}/{ids[0]}/calculate", json={"curve_date": "2026-11-02"}
        ).status_code
        == 200
    )
    query = [("scenario_id", scenario_id) for scenario_id in ids]
    query += [("date_from", "2026-10-30"), ("date_to", "2026-11-01")]
    response = client.get("/custom/export", params=query)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    rows = list(
        csv.DictReader(StringIO(response.content.decode("utf-8-sig")), delimiter=";")
    )
    assert len(rows) == 2 and {row["scenario_id"] for row in rows} == set(ids)
    assert {row["curve_date"] for row in rows} == {"2026-10-30"}
    assert {row["scenario_name"] for row in rows} == {"'=SUM(1,1)", "Другой сценарий"}
    assert {row["discount_factor"] for row in rows} == {
        "0.90909090909090909090909090909090909091"
    }
    response = client.get("/custom/export", params=[*query, ("format", "xlsx")])
    assert response.status_code == 200
    sheet = load_workbook(BytesIO(response.content)).active
    exported = list(sheet.values)
    assert len(exported) == 3 and exported[0][-1] == "discount_factor"
    assert {row[2] for row in exported[1:]} == set(ids)
    assert {row[-1] for row in exported[1:]} == {rows[0]["discount_factor"]}
    assert all(sheet.cell(row=index, column=4).data_type == "s" for index in (2, 3))
    assert client.get(f"{PATH}/{ids[0]}/export", params=query[2:]).status_code == 200


def test_etl_history_paginates_and_includes_failures_and_counts(persisted_api, db):
    start = datetime(2026, 10, 30, 15, tzinfo=UTC)
    earlier = start - timedelta(days=1)
    with Session(bind=db) as session:
        old = EtlRun(
            run_type="scheduled",
            status="success",
            date_from=date(2026, 10, 29),
            date_to=date(2026, 10, 29),
            started_at=earlier,
            finished_at=earlier + timedelta(seconds=8),
            rows_processed=12,
            rows_saved=145,
        )
        failed = EtlRun(
            run_type="manual",
            status="failed",
            date_from=start.date(),
            date_to=start.date(),
            started_at=start,
            finished_at=start + timedelta(seconds=42),
            error="Ошибка источника",
        )
        session.add_all([old, failed])
        session.commit()

    first = persisted_api.get("/etl/runs", params={"limit": 1}).json()
    second = persisted_api.get("/etl/runs", params={"limit": 1, "offset": 1}).json()
    assert first["has_more"]
    run = first["runs"][0]
    assert run["status"] == "failed" and run["error"] == "Ошибка источника"
    assert datetime.fromisoformat(run["finished_at"]) - datetime.fromisoformat(
        run["started_at"]
    ) == timedelta(seconds=42)
    assert not second["has_more"]
    assert second["runs"][0]["rows_saved"] == 145
