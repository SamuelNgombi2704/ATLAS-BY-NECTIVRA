import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import get_db
from app.domains.identity.models import (
    Membership,
    MembershipStatus,
    OrganizationRole,
    User,
)
from app.main import app

DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas",
)


@pytest.fixture(scope="module")
def client():
    try:
        engine = create_engine(DATABASE_URL, pool_pre_ping=True)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")

    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def register(client: TestClient, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "first_name": "Building",
            "last_name": "User",
        },
    )
    assert response.status_code == 201
    return response.json()


def login(client: TestClient, email: str) -> str:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def create_org(client: TestClient, token: str, suffix: str) -> dict:
    response = client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": f"Buildings {suffix}", "slug": f"buildings-{suffix}-{uuid.uuid4()}"},
    )
    assert response.status_code == 201
    return response.json()


def building_payload(name: str = "Atlas Headquarters") -> dict:
    return {
        "name": name,
        "address_line1": "1 Energy Way",
        "city": "Paris",
        "postal_code": "75001",
        "country": "France",
        "building_type": "OFFICE",
        "surface_area_m2": "1250.50",
        "construction_year": 2018,
        "occupancy": 120,
        "description": "Primary managed office",
    }


def test_building_crud_filter_archive_and_tenant_isolation(client: TestClient) -> None:
    suffix = str(uuid.uuid4())
    admin_email = f"building-admin-{suffix}@example.com"
    other_email = f"building-other-{suffix}@example.com"
    register(client, admin_email)
    register(client, other_email)
    admin_token = login(client, admin_email)
    other_token = login(client, other_email)
    organization = create_org(client, admin_token, suffix)
    other_org = create_org(client, other_token, f"other-{suffix}")
    org_id = organization["id"]

    created = client.post(
        f"/api/v1/organizations/{org_id}/buildings",
        headers={"Authorization": f"Bearer {admin_token}"},
        json=building_payload(),
    )
    assert created.status_code == 201
    building = created.json()

    listed = client.get(
        f"/api/v1/organizations/{org_id}/buildings",
        headers={"Authorization": f"Bearer {admin_token}"},
        params={"search": "Atlas", "building_type": "OFFICE"},
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    detail = client.get(
        f"/api/v1/organizations/{org_id}/buildings/{building['id']}",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert detail.status_code == 200

    updated = client.patch(
        f"/api/v1/organizations/{org_id}/buildings/{building['id']}",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"name": "Atlas North"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Atlas North"

    cross = client.get(
        f"/api/v1/organizations/{other_org['id']}/buildings/{building['id']}",
        headers={"Authorization": f"Bearer {other_token}"},
        params={},
    )
    assert cross.status_code in (403, 404)

    archived = client.post(
        f"/api/v1/organizations/{org_id}/buildings/{building['id']}/archive",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert archived.status_code == 200
    assert archived.json()["archived_at"] is not None

    active = client.get(
        f"/api/v1/organizations/{org_id}/buildings",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert active.status_code == 200
    assert active.json()["total"] == 0


def test_building_validation(client: TestClient) -> None:
    suffix = str(uuid.uuid4())
    email = f"building-validation-{suffix}@example.com"
    register(client, email)
    token = login(client, email)
    organization = create_org(client, token, suffix)
    payload = building_payload()
    payload["surface_area_m2"] = "-1"
    response = client.post(
        f"/api/v1/organizations/{organization['id']}/buildings",
        headers={"Authorization": f"Bearer {token}"},
        json=payload,
    )
    assert response.status_code == 422


def test_building_role_permissions(client: TestClient) -> None:
    suffix = str(uuid.uuid4())
    admin_email = f"building-role-admin-{suffix}@example.com"
    manager_email = f"building-role-manager-{suffix}@example.com"
    analyst_email = f"building-role-analyst-{suffix}@example.com"
    viewer_email = f"building-role-viewer-{suffix}@example.com"
    for email in (admin_email, manager_email, analyst_email, viewer_email):
        register(client, email)
    admin_token = login(client, admin_email)
    tokens = {
        "manager": login(client, manager_email),
        "analyst": login(client, analyst_email),
        "viewer": login(client, viewer_email),
    }
    organization = create_org(client, admin_token, f"roles-{suffix}")
    engine = create_engine(DATABASE_URL)
    with Session(engine) as db:
        users = {user.email: user for user in db.scalars(select(User))}
        for name, role in (
            ("manager", OrganizationRole.BUILDING_MANAGER),
            ("analyst", OrganizationRole.ANALYST),
            ("viewer", OrganizationRole.VIEWER),
        ):
            db.add(
                Membership(
                    user_id=users[
                        {
                            "manager": manager_email,
                            "analyst": analyst_email,
                            "viewer": viewer_email,
                        }[name]
                    ].id,
                    organization_id=uuid.UUID(organization["id"]),
                    role=role,
                    status=MembershipStatus.ACTIVE,
                )
            )
        db.commit()

    url = f"/api/v1/organizations/{organization['id']}/buildings"
    manager_create = client.post(
        url,
        headers={"Authorization": f"Bearer {tokens['manager']}"},
        json=building_payload("Manager Building"),
    )
    assert manager_create.status_code == 201

    for name in ("analyst", "viewer"):
        denied = client.post(
            url,
            headers={"Authorization": f"Bearer {tokens[name]}"},
            json=building_payload(f"{name} Building"),
        )
        assert denied.status_code == 403
        read = client.get(
            url,
            headers={"Authorization": f"Bearer {tokens[name]}"},
        )
        assert read.status_code == 200
