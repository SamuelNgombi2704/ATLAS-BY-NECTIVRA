# Testing

## Backend

- Unit test domain rules and conversions.
- Integration test PostgreSQL and migrations.
- API test authentication, authorization and tenant isolation.
- Verify CSV row errors and idempotency.

## Frontend

- Component tests for critical states.
- API contract/error-state tests.
- End-to-end tests for critical journeys once implemented.

## Required tenant tests

- Organization A cannot read Organization B buildings.
- Organization A cannot read Organization B consumption records.
- Organization/building identifiers cannot bypass authorization.
- Background operations preserve and verify tenant context.

## Foundation status

The foundation currently has one backend health test and a frontend shell test. Tenant, authentication and business-domain test suites remain future milestones.

## Milestone 2.1

Real-PostgreSQL tests cover refresh rotation/replay and cross-organization access when `TEST_DATABASE_URL` is configured. Run:

```powershell
$env:TEST_DATABASE_URL="postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas"
python -m pytest tests/test_identity_postgres.py
```

## Milestone 2.2

PostgreSQL tests include refresh expiry/revocation, concurrent refresh, replay-family behavior and the tenant role matrix. Frontend unit and Playwright suites run separately:

```powershell
cd frontend
npm test
npm run lint
npm run typecheck
npm run build
npx playwright test
```

Milestone 2.2.1 covers the role permission matrix, removal/access/refresh denial, refresh-family integrity and real-backend Playwright registration/organization switching/logout/removal journeys.

Portable Playwright fixture setup and CI prerequisites are documented in [E2E_TESTING.md](E2E_TESTING.md).

## Milestone 3 — Buildings

PostgreSQL tests cover building CRUD/archive/filtering, positive-number and year validation, cross-tenant denial and role permissions. Playwright includes a real-backend administrator building-registration journey.

## Milestone 4 — Consumption ingestion

Acceptance verification status: **ACCEPTED** (including Milestone 4.2 frontend acceptance).

### Backend verification (PostgreSQL)

- `tests/test_ingestion_postgres.py` covers:
  - Preview non-persistence, valid/invalid/duplicate row classification, empty CSV, missing headers, malformed CSV, unsupported metric types/values/units, negative values, and exact file-size (5 MiB) and row-count (5,000 rows) boundaries.
  - Commit workflow: partial-import invalid-row acknowledgement (`409` without acknowledgement, commit with acknowledgement), idempotent repeated commits, concurrent commits, database duplicate unique-constraint rejection, and failure rollback handling (`FAILED` status).
  - Authorization matrix (`ADMINISTRATOR`, `BUILDING_MANAGER`, `ANALYST`, `VIEWER`): preview/commit permitted for `ADMINISTRATOR` and `BUILDING_MANAGER`; denied (`403`) for `ANALYST` and `VIEWER`.
  - Cross-tenant denial (`404` when referencing another organization's building), organization-isolated import history, and OpenAPI contract coverage.

### Frontend acceptance verification (Milestone 4.2)

- **CSV preview** (`frontend/src/App.test.tsx`): valid, invalid, duplicate, empty preview (including empty-table message and hidden `Confirm import` button), preview loading state (`Generating preview...`, stale preview cleared), and API failures (JSON `detail` and non-JSON `502` fallback).
- **Commit workflow** (`frontend/src/App.test.tsx` + Playwright): inline `role="status"` success confirmation (replacing blocking `window.alert`), commit failure (`role="alert"`), repeated-submission prevention (`busyAction` + `submittingRef` guard, preview cleared after commit), and partial-import invalid-row acknowledgement sending `{ acknowledge_invalid_rows: true }`.
- **Authorization matrix** (`frontend/src/App.test.tsx`): verifies all four roles (`ADMINISTRATOR`, `BUILDING_MANAGER`, `ANALYST`, `VIEWER`) — upload/preview controls shown and restriction hidden for `ADMINISTRATOR` and `BUILDING_MANAGER`; restriction shown and upload/preview controls hidden for `ANALYST` and `VIEWER`.
- **Import history & organization isolation** (`frontend/src/App.test.tsx`): success, error (isolated from commit success), empty state (`No imports yet.` / pre-selection prompt), loading (`Loading import history...`), state reset on organization switch, and cancellation guard preventing stale cross-organization responses from overwriting the active organization.
- **Upload failure states** (`frontend/src/App.test.tsx`): unsupported non-CSV file, empty file, file exceeding 5 MiB, and preview upload/API failure.
- **Real-backend E2E** (`frontend/e2e/auth.spec.ts`): administrator previews and commits a consumption CSV against the live Docker Compose backend and PostgreSQL database.

### Final verification commands and results

```powershell
# Backend (from backend/)
$env:TEST_DATABASE_URL="postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas"
.venv\Scripts\python.exe -m pytest -v     # 17 passed, 1 warning (23.28s)
.venv\Scripts\python.exe -m ruff check .  # All checks passed
.venv\Scripts\python.exe -m mypy app      # Success: no issues found in 20 source files

# Frontend (from frontend/)
npm test                                  # 12 passed (12) (3.07s)
npm run lint                              # Passed
npm run typecheck                         # Passed
npm run build                             # Passed (dist/assets/index-BNYwSf3b.js 209.05 kB)
npx playwright test                       # 11 passed (20.7s)

# Infrastructure
docker compose ps                         # postgres (healthy), backend (healthy), frontend (up)
curl.exe http://localhost:8000/health           # {"status":"ok"} [200]
curl.exe http://localhost:8000/health/database  # {"status":"ok"} [200]
```

## Milestone 5.1 — Analytics backend foundation

Status: **READY FOR ACCEPTANCE** (foundation modules and index migration only; endpoints and frontend UI belong to Milestones 5.2–5.6).

- **Domain modules** (`backend/app/domains/analytics/`):
  - `schemas.py`: `TrendPeriod`, `MetricStatus`, `AggregationMethod`, canonical unit/aggregation maps (`kWh` / `m³` / `°C`, `SUM` / `SUM` / `AVG`), span limits, and validated models (`AnalyticsWindow`, `ComparisonWindow`, `MetricAggregate`, `PeriodBucket`, `IngestionQualitySummary`).
  - `repository.py`: parameterized PostgreSQL aggregation queries (`query_metric_aggregates`, `query_period_buckets` with `generate_series` + `LEFT JOIN`, `query_conflicting_timestamp_count`, `query_ingestion_quality`, `building_exists_in_org`). Uses `CAST(:measurement_type AS measurement_type)` for psycopg v3 enum typing and computes bucket boundaries in UTC `timestamp without time zone` space so PostgreSQL server timezone/DST cannot shift buckets.
  - `service.py`: UTC parsing, half-open `[from, to)` default 30-day window ending at `start_of_tomorrow_utc`, comparison-window validation, building ownership verification, exact `Decimal` quantization (6dp additive/min/max, 2dp temperature average), missing vs. zero vs. incomplete bucket classification, and conflict counting.
  - `router.py`: shared `analytics_router` shell (`/api/v1/organizations/{organization_id}/analytics`), `ANALYTICS_ROLES` (`ADMINISTRATOR`, `BUILDING_MANAGER`, `ANALYST`, `VIEWER`), `require_analytics_access`, and `map_analytics_errors` (`400` validation / `404` missing or cross-tenant building). No analytics HTTP endpoints are registered in Milestone 5.1.
- **Database migration**: `20241201_0006_analytics_index.py` (revision `202412010006`, revises `202412010005`) adds composite index `ix_consumption_readings_org_metric_time` on `consumption_readings (organization_id, measurement_type, timestamp)`. Verified upgrade, downgrade, and re-upgrade against PostgreSQL.
- **Conflict & boundary rules**:
  - Conflicting rows sharing `(building_id, measurement_type, timestamp)` with differing `value` are all included in aggregates and counted separately via `count_conflicting_timestamps`.
  - Temperature is never summed (`sum_value` is always `None`).
  - Missing periods emit `is_missing=True` and `value=None`; measured zero emits `is_missing=False` and `Decimal("0.000000")`; current/partial buckets emit `is_incomplete=True`.
  - `include_archived=True` is the default across foundation queries; `ingestion_quality` filters `import_batches.created_at` to `[from, to)`.

Run the Milestone 5.1 PostgreSQL foundation suite:

```powershell
cd backend
$env:TEST_DATABASE_URL="postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas"
.venv\Scripts\python.exe -m pytest tests/test_analytics_foundation_postgres.py -v
.venv\Scripts\python.exe -m pytest -v
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m mypy app
```

Verified results: `22 passed, 1 warning` (5 new analytics foundation tests + 17 regression tests), Ruff clean, strict `mypy` clean (25 source files).
