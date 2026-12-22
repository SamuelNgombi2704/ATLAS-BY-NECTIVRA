import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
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
from app.domains.ingestion.models import (
    ConsumptionReading,
    ImportBatch,
    ImportPreviewRow,
    ImportStatus,
)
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
    with TestClient(app, raise_server_exceptions=False) as client:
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

    def preview_csv(name: str, content: str | bytes):
        if isinstance(content, str):
            content = content.encode()
        return ingestion_client.post(
            f"/api/v1/organizations/{organization_id}/imports/preview",
            headers={"Authorization": f"Bearer {token}"},
            data={"building_id": str(building_id)},
            files={"file": (name, content, "text/csv")},
        )

    assert preview_csv("missing.csv", "timestamp,value\n2026-01-01,1").status_code == 400
    assert preview_csv("empty.csv", "").status_code == 400
    assert (
        preview_csv(
            "malformed.csv", 'timestamp,building_id,metric_type,value,unit\n"unterminated'
        ).status_code
        == 400
    )

    invalid_rows = (
        "timestamp,building_id,metric_type,value,unit\n"
        f"not-a-date,{building_id},NUCLEAR,1,kWh\n"
        f"2026-01-15T12:00:00Z,{building_id},ELECTRICITY,not-number,kWh\n"
        f"2026-01-15T12:00:00Z,{building_id},ELECTRICITY,-1,kWh\n"
        f"2026-01-15T12:00:00Z,{building_id},ELECTRICITY,1,therms\n"
    )
    invalid_preview = preview_csv("invalid.csv", invalid_rows)
    assert invalid_preview.status_code == 200
    invalid_body = invalid_preview.json()
    assert invalid_body["invalid_rows"] == 4

    assert preview_csv("oversized.csv", b"x" * (5 * 1024 * 1024 + 1)).status_code == 413

    header = "timestamp,building_id,metric_type,value,unit\n"
    exact_rows = header + "\n".join(
        f"2026-01-15T12:00:{i % 60:02d}Z,{building_id},ELECTRICITY,1,kWh" for i in range(5000)
    )
    assert preview_csv("5000.csv", exact_rows).status_code == 200
    assert (
        preview_csv(
            "5001.csv", exact_rows + f"\n2026-01-16T12:00:00Z,{building_id},ELECTRICITY,1,kWh"
        ).status_code
        == 413
    )

    exact_file_prefix = (
        "timestamp,building_id,metric_type,value,unit,padding\n"
        f"2026-01-15T12:00:00Z,{building_id},ELECTRICITY,1,kWh,"
    )
    exact_file = exact_file_prefix + ("x" * (5 * 1024 * 1024 - len(exact_file_prefix.encode())))
    assert preview_csv("exact-size.csv", exact_file).status_code == 200

    with Session(create_engine(DATABASE_URL)) as db:
        assert (
            db.scalar(
                __import__("sqlalchemy")
                .select(ConsumptionReading)
                .where(ConsumptionReading.organization_id == uuid.UUID(organization_id))
            )
            is None
        )

    requires_ack = ingestion_client.post(
        f"/api/v1/organizations/{organization_id}/imports/{body['import_id']}/commit",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert requires_ack.status_code == 409

    committed = ingestion_client.post(
        f"/api/v1/organizations/{organization_id}/imports/{body['import_id']}/commit",
        headers={"Authorization": f"Bearer {token}"},
        json={"acknowledge_invalid_rows": True},
    )
    assert committed.status_code == 200
    assert committed.json()["imported_count"] == 1
    assert committed.json()["invalid_count"] == 1

    repeated = ingestion_client.post(
        f"/api/v1/organizations/{organization_id}/imports/{body['import_id']}/commit",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert repeated.status_code == 200
    assert repeated.json()["imported_count"] == 1

    with Session(create_engine(DATABASE_URL)) as db:
        reading = db.scalar(
            select(ConsumptionReading).where(
                ConsumptionReading.organization_id == uuid.UUID(organization_id)
            )
        )
        assert reading is not None
        duplicate = ConsumptionReading(
            organization_id=reading.organization_id,
            building_id=reading.building_id,
            import_id=reading.import_id,
            measurement_type=reading.measurement_type,
            timestamp=reading.timestamp,
            value=reading.value,
            unit=reading.unit,
        )
        db.add(duplicate)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
        else:
            pytest.fail("Database duplicate constraint did not reject duplicate reading")

    concurrent_csv = (
        "timestamp,building_id,metric_type,value,unit\n"
        f"2026-02-15T12:00:00Z,{building_id},ELECTRICITY,321,kWh\n"
    )
    concurrent_preview = preview_csv("concurrent.csv", concurrent_csv)
    assert concurrent_preview.status_code == 200
    concurrent_import_id = concurrent_preview.json()["import_id"]

    def concurrent_commit() -> int:
        with TestClient(app, raise_server_exceptions=False) as client:
            return client.post(
                f"/api/v1/organizations/{organization_id}/imports/{concurrent_import_id}/commit",
                headers={"Authorization": f"Bearer {token}"},
                json={"acknowledge_invalid_rows": False},
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: concurrent_commit(), range(2)))
    assert sorted(statuses) == [200, 200]


def test_ingestion_roles_cross_tenant_and_history(ingestion_client: TestClient) -> None:
    suffix = str(uuid.uuid4())
    emails = {
        "admin": f"import-role-admin-{suffix}@example.com",
        "manager": f"import-role-manager-{suffix}@example.com",
        "analyst": f"import-role-analyst-{suffix}@example.com",
        "viewer": f"import-role-viewer-{suffix}@example.com",
        "other": f"import-role-other-{suffix}@example.com",
    }
    for email in emails.values():
        assert (
            ingestion_client.post(
                "/api/v1/auth/register",
                json={
                    "email": email,
                    "password": "StrongPassword123!",
                    "first_name": "Import",
                    "last_name": "Role",
                },
            ).status_code
            == 201
        )

    def login(email: str) -> str:
        response = ingestion_client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "StrongPassword123!"},
        )
        assert response.status_code == 200
        return response.json()["access_token"]

    tokens = {name: login(email) for name, email in emails.items()}
    org_a = ingestion_client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {tokens['admin']}"},
        json={"name": f"Import Org A {suffix}", "slug": f"import-a-{suffix}"},
    )
    assert org_a.status_code == 201
    org_a_id = org_a.json()["id"]
    org_b = ingestion_client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {tokens['other']}"},
        json={"name": f"Import Org B {suffix}", "slug": f"import-b-{suffix}"},
    )
    assert org_b.status_code == 201
    org_b_id = org_b.json()["id"]

    engine = create_engine(DATABASE_URL)
    with Session(engine) as db:
        users = {user.email: user for user in db.scalars(select(User))}
        organization_a = db.get(Organization, uuid.UUID(org_a_id))
        organization_b = db.get(Organization, uuid.UUID(org_b_id))
        assert organization_a is not None and organization_b is not None
        building_a = Building(
            organization_id=organization_a.id,
            name="Org A Building",
            address_line1="1 A Way",
            city="Paris",
            postal_code="75001",
            country="France",
            building_type=BuildingType.OFFICE,
        )
        building_b = Building(
            organization_id=organization_b.id,
            name="Org B Building",
            address_line1="2 B Way",
            city="London",
            postal_code="SW1",
            country="UK",
            building_type=BuildingType.OFFICE,
        )
        db.add_all([building_a, building_b])
        db.flush()
        db.add_all(
            [
                Membership(
                    user_id=users[emails["manager"]].id,
                    organization_id=organization_a.id,
                    role=OrganizationRole.BUILDING_MANAGER,
                    status=MembershipStatus.ACTIVE,
                ),
                Membership(
                    user_id=users[emails["analyst"]].id,
                    organization_id=organization_a.id,
                    role=OrganizationRole.ANALYST,
                    status=MembershipStatus.ACTIVE,
                ),
                Membership(
                    user_id=users[emails["viewer"]].id,
                    organization_id=organization_a.id,
                    role=OrganizationRole.VIEWER,
                    status=MembershipStatus.ACTIVE,
                ),
            ]
        )
        db.commit()
        building_a_id = building_a.id
        building_b_id = building_b.id

    csv_text = (
        "timestamp,building_id,metric_type,value,unit\n"
        f"2026-01-15T12:00:00Z,{building_a_id},ELECTRICITY,10,kWh\n"
    )

    def preview(token: str, org_id: str, building_id: uuid.UUID):
        return ingestion_client.post(
            f"/api/v1/organizations/{org_id}/imports/preview",
            headers={"Authorization": f"Bearer {token}"},
            data={"building_id": str(building_id)},
            files={"file": ("role.csv", csv_text, "text/csv")},
        )

    admin_preview = preview(tokens["admin"], org_a_id, building_a_id)
    assert admin_preview.status_code == 200
    failed_import_id = admin_preview.json()["import_id"]
    assert preview(tokens["manager"], org_a_id, building_a_id).status_code == 200
    assert preview(tokens["analyst"], org_a_id, building_a_id).status_code == 403
    assert preview(tokens["viewer"], org_a_id, building_a_id).status_code == 403

    cross = preview(tokens["admin"], org_a_id, building_b_id)
    assert cross.status_code == 404

    history_a = ingestion_client.get(
        f"/api/v1/organizations/{org_a_id}/imports",
        headers={"Authorization": f"Bearer {tokens['admin']}"},
    )
    history_b = ingestion_client.get(
        f"/api/v1/organizations/{org_b_id}/imports",
        headers={"Authorization": f"Bearer {tokens['other']}"},
    )
    assert history_a.status_code == 200
    assert history_b.status_code == 200
    assert all(item["organization_id"] == org_a_id for item in history_a.json())
    assert all(item["organization_id"] == org_b_id for item in history_b.json())

    with Session(engine) as db:
        preview_row = db.scalar(
            select(ImportPreviewRow).where(
                ImportPreviewRow.import_id == uuid.UUID(failed_import_id)
            )
        )
        assert preview_row is not None
        preview_row.measurement_type = "BROKEN"
        preview_row.valid = True
        db.commit()
    failed_commit = ingestion_client.post(
        f"/api/v1/organizations/{org_a_id}/imports/{failed_import_id}/commit",
        headers={"Authorization": f"Bearer {tokens['admin']}"},
        json={"acknowledge_invalid_rows": False},
    )
    assert failed_commit.status_code >= 500
    with Session(engine) as db:
        batch = db.get(ImportBatch, uuid.UUID(failed_import_id))
        assert batch is not None
        assert batch.status == ImportStatus.FAILED


def test_ingestion_openapi_contract() -> None:
    schema = app.openapi()
    preview_path = "/api/v1/organizations/{organization_id}/imports/preview"
    commit_path = "/api/v1/organizations/{organization_id}/imports/{import_id}/commit"
    history_path = "/api/v1/organizations/{organization_id}/imports"
    assert preview_path in schema["paths"]
    assert commit_path in schema["paths"]
    assert history_path in schema["paths"]
    assert "requestBody" in schema["paths"][preview_path]["post"]
    assert "requestBody" in schema["paths"][commit_path]["post"]
    assert "200" in schema["paths"][history_path]["get"]["responses"]
