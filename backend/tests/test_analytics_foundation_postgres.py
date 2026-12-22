import hashlib
import os
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import get_db
from app.domains.analytics.router import map_analytics_errors, require_analytics_access
from app.domains.analytics.schemas import (
    AggregationMethod,
    MetricStatus,
    TrendPeriod,
)
from app.domains.analytics.service import (
    AnalyticsValidationError,
    BuildingNotFoundError,
    aggregate_metrics,
    compute_additive_change,
    count_conflicting_timestamps,
    fetch_ingestion_quality,
    fetch_period_buckets,
    resolve_comparison_window,
    resolve_window,
)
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

DATABASE_URL = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas",
)
BACKEND_DIR = Path(__file__).resolve().parents[1]
INDEX_NAME = "ix_consumption_readings_org_metric_time"


@pytest.fixture(scope="module")
def pg_engine():
    try:
        engine = create_engine(DATABASE_URL, pool_pre_ping=True)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable: {exc}")
    yield engine
    engine.dispose()


def _seed_org_and_building(
    db: Session,
    *,
    archived: bool = False,
) -> tuple[Organization, Building, ImportBatch]:
    suffix = uuid.uuid4().hex[:10]
    now = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    org = Organization(name=f"Analytics {suffix}", slug=f"analytics-{suffix}", is_active=True)
    db.add(org)
    db.flush()
    building = Building(
        organization_id=org.id,
        name=f"Building {suffix}",
        address_line1="10 Analytics Rd",
        city="Paris",
        postal_code="75001",
        country="France",
        building_type=BuildingType.OFFICE,
        archived_at=now if archived else None,
    )
    db.add(building)
    db.flush()
    batch = ImportBatch(
        organization_id=org.id,
        building_id=building.id,
        filename=f"{suffix}.csv",
        status=ImportStatus.COMMITTED,
        source_sha256=hashlib.sha256(suffix.encode()).hexdigest(),
        row_count=1,
        valid_count=1,
        invalid_count=0,
        duplicate_count=0,
        imported_count=1,
        summary={},
        created_at=datetime(2026, 3, 10, 8, 0, tzinfo=timezone.utc),
    )
    db.add(batch)
    db.flush()
    return org, building, batch


def _add_reading(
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


def test_index_migration_upgrade_and_downgrade(pg_engine) -> None:
    env = {**os.environ, "DATABASE_URL": DATABASE_URL}

    def run_alembic(*args: str) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=BACKEND_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stderr}"

    try:
        run_alembic("upgrade", "head")
        with pg_engine.connect() as conn:
            index_def = conn.scalar(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = :name"),
                {"name": INDEX_NAME},
            )
        assert index_def is not None
        assert '(organization_id, measurement_type, "timestamp")' in index_def

        run_alembic("downgrade", "202412010005")
        with pg_engine.connect() as conn:
            removed = conn.scalar(
                text("SELECT indexname FROM pg_indexes WHERE indexname = :name"),
                {"name": INDEX_NAME},
            )
        assert removed is None

        run_alembic("upgrade", "head")
        with pg_engine.connect() as conn:
            restored = conn.scalar(
                text("SELECT indexname FROM pg_indexes WHERE indexname = :name"),
                {"name": INDEX_NAME},
            )
        assert restored == INDEX_NAME
    finally:
        run_alembic("upgrade", "head")


def test_window_and_comparison_validation() -> None:
    now = datetime(2026, 12, 22, 15, 30, tzinfo=timezone.utc)
    default_window = resolve_window(None, None, now=now)
    assert default_window.to_ts == datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)
    assert default_window.from_ts == datetime(2026, 11, 23, 0, 0, tzinfo=timezone.utc)
    assert default_window.days == 30

    auto_cmp = resolve_comparison_window(default_window, None, None)
    assert auto_cmp.to_ts == default_window.from_ts
    assert auto_cmp.from_ts == datetime(2026, 10, 24, 0, 0, tzinfo=timezone.utc)
    assert auto_cmp.duration_mismatch is False

    mismatch_cmp = resolve_comparison_window(
        default_window, "2026-10-01T00:00:00Z", "2026-10-11T00:00:00Z"
    )
    assert mismatch_cmp.duration_mismatch is True

    with pytest.raises(AnalyticsValidationError):
        resolve_window("2026-03-02T00:00:00Z", "2026-03-02T00:00:00Z")
    with pytest.raises(AnalyticsValidationError):
        resolve_window("2025-01-01T00:00:00Z", "2026-06-01T00:00:00Z")
    with pytest.raises(AnalyticsValidationError):
        resolve_comparison_window(default_window, "2026-10-01T00:00:00Z", None)

    assert compute_additive_change(Decimal("10"), Decimal("0")) == (Decimal("10.000000"), None)
    assert compute_additive_change(Decimal("10"), None) == (None, None)
    assert compute_additive_change(Decimal("120"), Decimal("100")) == (Decimal("20.000000"), 20.0)


def test_aggregation_isolation_precision_archived_and_conflicts(pg_engine) -> None:
    with Session(pg_engine) as db:
        trans = db.begin()
        try:
            org_a, active_a, batch_a = _seed_org_and_building(db, archived=False)
            archived_a = Building(
                organization_id=org_a.id,
                name="Archived A",
                address_line1="11 Old Rd",
                city="Lyon",
                postal_code="69001",
                country="France",
                building_type=BuildingType.OFFICE,
                archived_at=datetime(2026, 3, 20, 0, 0, tzinfo=timezone.utc),
            )
            db.add(archived_a)
            db.flush()
            org_b, building_b, batch_b = _seed_org_and_building(db, archived=False)

            window = resolve_window("2026-03-01T00:00:00Z", "2026-03-04T00:00:00Z")

            # Exact lower bound included, exact upper bound excluded
            _add_reading(
                db,
                org_a.id,
                active_a.id,
                batch_a.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc),
                Decimal("0.100001"),
            )
            _add_reading(
                db,
                org_a.id,
                active_a.id,
                batch_a.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 3, 2, 12, 0, tzinfo=timezone.utc),
                Decimal("0.200002"),
            )
            # Conflicting value at exact same timestamp as 2026-03-02T12:00:00Z
            _add_reading(
                db,
                org_a.id,
                active_a.id,
                batch_a.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 3, 2, 12, 0, tzinfo=timezone.utc),
                Decimal("1.000000"),
            )
            # Boundary reading at exact upper bound (excluded)
            _add_reading(
                db,
                org_a.id,
                active_a.id,
                batch_a.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 3, 4, 0, 0, tzinfo=timezone.utc),
                Decimal("999.000000"),
            )
            # Archived building reading
            _add_reading(
                db,
                org_a.id,
                archived_a.id,
                batch_a.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 3, 3, 6, 0, tzinfo=timezone.utc),
                Decimal("5.000000"),
            )
            # Temperature readings (must never produce sum_value)
            _add_reading(
                db,
                org_a.id,
                active_a.id,
                batch_a.id,
                MeasurementType.TEMPERATURE,
                datetime(2026, 3, 1, 6, 0, tzinfo=timezone.utc),
                Decimal("18.000000"),
            )
            _add_reading(
                db,
                org_a.id,
                active_a.id,
                batch_a.id,
                MeasurementType.TEMPERATURE,
                datetime(2026, 3, 1, 18, 0, tzinfo=timezone.utc),
                Decimal("22.346000"),
            )
            # Measured zero water reading
            _add_reading(
                db,
                org_a.id,
                active_a.id,
                batch_a.id,
                MeasurementType.WATER,
                datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc),
                Decimal("0.000000"),
            )
            # Cross-tenant org B reading (must never leak into org A)
            _add_reading(
                db,
                org_b.id,
                building_b.id,
                batch_b.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc),
                Decimal("500.000000"),
            )
            db.flush()

            all_metrics = aggregate_metrics(db, org_a.id, window, include_archived=True)
            elec = all_metrics[MeasurementType.ELECTRICITY]
            assert elec.status == MetricStatus.HAS_DATA
            assert elec.aggregation == AggregationMethod.SUM
            assert elec.reading_count == 4
            assert elec.sum_value == Decimal("6.300003")
            assert elec.days_with_data == 3

            # Exclude archived building
            active_only = aggregate_metrics(
                db,
                org_a.id,
                window,
                measurement_type=MeasurementType.ELECTRICITY,
                include_archived=False,
            )
            assert active_only[MeasurementType.ELECTRICITY].reading_count == 3
            assert active_only[MeasurementType.ELECTRICITY].sum_value == Decimal("1.300003")

            # Temperature is never summed
            temp = all_metrics[MeasurementType.TEMPERATURE]
            assert temp.aggregation == AggregationMethod.AVG
            assert temp.sum_value is None
            assert temp.avg_value == Decimal("20.17")
            assert temp.min_value == Decimal("18.000000")
            assert temp.max_value == Decimal("22.346000")

            # Measured zero remains zero (HAS_DATA, not None)
            water = all_metrics[MeasurementType.WATER]
            assert water.status == MetricStatus.HAS_DATA
            assert water.sum_value == Decimal("0.000000")
            assert water.zero_value_count == 1

            # Conflict detection counts distinct (building, metric, timestamp) with > 1 row
            assert (
                count_conflicting_timestamps(
                    db, org_a.id, window, measurement_type=MeasurementType.ELECTRICITY
                )
                == 1
            )
            assert (
                count_conflicting_timestamps(
                    db, org_b.id, window, measurement_type=MeasurementType.ELECTRICITY
                )
                == 0
            )

            # Cross-tenant building filter rejected
            with pytest.raises(BuildingNotFoundError):
                aggregate_metrics(db, org_a.id, window, building_id=building_b.id)
        finally:
            trans.rollback()


def test_buckets_utc_invariance_missing_zero_incomplete_and_empty(pg_engine) -> None:
    with Session(pg_engine) as db:
        trans = db.begin()
        try:
            # Force non-UTC session timezone to prove bucket boundaries remain UTC-invariant
            db.execute(text("SET LOCAL TIME ZONE 'America/New_York'"))
            org, building, batch = _seed_org_and_building(db)

            # Empty dataset returns NO_DATA (never zero)
            empty_window = resolve_window("2026-01-01T00:00:00Z", "2026-01-04T00:00:00Z")
            empty_agg = aggregate_metrics(db, org.id, empty_window)
            for metric in MeasurementType:
                assert empty_agg[metric].status == MetricStatus.NO_DATA
                assert empty_agg[metric].sum_value is None
                assert empty_agg[metric].avg_value is None

            # Seed daily readings: day 1 measured zero, day 2 missing, day 3 value + incomplete
            _add_reading(
                db,
                org.id,
                building.id,
                batch.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 3, 1, 0, 30, tzinfo=timezone.utc),
                Decimal("0.000000"),
            )
            _add_reading(
                db,
                org.id,
                building.id,
                batch.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 3, 3, 2, 0, tzinfo=timezone.utc),
                Decimal("42.500000"),
            )
            # ISO week boundary: 2026-03-01 is Sunday (ISO week W09); 2026-03-02 is Monday (W10)
            _add_reading(
                db,
                org.id,
                building.id,
                batch.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 3, 1, 23, 59, 59, tzinfo=timezone.utc),
                Decimal("10.000000"),
            )
            # Monthly boundary: Jan vs Feb
            _add_reading(
                db,
                org.id,
                building.id,
                batch.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 1, 31, 23, 0, tzinfo=timezone.utc),
                Decimal("7.000000"),
            )
            _add_reading(
                db,
                org.id,
                building.id,
                batch.id,
                MeasurementType.ELECTRICITY,
                datetime(2026, 2, 28, 23, 0, tzinfo=timezone.utc),
                Decimal("8.000000"),
            )
            db.flush()

            daily_window = resolve_window("2026-03-01T00:00:00Z", "2026-03-04T00:00:00Z")
            now_mid_day3 = datetime(2026, 3, 3, 12, 0, tzinfo=timezone.utc)
            daily = fetch_period_buckets(
                db,
                org.id,
                MeasurementType.ELECTRICITY,
                TrendPeriod.DAILY,
                daily_window,
                building_id=building.id,
                now=now_mid_day3,
            )
            assert len(daily) == 3
            assert daily[0].period_start == datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc)
            assert daily[0].is_missing is False
            assert daily[0].value == Decimal("10.000000")
            assert daily[0].is_incomplete is False
            assert daily[1].is_missing is True
            assert daily[1].value is None
            assert daily[1].is_incomplete is False
            assert daily[2].is_missing is False
            assert daily[2].value == Decimal("42.500000")
            assert daily[2].is_incomplete is True

            # ISO weekly buckets: 2026-02-23 (Mon) and 2026-03-02 (Mon)
            weekly_window = resolve_window("2026-02-23T00:00:00Z", "2026-03-09T00:00:00Z")
            weekly = fetch_period_buckets(
                db,
                org.id,
                MeasurementType.ELECTRICITY,
                TrendPeriod.WEEKLY,
                weekly_window,
                now=datetime(2026, 4, 1, 0, 0, tzinfo=timezone.utc),
            )
            assert len(weekly) == 2
            assert weekly[0].period_start == datetime(2026, 2, 23, 0, 0, tzinfo=timezone.utc)
            assert weekly[0].value == Decimal("18.000000")  # Feb 28 (8) + Mar 1 Sun (10)
            assert weekly[1].period_start == datetime(2026, 3, 2, 0, 0, tzinfo=timezone.utc)
            assert weekly[1].value == Decimal("42.500000")

            # Monthly buckets: Jan, Feb, Mar
            monthly_window = resolve_window("2026-01-01T00:00:00Z", "2026-04-01T00:00:00Z")
            monthly = fetch_period_buckets(
                db,
                org.id,
                MeasurementType.ELECTRICITY,
                TrendPeriod.MONTHLY,
                monthly_window,
                now=datetime(2026, 5, 1, 0, 0, tzinfo=timezone.utc),
            )
            assert [b.period_start.month for b in monthly] == [1, 2, 3]
            assert [b.value for b in monthly] == [
                Decimal("7.000000"),
                Decimal("8.000000"),
                Decimal("52.500000"),
            ]

            # Ingestion quality window scoping
            outside_batch = ImportBatch(
                organization_id=org.id,
                building_id=building.id,
                filename="outside.csv",
                status=ImportStatus.FAILED,
                source_sha256=hashlib.sha256(b"outside").hexdigest(),
                row_count=5,
                valid_count=0,
                invalid_count=5,
                duplicate_count=0,
                imported_count=0,
                summary={},
                created_at=datetime(2026, 1, 15, 0, 0, tzinfo=timezone.utc),
            )
            db.add(outside_batch)
            db.flush()
            in_march = fetch_ingestion_quality(
                db,
                org.id,
                resolve_window("2026-03-01T00:00:00Z", "2026-04-01T00:00:00Z"),
            )
            assert in_march.batch_count == 1
            assert in_march.committed_batch_count == 1
            assert in_march.failed_batch_count == 0
        finally:
            trans.rollback()


def test_analytics_access_roles_and_error_mapping(pg_engine) -> None:
    SessionLocal = sessionmaker(bind=pg_engine)
    probe_app = FastAPI()

    @probe_app.get("/api/v1/organizations/{organization_id}/analytics/_probe")
    def probe(
        organization_id: uuid.UUID,
        building_id: uuid.UUID | None = None,
        from_ts: str | None = None,
        to_ts: str | None = None,
        context: tuple[Organization, Membership] = Depends(require_analytics_access),
        db: Session = Depends(get_db),
    ) -> dict[str, str]:
        with map_analytics_errors():
            window = resolve_window(from_ts, to_ts)
            aggregate_metrics(db, context[0].id, window, building_id=building_id)
        return {"role": context[1].role.value}

    def override_db():
        with SessionLocal() as db:
            yield db

    probe_app.dependency_overrides[get_db] = override_db
    created_org_ids: list[uuid.UUID] = []
    created_user_ids: list[uuid.UUID] = []
    try:
        with SessionLocal() as db:
            org_a, building_a, _ = _seed_org_and_building(db)
            org_b, building_b, _ = _seed_org_and_building(db)
            org_a_id = org_a.id
            building_a_id = building_a.id
            building_b_id = building_b.id
            created_org_ids.extend([org_a_id, org_b.id])

            tokens: dict[str, str] = {}
            role_defs = [
                ("admin", OrganizationRole.ADMINISTRATOR, MembershipStatus.ACTIVE),
                ("manager", OrganizationRole.BUILDING_MANAGER, MembershipStatus.ACTIVE),
                ("analyst", OrganizationRole.ANALYST, MembershipStatus.ACTIVE),
                ("viewer", OrganizationRole.VIEWER, MembershipStatus.ACTIVE),
                ("removed", OrganizationRole.ANALYST, MembershipStatus.REMOVED),
            ]
            for label, role, status_val in role_defs:
                user = User(
                    email=f"{label}-{uuid.uuid4().hex[:8]}@example.com",
                    password_hash=hash_password("StrongPassword123!"),
                    first_name=label,
                    last_name="Tester",
                    is_active=True,
                )
                db.add(user)
                db.flush()
                created_user_ids.append(user.id)
                db.add(
                    Membership(
                        user_id=user.id,
                        organization_id=org_a.id,
                        role=role,
                        status=status_val,
                    )
                )
                tokens[label] = create_access_token(user.id)
            outsider = User(
                email=f"outsider-{uuid.uuid4().hex[:8]}@example.com",
                password_hash=hash_password("StrongPassword123!"),
                first_name="Out",
                last_name="Sider",
                is_active=True,
            )
            db.add(outsider)
            db.flush()
            created_user_ids.append(outsider.id)
            tokens["outsider"] = create_access_token(outsider.id)
            db.commit()

        with TestClient(probe_app) as client:
            base = f"/api/v1/organizations/{org_a_id}/analytics/_probe"
            assert client.get(base).status_code == 401
            for label in ("admin", "manager", "analyst", "viewer"):
                resp = client.get(base, headers={"Authorization": f"Bearer {tokens[label]}"})
                assert resp.status_code == 200
            for label in ("removed", "outsider"):
                resp = client.get(base, headers={"Authorization": f"Bearer {tokens[label]}"})
                assert resp.status_code == 403
            # Cross-tenant building_id returns 404
            cross = client.get(
                f"{base}?building_id={building_b_id}",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
            )
            assert cross.status_code == 404
            # Invalid date range returns 400
            bad = client.get(
                f"{base}?from_ts=2026-04-01T00:00:00Z&to_ts=2026-03-01T00:00:00Z",
                headers={"Authorization": f"Bearer {tokens['admin']}"},
            )
            assert bad.status_code == 400
            # Own building succeeds
            own = client.get(
                f"{base}?building_id={building_a_id}",
                headers={"Authorization": f"Bearer {tokens['viewer']}"},
            )
            assert own.status_code == 200
    finally:
        with SessionLocal() as db:
            for oid in created_org_ids:
                db.execute(text("DELETE FROM organizations WHERE id = :id"), {"id": oid})
            for uid in created_user_ids:
                db.execute(text("DELETE FROM users WHERE id = :id"), {"id": uid})
            db.commit()
