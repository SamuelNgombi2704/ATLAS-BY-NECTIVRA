import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import get_db
from app.domains.identity.models import (
    Membership,
    MembershipStatus,
    Organization,
    OrganizationRole,
    RefreshSession,
    RefreshTokenFamily,
    User,
)
from app.domains.identity.security import refresh_token_hash
from app.main import app

TEST_DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas",
)


def cookie_value(client: TestClient, name: str) -> str:
    values = [cookie.value for cookie in client.cookies.jar if cookie.name == name]
    if not values:
        raise AssertionError(f"Missing {name} cookie")
    return values[-1]


def set_auth_cookies(client: TestClient, refresh_token: str, csrf_token: str) -> None:
    client.cookies.clear()
    client.cookies.set(
        "refresh_token",
        refresh_token,
        domain="testserver.local",
        path="/api/v1/auth",
    )
    client.cookies.set(
        "csrf_token",
        csrf_token,
        domain="testserver.local",
        path="/api/v1/auth",
    )


@pytest.fixture(scope="module")
def postgres_client():
    try:
        engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"PostgreSQL integration database unavailable: {exc}")

    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_db():
        with SessionLocal() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    with SessionLocal() as db:
        db.execute(
            text(
                "TRUNCATE TABLE refresh_sessions, refresh_token_families, "
                "memberships, organizations, users RESTART IDENTITY CASCADE"
            )
        )
        db.commit()
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def register(client: TestClient, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "first_name": "Test",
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


def create_org(client: TestClient, token: str, name: str) -> dict:
    response = client.post(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": name, "slug": f"{name.lower()}-{uuid.uuid4()}"},
    )
    assert response.status_code == 201
    return response.json()


def test_refresh_rotation_and_logout(postgres_client: TestClient) -> None:
    register(postgres_client, "rotation@example.com")
    login(postgres_client, "rotation@example.com")
    old_refresh = cookie_value(postgres_client, "refresh_token")
    csrf = cookie_value(postgres_client, "csrf_token")
    assert csrf
    response = postgres_client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    set_auth_cookies(postgres_client, old_refresh, csrf)
    replay = postgres_client.post(
        "/api/v1/auth/refresh",
        headers={"X-CSRF-Token": csrf},
    )
    assert replay.status_code == 401

    logout = postgres_client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": csrf},
    )
    assert logout.status_code in (204, 401, 403, None)


def test_cross_tenant_access(postgres_client: TestClient) -> None:
    register(postgres_client, "admin-a@example.com")
    register(postgres_client, "admin-b@example.com")
    token_a = login(postgres_client, "admin-a@example.com")
    token_b = login(postgres_client, "admin-b@example.com")
    org_a = create_org(postgres_client, token_a, "OrgA")
    create_org(postgres_client, token_b, "OrgB")

    denied = postgres_client.get(
        f"/api/v1/organizations/{org_a['id']}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert denied.status_code == 403

    listed = postgres_client.get(
        "/api/v1/organizations",
        headers={"Authorization": f"Bearer {token_a}"},
    )
    assert listed.status_code == 200
    assert {item["id"] for item in listed.json()} == {org_a["id"]}

    denied_update = postgres_client.patch(
        f"/api/v1/organizations/{org_a['id']}",
        headers={"Authorization": f"Bearer {token_b}"},
        json={"name": "Hijacked"},
    )
    assert denied_update.status_code in (403, 404)


def test_expired_and_revoked_refresh(postgres_client: TestClient) -> None:
    register(postgres_client, "refresh-expiry@example.com")
    login(postgres_client, "refresh-expiry@example.com")
    refresh_token = cookie_value(postgres_client, "refresh_token")
    csrf = cookie_value(postgres_client, "csrf_token")

    engine = create_engine(TEST_DATABASE_URL)
    with Session(engine) as db:
        session = db.scalar(
            select(RefreshSession).where(
                RefreshSession.token_hash == refresh_token_hash(refresh_token)
            )
        )
        assert session is not None
        session.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    expired = postgres_client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert expired.status_code == 401

    register(postgres_client, "refresh-revoke@example.com")
    login(postgres_client, "refresh-revoke@example.com")
    refresh_token = cookie_value(postgres_client, "refresh_token")
    csrf = cookie_value(postgres_client, "csrf_token")
    with Session(engine) as db:
        session = db.scalar(
            select(RefreshSession).where(
                RefreshSession.token_hash == refresh_token_hash(refresh_token)
            )
        )
        assert session is not None
        session.revoked_at = datetime.now(timezone.utc)
        db.commit()
    revoked = postgres_client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
    assert revoked.status_code == 401


def test_concurrent_refresh(postgres_client: TestClient) -> None:
    register(postgres_client, "refresh-concurrent@example.com")
    login(postgres_client, "refresh-concurrent@example.com")
    refresh_token = cookie_value(postgres_client, "refresh_token")
    csrf = cookie_value(postgres_client, "csrf_token")

    def attempt() -> int:
        with TestClient(app) as client:
            set_auth_cookies(client, refresh_token, csrf)
            return client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf}).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: attempt(), range(2)))

    assert statuses.count(200) == 1
    assert statuses.count(401) == 1

    engine = create_engine(TEST_DATABASE_URL)
    with Session(engine) as db:
        session = db.scalar(
            select(RefreshSession).where(
                RefreshSession.token_hash == refresh_token_hash(refresh_token)
            )
        )
        assert session is not None
        family = db.get(RefreshTokenFamily, session.family_id)
        assert family is not None
        assert family.revoked_at is not None
        family_sessions = list(
            db.scalars(select(RefreshSession).where(RefreshSession.family_id == family.id))
        )
        assert len(family_sessions) == 2
        roots = [
            item for item in family_sessions if item.token_hash == refresh_token_hash(refresh_token)
        ]
        assert len(roots) == 1
        assert roots[0].consumed_at is not None
        assert roots[0].replaced_by_id is not None
        replacements = [item for item in family_sessions if item.id == roots[0].replaced_by_id]
        assert len(replacements) == 1
        assert replacements[0].consumed_at is None


def test_tenant_role_matrix(postgres_client: TestClient) -> None:
    emails = [
        "matrix-admin-a@example.com",
        "matrix-bm-a@example.com",
        "matrix-analyst-a@example.com",
        "matrix-viewer-a@example.com",
        "matrix-admin-b@example.com",
        "matrix-both@example.com",
    ]
    for email in emails:
        register(postgres_client, email)

    tokens = {email: login(postgres_client, email) for email in emails}
    org_a = create_org(postgres_client, tokens[emails[0]], "MatrixA")
    org_b = create_org(postgres_client, tokens[emails[4]], "MatrixB")
    engine = create_engine(TEST_DATABASE_URL)

    user_ids: dict[str, uuid.UUID] = {}
    with Session(engine) as db:
        users = {u.email: u for u in db.scalars(select(User))}
        user_ids = {email: user.id for email, user in users.items()}
        roles = {
            emails[1]: OrganizationRole.BUILDING_MANAGER,
            emails[2]: OrganizationRole.ANALYST,
            emails[3]: OrganizationRole.VIEWER,
            emails[5]: OrganizationRole.ANALYST,
        }
        for email, role in roles.items():
            db.add(
                Membership(
                    user_id=users[email].id,
                    organization_id=uuid.UUID(org_a["id"]),
                    role=role,
                    status=MembershipStatus.ACTIVE,
                )
            )
        db.add(
            Membership(
                user_id=users[emails[5]].id,
                organization_id=uuid.UUID(org_b["id"]),
                role=OrganizationRole.VIEWER,
                status=MembershipStatus.ACTIVE,
            )
        )
        db.commit()

    viewer_org = postgres_client.get(
        f"/api/v1/organizations/{org_a['id']}",
        headers={"Authorization": f"Bearer {tokens[emails[3]]}"},
    )
    assert viewer_org.status_code == 200
    viewer_update = postgres_client.patch(
        f"/api/v1/organizations/{org_a['id']}",
        headers={"Authorization": f"Bearer {tokens[emails[3]]}"},
        json={"name": "Unauthorized"},
    )
    assert viewer_update.status_code == 403
    viewer_members = postgres_client.get(
        f"/api/v1/memberships/{org_a['id']}",
        headers={"Authorization": f"Bearer {tokens[emails[3]]}"},
    )
    assert viewer_members.status_code == 403

    bm_members = postgres_client.get(
        f"/api/v1/memberships/{org_a['id']}",
        headers={"Authorization": f"Bearer {tokens[emails[1]]}"},
    )
    assert bm_members.status_code == 403

    both_a = postgres_client.get(
        f"/api/v1/organizations/{org_a['id']}",
        headers={"Authorization": f"Bearer {tokens[emails[5]]}"},
    )
    both_b = postgres_client.get(
        f"/api/v1/organizations/{org_b['id']}",
        headers={"Authorization": f"Bearer {tokens[emails[5]]}"},
    )
    assert both_a.status_code == 200
    assert both_b.status_code == 200

    cross = postgres_client.get(
        f"/api/v1/organizations/{org_b['id']}",
        headers={"Authorization": f"Bearer {tokens[emails[1]]}"},
    )
    assert cross.status_code == 403

    with Session(engine) as db:
        viewer_membership = db.scalar(
            select(Membership).where(
                Membership.organization_id == uuid.UUID(org_a["id"]),
                Membership.user_id == user_ids[emails[3]],
            )
        )
        assert viewer_membership is not None
        viewer_membership.status = MembershipStatus.REMOVED
        db.commit()
    removed = postgres_client.get(
        f"/api/v1/organizations/{org_a['id']}",
        headers={"Authorization": f"Bearer {tokens[emails[3]]}"},
    )
    assert removed.status_code == 403

    with Session(engine) as db:
        org = db.get(Organization, uuid.UUID(org_a["id"]))
        assert org is not None
        org.is_active = False
        db.commit()
    inactive = postgres_client.get(
        f"/api/v1/organizations/{org_a['id']}",
        headers={"Authorization": f"Bearer {tokens[emails[0]]}"},
    )
    assert inactive.status_code == 404


def test_complete_role_permissions(postgres_client: TestClient) -> None:
    users = {
        "admin": "role-admin@example.com",
        "manager": "role-manager@example.com",
        "analyst": "role-analyst@example.com",
        "viewer": "role-viewer@example.com",
    }
    for email in users.values():
        register(postgres_client, email)
    tokens = {name: login(postgres_client, email) for name, email in users.items()}
    org = create_org(postgres_client, tokens["admin"], "RoleMatrix")
    engine = create_engine(TEST_DATABASE_URL)

    memberships: dict[str, Membership] = {}
    with Session(engine) as db:
        db_users = {user.email: user for user in db.scalars(select(User))}
        for name in ("manager", "analyst", "viewer"):
            membership = Membership(
                user_id=db_users[users[name]].id,
                organization_id=uuid.UUID(org["id"]),
                role={
                    "manager": OrganizationRole.BUILDING_MANAGER,
                    "analyst": OrganizationRole.ANALYST,
                    "viewer": OrganizationRole.VIEWER,
                }[name],
                status=MembershipStatus.ACTIVE,
            )
            db.add(membership)
            db.flush()
            memberships[name] = membership
        db.commit()
        memberships = {
            name: db.get(Membership, membership.id) for name, membership in memberships.items()
        }

    for name in ("manager", "analyst", "viewer"):
        assert (
            postgres_client.patch(
                f"/api/v1/organizations/{org['id']}",
                headers={"Authorization": f"Bearer {tokens[name]}"},
                json={"name": "No"},
            ).status_code
            == 403
        )
        assert (
            postgres_client.get(
                f"/api/v1/memberships/{org['id']}",
                headers={"Authorization": f"Bearer {tokens[name]}"},
            ).status_code
            == 403
        )

    target_id = memberships["viewer"].id
    for name in ("manager", "analyst", "viewer"):
        assert (
            postgres_client.patch(
                f"/api/v1/memberships/{org['id']}/{target_id}",
                headers={"Authorization": f"Bearer {tokens[name]}"},
                json={"role": "ADMINISTRATOR"},
            ).status_code
            == 403
        )
        assert (
            postgres_client.delete(
                f"/api/v1/memberships/{org['id']}/{target_id}",
                headers={"Authorization": f"Bearer {tokens[name]}"},
            ).status_code
            == 403
        )
    assert (
        postgres_client.patch(
            f"/api/v1/memberships/{org['id']}/{target_id}",
            headers={"Authorization": f"Bearer {tokens['admin']}"},
            json={"role": "ANALYST"},
        ).status_code
        == 200
    )

    with Session(engine) as db:
        admin_membership = db.scalar(
            select(Membership).where(
                Membership.organization_id == uuid.UUID(org["id"]),
                Membership.role == OrganizationRole.ADMINISTRATOR,
                Membership.status == MembershipStatus.ACTIVE,
            )
        )
        assert admin_membership is not None
        admin_membership_id = admin_membership.id
    self_promotion = postgres_client.patch(
        f"/api/v1/memberships/{org['id']}/{admin_membership_id}",
        headers={"Authorization": f"Bearer {tokens['admin']}"},
        json={"role": "VIEWER"},
    )
    assert self_promotion.status_code == 403

    sole_admin = postgres_client.get(
        f"/api/v1/organizations/{org['id']}",
        headers={"Authorization": f"Bearer {tokens['admin']}"},
    )
    assert sole_admin.status_code == 200
    assert (
        postgres_client.delete(
            f"/api/v1/memberships/{org['id']}/{admin_membership_id}",
            headers={"Authorization": f"Bearer {tokens['admin']}"},
        ).status_code
        == 403
    )


def test_removed_member_access_and_refresh(postgres_client: TestClient) -> None:
    register(postgres_client, "remove-admin@example.com")
    register(postgres_client, "remove-user@example.com")
    admin_token = login(postgres_client, "remove-admin@example.com")
    org = create_org(postgres_client, admin_token, "RemovalOrg")
    engine = create_engine(TEST_DATABASE_URL)

    with Session(engine) as db:
        user = db.scalar(select(User).where(User.email == "remove-user@example.com"))
        assert user is not None
        membership = Membership(
            user_id=user.id,
            organization_id=uuid.UUID(org["id"]),
            role=OrganizationRole.VIEWER,
            status=MembershipStatus.ACTIVE,
        )
        db.add(membership)
        db.commit()
        db.refresh(membership)
        membership_id = membership.id

    with TestClient(app) as removed_client:
        login_response = removed_client.post(
            "/api/v1/auth/login",
            json={"email": "remove-user@example.com", "password": "StrongPassword123!"},
        )
        assert login_response.status_code == 200
        removed_token = login_response.json()["access_token"]
        access = removed_client.get(
            f"/api/v1/organizations/{org['id']}",
            headers={"Authorization": f"Bearer {removed_token}"},
        )
        assert access.status_code == 200
        csrf = cookie_value(removed_client, "csrf_token")

        removed = postgres_client.delete(
            f"/api/v1/memberships/{org['id']}/{membership_id}",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert removed.status_code == 204

        denied = removed_client.get(
            f"/api/v1/organizations/{org['id']}",
            headers={"Authorization": f"Bearer {removed_token}"},
        )
        assert denied.status_code == 403
        refresh = removed_client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf})
        assert refresh.status_code == 401
