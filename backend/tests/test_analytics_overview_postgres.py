import hashlib
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import get_db
from app.domains.buildings.models import Building, BuildingType
from app.domains.identity.models import (
    Membership,
    MembershipStatus,
    Organization,
    OrganizationRole,
    User,
)
from app.domains.identity.security import create_access_token, hash_password
from app.domains.ingestion.models import (
    ConsumptionReading,
    ImportBatch,
    ImportStatus,
    MeasurementType,
)
from app.main import app

DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas",
)


@pytest.fixture(scope="module")
def overview_env():
    try:
        engine = create_engine(DATABASE_URL, pool_pre_ping=True)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")
    SessionLocal = sessionmaker(bind=engine)

    def override_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        yield client, SessionLocal
    app.dependency_overrides.clear()
    engine.dispose()


def _create_org_fixture(
    db: Session,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID, dict[str, str], list[uuid.UUID]]:
    suffix = uuid.uuid4().hex[:10]
    org = Organization(name=f"Overview {suffix}", slug=f"overview-{suffix}", is_active=True)
    db.add(org)
    db.flush()
    active_b = Building(
        organization_id=org.id,
        name=f"Active {suffix}",
        address_line1="1 Main St",
        city="Paris",
        postal_code="75001",
        country="France",
        building_type=BuildingType.OFFICE,
    )
    archived_b = Building(
        organization_id=org.id,
        name=f"Archived {suffix}",
        address_line1="2 Old St",
        city="Lyon",
        postal_code="69001",
        country="France",
        building_type=BuildingType.OFFICE,
        archived_at=datetime(2026, 4, 15, 0, 0, tzinfo=timezone.utc),
    )
    db.add_all([active_b, archived_b])
    db.flush()
    batch = ImportBatch(
        organization_id=org.id,
        building_id=active_b.id,
        filename=f"{suffix}.csv",
        status=ImportStatus.COMMITTED,
        source_sha256=hashlib.sha256(suffix.encode()).hexdigest(),
        row_count=1,
        valid_count=1,
        invalid_count=0,
        duplicate_count=0,
        imported_count=1,
        summary={},
    )
    db.add(batch)
    db.flush()

    user_ids: list[uuid.UUID] = []
    tokens: dict[str, str] = {}
    for label, role, status_val in [
        ("admin", OrganizationRole.ADMINISTRATOR, MembershipStatus.ACTIVE),
        ("manager", OrganizationRole.BUILDING_MANAGER, MembershipStatus.ACTIVE),
        ("analyst", OrganizationRole.ANALYST, MembershipStatus.ACTIVE),
        ("viewer", OrganizationRole.VIEWER, MembershipStatus.ACTIVE),
        ("removed", OrganizationRole.VIEWER, MembershipStatus.REMOVED),
    ]:
        user = User(
            email=f"ov-{label}-{suffix}@example.com",
            password_hash=hash_password("StrongPassword123!"),
            first_name=label,
            last_name="Overview",
            is_active=True,
        )
        db.add(user)
        db.flush()
        user_ids.append(user.id)
        db.add(
            Membership(
                user_id=user.id,
                organization_id=org.id,
                role=role,
                status=status_val,
            )
        )
        tokens[label] = create_access_token(user.id)
    outsider = User(
        email=f"ov-outsider-{suffix}@example.com",
        password_hash=hash_password("StrongPassword123!"),
        first_name="Out",
        last_name="Sider",
        is_active=True,
    )
    db.add(outsider)
    db.flush()
    user_ids.append(outsider.id)
    tokens["outsider"] = create_access_token(outsider.id)
    return org.id, active_b.id, archived_b.id, batch.id, tokens, user_ids


def _reading(
    db: Session,
    org_id: uuid.UUID,
    building_id: uuid.UUID,
    import_id: uuid.UUID,
    metric: MeasurementType,
    ts: datetime,
    value: Decimal,
) -> None:
    unit = {
        MeasurementType.ELECTRICITY: "kWh",
        MeasurementType.WATER: "m³",
        MeasurementType.TEMPERATURE: "°C",
    }[metric]
    db.add(
        ConsumptionReading(
            organization_id=org_id,
            building_id=building_id,
            import_id=import_id,
            measurement_type=metric,
            timestamp=ts,
            value=value,
            unit=unit,
        )
    )


def _cleanup(SessionLocal, org_ids: list[uuid.UUID], user_ids: list[uuid.UUID]) -> None:
    with SessionLocal() as db:
        for oid in org_ids:
            db.execute(text("DELETE FROM organizations WHERE id = :id"), {"id": oid})
        for uid in user_ids:
            db.execute(text("DELETE FROM users WHERE id = :id"), {"id": uid})
        db.commit()


def test_overview_aggregations_comparisons_precision_and_conflicts(overview_env) -> None:
    client, SessionLocal = overview_env
    org_ids: list[uuid.UUID] = []
    user_ids: list[uuid.UUID] = []
    try:
        with SessionLocal() as db:
            org_a, active_a, archived_a, batch_a, tokens_a, users_a = _create_org_fixture(db)
            org_b, building_b, _, batch_b, _, users_b = _create_org_fixture(db)
            org_ids.extend([org_a, org_b])
            user_ids.extend(users_a + users_b)

            # Primary window: [2026-04-01, 2026-04-04) (3 days)
            # Auto comparison window: [2026-03-29, 2026-04-01) (3 days)
            # Electricity: prev = 100.000000, cur active = 0.100001 + 0.200002 + 120.000000
            # (conflict at 2026-04-01T12:00:00Z both included), cur archived = 5.000000
            _reading(
                db, org_a, active_a, batch_a, MeasurementType.ELECTRICITY,
                datetime(2026, 3, 30, 10, 0, tzinfo=timezone.utc), Decimal("100.000000"),
            )
            _reading(
                db, org_a, active_a, batch_a, MeasurementType.ELECTRICITY,
                datetime(2026, 4, 1, 12, 0, tzinfo=timezone.utc), Decimal("0.100001"),
            )
            _reading(
                db, org_a, active_a, batch_a, MeasurementType.ELECTRICITY,
                datetime(2026, 4, 1, 12, 0, tzinfo=timezone.utc), Decimal("0.200002"),
            )
            _reading(
                db, org_a, active_a, batch_a, MeasurementType.ELECTRICITY,
                datetime(2026, 4, 2, 12, 0, tzinfo=timezone.utc), Decimal("120.000000"),
            )
            _reading(
                db, org_a, archived_a, batch_a, MeasurementType.ELECTRICITY,
                datetime(2026, 4, 3, 6, 0, tzinfo=timezone.utc), Decimal("5.000000"),
            )
            # Boundary at exact upper bound (excluded)
            _reading(
                db, org_a, active_a, batch_a, MeasurementType.ELECTRICITY,
                datetime(2026, 4, 4, 0, 0, tzinfo=timezone.utc), Decimal("999.000000"),
            )
            # Water: negative comparison (prev=50, cur=25 -> -25, -50.0%)
            _reading(
                db, org_a, active_a, batch_a, MeasurementType.WATER,
                datetime(2026, 3, 31, 8, 0, tzinfo=timezone.utc), Decimal("50.000000"),
            )
            _reading(
                db, org_a, active_a, batch_a, MeasurementType.WATER,
                datetime(2026, 4, 2, 8, 0, tzinfo=timezone.utc), Decimal("25.000000"),
            )
            # Temperature: prev=19.00, cur=(18.0, 22.0) avg=20.00, delta=+1.00 (no % change)
            _reading(
                db, org_a, active_a, batch_a, MeasurementType.TEMPERATURE,
                datetime(2026, 3, 30, 9, 0, tzinfo=timezone.utc), Decimal("19.000000"),
            )
            _reading(
                db, org_a, active_a, batch_a, MeasurementType.TEMPERATURE,
                datetime(2026, 4, 1, 9, 0, tzinfo=timezone.utc), Decimal("18.000000"),
            )
            _reading(
                db, org_a, active_a, batch_a, MeasurementType.TEMPERATURE,
                datetime(2026, 4, 2, 9, 0, tzinfo=timezone.utc), Decimal("22.000000"),
            )
            # Cross-tenant org B reading (must never leak)
            _reading(
                db, org_b, building_b, batch_b, MeasurementType.ELECTRICITY,
                datetime(2026, 4, 2, 10, 0, tzinfo=timezone.utc), Decimal("5000.000000"),
            )
            db.commit()

        url = f"/api/v1/organizations/{org_a}/analytics/overview"
        headers = {"Authorization": f"Bearer {tokens_a['admin']}"}
        resp = client.get(
            url, params={"from": "2026-04-01", "to": "2026-04-04"}, headers=headers
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["timezone"] == "UTC"
        assert data["has_data"] is True
        assert data["building_count"] == 2
        assert data["total_reading_count"] == 7
        assert data["window"] == {
            "from": "2026-04-01T00:00:00Z",
            "to": "2026-04-04T00:00:00Z",
            "days": 3,
        }
        assert data["comparison_window"] == {
            "from": "2026-03-29T00:00:00Z",
            "to": "2026-04-01T00:00:00Z",
            "days": 3,
            "duration_mismatch": False,
        }

        elec = data["electricity"]
        assert elec["status"] == "HAS_DATA"
        assert elec["total"] == "125.300003"
        assert elec["previous_total"] == "100.000000"
        assert elec["absolute_change"] == "25.300003"
        assert elec["percentage_change"] == 25.3
        assert elec["reading_count"] == 4
        assert elec["days_with_data"] == 3
        assert elec["coverage_ratio"] == 1.0

        water = data["water"]
        assert water["total"] == "25.000000"
        assert water["previous_total"] == "50.000000"
        assert water["absolute_change"] == "-25.000000"
        assert water["percentage_change"] == -50.0

        temp = data["temperature"]
        assert temp["average"] == "20.00"
        assert temp["min"] == "18.000000"
        assert temp["max"] == "22.000000"
        assert temp["previous_average"] == "19.00"
        assert temp["average_delta"] == "1.00"
        assert "percentage_change" not in temp
        assert "total" not in temp

        # Exclude archived buildings
        active_only = client.get(
            url,
            params={"from": "2026-04-01", "to": "2026-04-04", "include_archived": "false"},
            headers=headers,
        )
        assert active_only.status_code == 200
        assert active_only.json()["building_count"] == 1
        assert active_only.json()["electricity"]["total"] == "120.300003"

        # Building filter
        filtered = client.get(
            url,
            params={"from": "2026-04-01", "to": "2026-04-04", "building_id": str(archived_a)},
            headers=headers,
        )
        assert filtered.status_code == 200
        assert filtered.json()["building_count"] == 1
        assert filtered.json()["electricity"]["total"] == "5.000000"
        assert filtered.json()["water"]["status"] == "NO_DATA"
        assert filtered.json()["water"]["total"] is None

        # Cross-tenant building_id returns 404
        cross = client.get(
            url, params={"building_id": str(building_b)}, headers=headers
        )
        assert cross.status_code == 404

        # Roles and auth checks
        assert client.get(url).status_code == 401
        for role in ("admin", "manager", "analyst", "viewer"):
            r = client.get(url, headers={"Authorization": f"Bearer {tokens_a[role]}"})
            assert r.status_code == 200
        for denied in ("removed", "outsider"):
            r = client.get(url, headers={"Authorization": f"Bearer {tokens_a[denied]}"})
            assert r.status_code == 403
    finally:
        _cleanup(SessionLocal, org_ids, user_ids)


def test_overview_zero_missing_empty_and_validation(overview_env) -> None:
    client, SessionLocal = overview_env
    org_ids: list[uuid.UUID] = []
    user_ids: list[uuid.UUID] = []
    try:
        with SessionLocal() as db:
            org_id, building_id, _, batch_id, tokens, users = _create_org_fixture(db)
            org_ids.append(org_id)
            user_ids.extend(users)

            # Window 1: zero-to-zero on ELECTRICITY [2026-05-01, 2026-05-02) vs [2026-04-30, 05-01)
            _reading(
                db, org_id, building_id, batch_id, MeasurementType.ELECTRICITY,
                datetime(2026, 4, 30, 12, 0, tzinfo=timezone.utc), Decimal("0.000000"),
            )
            _reading(
                db, org_id, building_id, batch_id, MeasurementType.ELECTRICITY,
                datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc), Decimal("0.000000"),
            )
            # Zero-to-positive on WATER
            _reading(
                db, org_id, building_id, batch_id, MeasurementType.WATER,
                datetime(2026, 4, 30, 12, 0, tzinfo=timezone.utc), Decimal("0.000000"),
            )
            _reading(
                db, org_id, building_id, batch_id, MeasurementType.WATER,
                datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc), Decimal("15.000000"),
            )
            # Missing current, present previous on TEMPERATURE
            _reading(
                db, org_id, building_id, batch_id, MeasurementType.TEMPERATURE,
                datetime(2026, 4, 30, 12, 0, tzinfo=timezone.utc), Decimal("17.500000"),
            )
            db.commit()

        url = f"/api/v1/organizations/{org_id}/analytics/overview"
        headers = {"Authorization": f"Bearer {tokens['analyst']}"}

        # Zero-to-zero, zero-to-positive, missing current with present previous
        resp = client.get(
            url, params={"from": "2026-05-01", "to": "2026-05-02"}, headers=headers
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["electricity"]["status"] == "HAS_DATA"
        assert body["electricity"]["total"] == "0.000000"
        assert body["electricity"]["previous_total"] == "0.000000"
        assert body["electricity"]["absolute_change"] == "0.000000"
        assert body["electricity"]["percentage_change"] is None
        assert body["electricity"]["zero_value_count"] == 1

        assert body["water"]["previous_total"] == "0.000000"
        assert body["water"]["total"] == "15.000000"
        assert body["water"]["absolute_change"] == "15.000000"
        assert body["water"]["percentage_change"] is None

        assert body["temperature"]["status"] == "NO_DATA"
        assert body["temperature"]["average"] is None
        assert body["temperature"]["previous_average"] == "17.50"
        assert body["temperature"]["average_delta"] is None

        # Present current, missing previous
        present_only = client.get(
            url,
            params={"from": "2026-04-30", "to": "2026-05-01"},
            headers=headers,
        )
        assert present_only.status_code == 200
        po = present_only.json()
        assert po["electricity"]["status"] == "HAS_DATA"
        assert po["electricity"]["total"] == "0.000000"
        assert po["electricity"]["previous_total"] is None
        assert po["electricity"]["absolute_change"] is None
        assert po["electricity"]["percentage_change"] is None

        # Empty window / no usable data
        empty = client.get(
            url, params={"from": "2026-01-01", "to": "2026-01-05"}, headers=headers
        )
        assert empty.status_code == 200
        e = empty.json()
        assert e["has_data"] is False
        assert e["total_reading_count"] == 0
        assert e["electricity"]["status"] == "NO_DATA"
        assert e["electricity"]["total"] is None
        assert e["water"]["total"] is None
        assert e["temperature"]["average"] is None

        # Mismatched comparison duration
        mismatch = client.get(
            url,
            params={
                "from": "2026-05-01",
                "to": "2026-05-03",
                "compare_from": "2026-04-30",
                "compare_to": "2026-05-01",
            },
            headers=headers,
        )
        assert mismatch.status_code == 200
        assert mismatch.json()["comparison_window"]["duration_mismatch"] is True

        # Validation errors
        assert (
            client.get(
                url, params={"from": "2026-05-05", "to": "2026-05-01"}, headers=headers
            ).status_code
            == 400
        )
        assert (
            client.get(
                url,
                params={"from": "2026-05-01", "to": "2026-05-02", "compare_from": "2026-04-01"},
                headers=headers,
            ).status_code
            == 400
        )
        assert (
            client.get(
                url, params={"from": "2024-01-01", "to": "2026-01-01"}, headers=headers
            ).status_code
            == 400
        )
        assert (
            client.get(
                url, params={"from": "not-a-date", "to": "2026-05-01"}, headers=headers
            ).status_code
            == 400
        )
    finally:
        _cleanup(SessionLocal, org_ids, user_ids)


def test_overview_openapi_contract() -> None:
    schema = app.openapi()
    path = "/api/v1/organizations/{organization_id}/analytics/overview"
    assert path in schema["paths"]
    operation = schema["paths"][path]["get"]
    param_names = {p["name"] for p in operation["parameters"]}
    assert {
        "organization_id",
        "building_id",
        "from",
        "to",
        "compare_from",
        "compare_to",
        "include_archived",
    }.issubset(param_names)
    assert "200" in operation["responses"]
    # Confirm future endpoints are NOT registered yet
    for unimplemented in ("trends", "buildings", "data-quality"):
        assert f"/api/v1/organizations/{{organization_id}}/analytics/{unimplemented}" not in schema[
            "paths"
        ]
