from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from src.api.main import create_app
from src.api.settings import Settings
from src.db.models import EtlRun
from src.db.session import get_db

FIRST = {"start_years": "0", "end_years": "1", "rate_pct": "9.875", "shift_bps": "12.5"}
SECOND = {"start_years": "1", "end_years": "2", "rate_pct": "10", "shift_bps": "-50"}


@pytest.fixture
def api():
    return create_app(Settings(scheduler_enabled=False))


def test_calculate_sorts_touching_buckets_and_applies_signed_shifts(api):
    with TestClient(api) as client:
        response = client.post(
            "/scenarios/calculate", json={"buckets": [SECOND, FIRST]}
        )
    assert response.status_code == 200
    result = response.json()["buckets"]
    assert [Decimal(row["stressed_rate_pct"]) for row in result] == [
        Decimal(10),
        Decimal("9.5"),
    ]
    assert [Decimal(row["start_years"]) for row in result] == [Decimal(0), Decimal(1)]


@pytest.mark.parametrize(
    "buckets",
    [
        [],
        [FIRST | {"start_years": "-0.1"}],
        [FIRST | {"end_years": "0"}],
        [FIRST, SECOND | {"start_years": "0.999999"}],
        [FIRST | {"end_years": "0.1234567"}],
        [FIRST | {"shift_bps": "Infinity"}],
    ],
)
def test_calculate_rejects_invalid_grids_and_parameters(api, buckets):
    with TestClient(api) as client:
        assert (
            client.post("/scenarios/calculate", json={"buckets": buckets}).status_code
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
    response = client.post("/scenarios", json=draft)
    assert response.status_code == 201
    original = response.json()
    assert original["version"] == 1
    assert original["name"] == "Первая кривая"
    url = f"/scenarios/{original['scenario_id']}"
    update = draft | {"name": "Обновление", "expected_version": 1, "buckets": [SECOND]}
    response = client.put(url, json=update)
    assert response.status_code == 200
    assert response.json()["version"] == 2
    assert client.put(url, json=update).status_code == 409
    versions = client.get(f"{url}/versions").json()
    assert [entry["version"] for entry in versions] == [2, 1]
    assert versions[1] == original
    summary = client.get("/scenarios").json()
    assert len(summary) == 1 and summary[0]["version"] == 2
    curve = client.get(f"{url}/versions/1/curve")
    assert Decimal(curve.json()["buckets"][0]["stressed_rate_pct"]) == Decimal(10)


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
