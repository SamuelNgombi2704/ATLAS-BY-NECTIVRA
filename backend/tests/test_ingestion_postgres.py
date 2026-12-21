import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import get_db
from app.domains.buildings.models import Building, BuildingType
from app.domains.identity.models import Organization
from app.domains.ingestion.models import ConsumptionReading
from app.main import app

DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas",
)


@pytest.fixture(scope="module")
def ingestion_client():
    try:
        engine = create_engine(DATABASE_URL, pool_pre_ping=True)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")
    SessionLocal = sessionmaker(bind=engine)

    def override_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def test_preview_commit_idempotency_and_duplicates(ingestion_client: TestClient) -> None:
    suffix = str(uuid.uuid4())
    email = f"ingestion-{suffix}@example.com"
    register = ingestion_client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "first_name": "Import",
            "last_name": "User",
        },
    )
    assert register.status_code == 201
    login = ingestion_client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    organization = ingestion_client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": f"Ingestion {suffix}", "slug": f"ingestion-{suffix}"},
    )
    assert organization.status_code == 201
    organization_id = organization.json()["id"]

    with Session(create_engine(DATABASE_URL)) as db:
        organization_row = db.get(Organization, uuid.UUID(organization_id))
        assert organization_row is not None
        building = Building(
            organization_id=organization_row.id,
            name="Import Building",
            address_line1="1 CSV Way",
            city="Paris",
            postal_code="75001",
            country="France",
            building_type=BuildingType.OFFICE,
        )
        db.add(building)
        db.commit()
        db.refresh(building)
        building_id = building.id

    csv_text = (
        "timestamp,building_id,metric_type,value,unit\n"
        f"2026-01-15T12:00:00Z,{building_id},ELECTRICITY,125.5,kWh\n"
        f"2026-01-15T12:00:00Z,{building_id},ELECTRICITY,125.5,kWh\n"
        f"not-a-date,{building_id},WATER,-1,m3\n"
    )
    preview = ingestion_client.post(
        f"/api/v1/organizations/{organization_id}/imports/preview",
        headers={"Authorization": f"Bearer {token}"},
        data={"building_id": str(building_id)},
        files={"file": ("readings.csv", csv_text, "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["total_rows"] == 3
    assert body["duplicate_rows"] == 1
    assert body["invalid_rows"] == 1

    with Session(create_engine(DATABASE_URL)) as db:
        assert (
            db.scalar(
                __import__("sqlalchemy")
                .select(ConsumptionReading)
                .where(ConsumptionReading.organization_id == uuid.UUID(organization_id))
            )
            is None
        )

    committed = ingestion_client.post(
        f"/api/v1/organizations/{organization_id}/imports/{body['import_id']}/commit",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert committed.status_code == 200
    assert committed.json()["imported_count"] == 1

    repeated = ingestion_client.post(
        f"/api/v1/organizations/{organization_id}/imports/{body['import_id']}/commit",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert repeated.status_code == 200
    assert repeated.json()["imported_count"] == 1
