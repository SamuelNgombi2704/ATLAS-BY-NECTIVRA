# Milestone 5 — Consumption Analytics: Technical Specification & Implementation Plan

> **Status**: Milestone 5.1 (Analytics Backend Foundation) implemented and verified (**ready for acceptance**).
>
> **Prerequisite**: Milestone 4 (Consumption Data Ingestion) is formally complete, committed (`ab5cf79`, `f054802`), and pushed to `origin/master`.
>
> **Current Alembic head (pre-5.1)**: `202412010005` (`backend/alembic/versions/20241201_0005_ingestion.py`). Milestone 5.1 introduces `202412010006`.
>
> **Scope**: Backend analytics foundation and composite index migration (`docs/MILESTONE5_CONSUMPTION_ANALYTICS_PROPOSAL.md` stays synchronized with settled decisions). Endpoints (`overview`, `trends`, `buildings`, `data-quality`) and frontend dashboard remain subsequent phases (5.2–5.6).

---

## 1. Repository Audit Findings

Verified directly against the repository at `HEAD` (`f054802`):

| Area | Actual State | Impact on Milestone 5 |
| --- | --- | --- |
| **Backend stack** | FastAPI `0.115.6`, SQLAlchemy `2.0.36`, Alembic `1.14.0`, `psycopg[binary]` `3.2.3`, Pydantic Settings `2.7.1`, Python `3.12` (CI) / `3.13.3` (local venv), `mypy --strict`, `ruff` (`E`, `F`, `I`, line length `100`). | Modular monolith domain under `backend/app/domains/analytics/`. No new backend dependencies required. |
| **Core tables** | `organizations`, `users`, `memberships`, `refresh_sessions`, `refresh_token_families`, `buildings`, `import_batches`, `import_preview_rows`, `consumption_readings`. | Reuse existing tables directly. No redundant analytics tables, materialized views, Redis, or workers. |
| **Organization timezone** | `Organization` has **no** `timezone` column (`id`, `name`, `slug`, `description`, `is_active`, `created_at`, `updated_at`). | All Milestone 5 period boundaries and grouping **MUST** operate in **UTC** (matching `TIMESTAMPTZ` storage). Org-level display timezone is explicitly deferred. |
| **`consumption_readings` indexes** | Single-column indexes on `organization_id`, `building_id`, `import_id`, plus unique index `uq_consumption_reading_identity` on `(organization_id, building_id, measurement_type, timestamp, value, unit)`. | Single-building time queries can use `uq_consumption_reading_identity`, but **org-wide** `(organization_id, measurement_type, timestamp)` queries lack a composite index. Add one justified composite index in Milestone 5.1. |
| **Duplicate / collision caveat** | `uq_consumption_reading_identity` includes `value` and `unit`. Two rows can share `(organization_id, building_id, measurement_type, timestamp)` if their `value` differs. | Aggregation sums/averages all persisted rows; Data Quality detects and reports conflicting same-timestamp readings. |
| **Ingestion unit check finding** | In `backend/app/domains/ingestion/router.py` (`canonical_unit`), the `or normalized.lower() in {"kwh", "m3", "m³", "c", "°c"}` branch permits a cross-metric unit string to be mapped to the metric's canonical unit during ingestion. | Out of Milestone 5 scope to modify ingestion, but flagged as an audit risk. Analytics queries should filter explicitly on the expected canonical unit (`kWh`, `m³`, `°C`) or assert consistency in tests. |
| **Meter / cadence metadata** | No `meters` or `sensors` table and no `expected_frequency` column exist on `buildings`. | Do **not** fabricate expected reading counts or claim sub-period sensor readings are missing. Missing-period detection operates strictly on requested calendar buckets (`daily`, `weekly`, `monthly`) and explicit gap analysis. |
| **Buildings `archived_at`** | `buildings.archived_at` is nullable (`TIMESTAMPTZ`). `GET /buildings` excludes archived buildings by default (`include_archived=false`). | Analytics endpoints accept `include_archived: bool = true` by default so historical consumption for later-archived buildings is not silently dropped and `overview` totals reconcile with `buildings` totals. |
| **Frontend stack** | React `18.3.1`, TypeScript `~5.7.2`, Vite `6.0.3`, Tailwind CSS `v4.3.5`, `react-router-dom` `7.1.1`. **No charting library installed.** | Use lightweight, accessible, dependency-free inline SVG charts paired with clean HTML data tables. |
| **Frontend layout & nav** | All views currently live in `frontend/src/App.tsx` (`670` lines). Sidebar already contains a hidden placeholder `<span className="app-nav-item app-nav-disabled">Analytics <small>Upcoming</small></span>` (`styles.css:74`), and mobile `.app-nav` uses `grid-template-columns: repeat(3, 1fr)` (`styles.css:150`). | Extract Milestone 5 UI into `frontend/src/analytics/` instead of growing `App.tsx`. Enable the nav link and update mobile grid to `repeat(4, 1fr)`. |
| **CI workflow** | `.github/workflows/ci.yml` triggers on `push` to `main` (while local branch is `master`), runs backend pytest/ruff/mypy + frontend test/lint/typecheck/build, and does **not** run Playwright E2E. | Flag branch-name mismatch (`main` vs `master`) as a CI risk; keep Playwright real-backend execution documented and runnable locally. |
| **Docker Compose** | `backend` bind-mounts `./backend:/app`; `frontend` uses `COPY . .` (no bind mount). | Rebuild the `frontend` container (`docker compose up -d --build frontend`) after frontend changes before running Playwright against `http://localhost:5173`. |

---

## 2. Product Objectives & Explicit Exclusions

### Objectives
Transform persisted, organization-scoped `consumption_readings` into reproducible, unit-consistent operational views answering:
1. How much electricity (`kWh`) and water (`m³`) were consumed in a period, and how does that compare to the preceding equivalent period?
2. What were the average, minimum, and maximum recorded temperatures (`°C`)?
3. How does consumption evolve daily, weekly, and monthly (in UTC), including which periods have no recorded readings?
4. How do buildings compare over the same date range, alongside each building's data coverage so incomplete datasets are never presented as misleading rankings?
5. How complete, fresh, and consistent is the organization's or building's data?

### Explicitly Excluded (Non-Goals)
- Predictive AI, forecasting, or simulated savings.
- Anomaly detection or automated anomaly alerts (future Milestone 6+).
- Invented performance scores, energy ratings, or industry benchmarks.
- Cross-organization aggregation or global admin dashboards.
- Redis, background workers, materialized views, TimescaleDB, or microservices.
- Fabricated zeros for missing periods or inferred sensor cadences.
- New ingestion features or modifications to existing CSV import endpoints.

---

## 3. Existing Data Model Assessment

### Tables Used by Analytics (Read-Only)
1. **`consumption_readings`** (`20241201_0005_ingestion.py`):
   - `id` (`UUID`, PK)
   - `organization_id` (`UUID`, FK → `organizations.id` `ON DELETE CASCADE`, indexed)
   - `building_id` (`UUID`, FK → `buildings.id` `ON DELETE CASCADE`, indexed)
   - `import_id` (`UUID`, FK → `import_batches.id` `ON DELETE RESTRICT`, indexed)
   - `measurement_type` (`measurement_type` enum: `ELECTRICITY`, `WATER`, `TEMPERATURE`)
   - `timestamp` (`TIMESTAMPTZ`, UTC)
   - `value` (`NUMERIC(20, 6)`) — check constraint `ck_consumption_nonnegative`: `value >= 0 OR measurement_type = 'TEMPERATURE'`
   - `unit` (`VARCHAR(20)`) — canonical values: `'kWh'`, `'m³'`, `'°C'`
   - `created_at` (`TIMESTAMPTZ`)
2. **`buildings`** (`20241201_0004_buildings.py`):
   - Used for building metadata (`id`, `name`, `city`, `building_type`, `surface_area_m2`, `archived_at`) and strict ownership verification (`organization_id`).
3. **`import_batches`** (`20241201_0005_ingestion.py`):
   - Used read-only in **Data Quality** to surface batch-level invalid/duplicate row counts and failed import counts for the selected scope (`organization_id`, optional `building_id`, optional date filter on `created_at`).
   - Note: `import_preview_rows` is **not** scanned across whole history for basic analytics; pre-aggregated counters (`row_count`, `valid_count`, `invalid_count`, `duplicate_count`, `imported_count`) already live on `import_batches`.

### Precision & Unit Policy
- PostgreSQL computes `SUM`, `AVG`, `MIN`, and `MAX` on `NUMERIC(20, 6)`.
- Responses serialize decimal measurements as **JSON strings** (matching Pydantic v2 behavior already used by `PreviewRow.value` in `backend/app/domains/ingestion/schemas.py`), avoiding IEEE-754 floating-point rounding drift.
  - Totals (`total`, `previous_total`, `absolute_change`): exact `NUMERIC` rounded to `6` decimal places (or exact database precision trimmed consistently — standardize on `Decimal.quantize(Decimal("0.000001"))` or preserve PostgreSQL numeric scale; recommend `round(..., 6)` formatted without scientific notation).
  - Averages (`average`): quantized to `2` decimal places for temperature (`°C`) and `6` decimal places for energy/water intensity if ever added.
  - `percentage_change`: `float | None` rounded to `2` decimal places (for display ratios only), `null` when `previous_total` is `null` or `0`.
  - `coverage_ratio`: `float` in `[0.0, 1.0]` rounded to `4` decimal places (`periods_with_data / total_periods`).
- Canonical units per measurement type (constants shared with `ingestion`):
  - `ELECTRICITY` → `"kWh"` (additive: `SUM`)
  - `WATER` → `"m³"` (additive: `SUM`)
  - `TEMPERATURE` → `"°C"` (intensive/state: `AVG`, `MIN`, `MAX` — **never `SUM`**)

---

## 4. Technical Architecture

Follow the existing modular monolith convention inside `backend/app/domains/analytics/`:

```text
backend/app/domains/analytics/
├── __init__.py
├── schemas.py        # Pydantic v2 request/response models & enums
├── repository.py     # Pure SQLAlchemy Core/ORM PostgreSQL aggregation queries
├── service.py        # Business rules: date windows, comparisons, coverage, reconciliation
└── router.py         # FastAPI router mounted at /api/v1/organizations/{organization_id}/analytics
```

Mount `analytics_router` in `backend/app/main.py` alongside `auth_router`, `organization_router`, `membership_router`, `building_router`, and `ingestion_router`.

### Separation of Responsibilities
- **`router.py`**: Parses/validates query parameters, resolves `(organization, membership)` via `require_organization(set(OrganizationRole))`, invokes `service.py`, returns typed Pydantic schemas. Zero SQL.
- **`service.py`**: Validates date ranges and maximum spans, validates optional `building_id` ownership (returning `404` if missing or owned by another organization), computes comparison windows, reconciles missing periods from `generate_series` output, builds status classifications (`NO_DATA`, `PARTIAL`, `COMPLETE`).
- **`repository.py`**: Executes parameterized PostgreSQL aggregation queries strictly filtered by `organization_id`. Never loads raw reading rows into Python memory for aggregation.

### Frontend Module Structure
```text
frontend/src/analytics/
├── types.ts              # TypeScript interfaces mirroring Pydantic OpenAPI schemas
├── api.ts                # Typed fetch helpers reusing Atlas auth/refresh/CSRF helper
├── format.ts             # Decimal/unit/UTC period/missing-data formatters
├── TrendChart.tsx        # Dependency-free accessible inline SVG bar/line chart (gaps preserved)
└── AnalyticsPage.tsx     # Filters + Overview, Trends, Buildings, Data Quality sections
```

Extract or share the existing `api()` fetch helper from `App.tsx` (without changing its behavior) into `frontend/src/lib/api.ts` only during Milestone 5.6, or pass it cleanly to avoid duplicating refresh/CSRF logic.

---

## 5. Time Window, Period & Aggregation Rules

### 5.1 Half-Open UTC Date Ranges
- All API date-range parameters are **UTC timestamps** (`ISO 8601` `TIMESTAMPTZ` or `YYYY-MM-DD`).
- **Range convention**: Half-open interval **`[from, to)`** — `timestamp >= from AND timestamp < to`.
  - Why: prevents double-counting readings sitting exactly on midnight / month / period boundaries and makes adjacent periods (`[d1, d2)` and `[d2, d3)`) partition cleanly.
  - If caller supplies a date-only string `YYYY-MM-DD`, normalize `from` to `YYYY-MM-DDT00:00:00Z` and reject ambiguous naive datetime strings without offset? Standard rule: accept timezone-aware ISO 8601 datetimes and `YYYY-MM-DD` dates; treat naive datetimes as UTC (matching `ingestion/router.py:parse_timestamp` behavior) **and** echo normalized UTC `from` / `to` back in every response.
  - **Default window** (when `from`/`to` omitted): last **30 complete UTC days** ending at the start of the current UTC day (`[today_utc - 30d, today_utc)`), or if only `to` is omitted, default `to` to `now_utc` rounded up to the next UTC midnight? Better: **explicitly deterministic** default — `to = start_of_tomorrow_utc` (`today_utc + 1d`, including today's readings with `is_incomplete: true` for the current period) and `from = to - 30 days`. Document both echoed fields in `window`.
  - Validation constraints:
    - `from < to` (otherwise `400 Bad Request`).
    - Maximum span per endpoint (see Section 6).

### 5.2 Period Bucketing (`daily` | `weekly` | `monthly`)
Executed in PostgreSQL with explicit UTC timezone:
- `daily`: `date_trunc('day', timestamp AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'` — bucket starts `00:00:00Z`, width 1 calendar day.
- `weekly`: `date_trunc('week', timestamp AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'` — **ISO-8601 week** starting **Monday `00:00:00Z`**, width 7 days.
- `monthly`: `date_trunc('month', timestamp AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'` — **calendar month** starting **1st of month `00:00:00Z`**.

### 5.3 Previous-Period Comparison
- If `compare_from` and `compare_to` are **both omitted**:
  - Compute the immediately preceding window of identical duration:
    - `duration = to - from`
    - `compare_to = from`
    - `compare_from = from - duration`
- If **only one** of `compare_from`/`compare_to` is provided → `400 Bad Request` (`"Both compare_from and compare_to must be provided together"`).
- If both are provided:
  - Must satisfy `compare_from < compare_to` and maximum span limit.
  - Warn via `comparison_duration_mismatch: bool` (true when `(compare_to - compare_from) != (to - from)`) so UI never presents unequal spans as apples-to-apples.
- Calculation for additive metrics (`ELECTRICITY`, `WATER`):
  - `total`: `Decimal | null` (`null` when `reading_count == 0`, **`0.000000`** when readings exist and sum to zero!).
  - `previous_total`: `Decimal | null` (`null` when `previous_reading_count == 0`).
  - `absolute_change`: `total - previous_total` when both are non-null, else `null`.
  - `percentage_change`: `round(float((total - previous_total) / previous_total * 100), 2)` when `total is not None and previous_total is not None and previous_total > 0`, else `null`.
- Calculation for intensive metric (`TEMPERATURE`):
  - `average`, `min`, `max`: `Decimal | null` (`null` when `reading_count == 0`).
  - `previous_average`: `Decimal | null` (`null` when `previous_reading_count == 0`).
  - `average_delta`: `average - previous_average` when both non-null, else `null`.
  - **No `total` and no `percentage_change`** for temperature (percentage change in °C is physically meaningless because 0 °C is arbitrary).

### 5.4 Missing vs. Zero vs. Incomplete Classification
Every bucket/summary distinguishes all five states explicitly:

| State | Definition | API Representation |
| --- | --- | --- |
| **No readings** | `reading_count == 0` in the entire requested scope/window | `total: null`, `average: null`, `status: "NO_DATA"` |
| **Zero consumption** | `reading_count > 0` and all values sum to `0` (`ELECTRICITY` / `WATER`) | `total: "0.000000"`, `status: "HAS_DATA"` |
| **Missing period** | Calendar bucket inside `[from, to)` has `reading_count == 0` | Bucket emitted with `is_missing: true`, `reading_count: 0`, `value/total/average: null` |
| **Incomplete period** | Current UTC calendar bucket where `bucket_end > now_utc` (period has not finished yet) OR partial overlap with `[from, to)` where `bucket_start < from` or `bucket_end > to` | Bucket emitted with `is_incomplete: true` |
| **Invalid / rejected rows** | Rows rejected during CSV preview (not inserted into `consumption_readings`) | Reported separately via `ingestion_quality` counts from `import_batches` |

---

## 6. API Endpoint Specifications

All routes live under:
`/api/v1/organizations/{organization_id}/analytics`

### Common Authorization & Tenant Isolation Rules
- **Authentication**: `Authorization: Bearer <access_token>` (via `get_current_user`).
- **Tenant & membership check**: `Depends(require_organization(set(OrganizationRole)))`.
  - Inactive/unknown `organization_id` → `404 Organization not found`.
  - User not an active member → `403 Organization access denied`.
  - Permitted roles: **`ADMINISTRATOR`**, **`BUILDING_MANAGER`**, **`ANALYST`**, **`VIEWER`** (all read-only; no mutations).
- **Building ownership check** (whenever `building_id` is passed):
  - Query `buildings` with `WHERE id = :building_id AND organization_id = :organization_id`.
  - Not found or owned by another organization → `404 Building not found` (never leak existence of another tenant's building).
- **Common error responses** (all 4 endpoints):
  - `400 Bad Request`: invalid date ordering (`from >= to`), unpaired compare params, range exceeds cap, unsupported combinations.
  - `401 Unauthorized`: missing/invalid/expired access token.
  - `403 Forbidden`: user lacks active membership in `organization_id`.
  - `404 Not Found`: organization not found/inactive, or `building_id` not found in organization.
  - `422 Unprocessable Entity`: malformed UUID, invalid enum value, invalid query type.

---

### Endpoint 1: `GET /api/v1/organizations/{organization_id}/analytics/overview`

1. **Method & Path**: `GET /api/v1/organizations/{organization_id}/analytics/overview`
2. **Required Permissions**: Any active member (`ADMINISTRATOR`, `BUILDING_MANAGER`, `ANALYST`, `VIEWER`).
3. **Query Parameters**:
   - `building_id: UUID | None = None` (optional filter to one building)
   - `from: datetime | date | None = None` (alias `from_ts` in Python; query param name `from`)
   - `to: datetime | date | None = None` (query param name `to`)
   - `compare_from: datetime | date | None = None`
   - `compare_to: datetime | date | None = None`
   - `include_archived: bool = True`
4. **Validation Constraints**:
   - `from < to`; max window span **366 days** (`> 366d` → `400`).
   - `compare_from` and `compare_to` must be both present or both omitted; if present, `compare_from < compare_to` and span ≤ 366 days.
5. **Response Schema (`AnalyticsOverviewResponse`)**:
```json
{
  "organization_id": "uuid",
  "building_id": "uuid | null",
  "timezone": "UTC",
  "include_archived": true,
  "window": {
    "from": "2026-11-22T00:00:00Z",
    "to": "2026-12-22T00:00:00Z",
    "days": 30
  },
  "comparison_window": {
    "from": "2026-10-23T00:00:00Z",
    "to": "2026-11-22T00:00:00Z",
    "days": 30,
    "duration_mismatch": false
  },
  "electricity": {
    "measurement_type": "ELECTRICITY",
    "unit": "kWh",
    "status": "HAS_DATA | NO_DATA",
    "total": "12450.500000",
    "reading_count": 720,
    "previous_total": "11800.000000",
    "previous_reading_count": 720,
    "absolute_change": "650.500000",
    "percentage_change": 5.51,
    "days_with_data": 30,
    "total_days": 30,
    "coverage_ratio": 1.0,
    "first_timestamp": "2026-11-22T00:00:00Z",
    "last_timestamp": "2026-12-21T23:00:00Z"
  },
  "water": {
    "measurement_type": "WATER",
    "unit": "m³",
    "status": "NO_DATA",
    "total": null,
    "reading_count": 0,
    "previous_total": null,
    "previous_reading_count": 0,
    "absolute_change": null,
    "percentage_change": null,
    "days_with_data": 0,
    "total_days": 30,
    "coverage_ratio": 0.0,
    "first_timestamp": null,
    "last_timestamp": null
  },
  "temperature": {
    "measurement_type": "TEMPERATURE",
    "unit": "°C",
    "status": "HAS_DATA | NO_DATA",
    "average": "20.45",
    "min": "16.200000",
    "max": "24.800000",
    "reading_count": 360,
    "previous_average": "19.80",
    "previous_reading_count": 360,
    "average_delta": "0.65",
    "days_with_data": 15,
    "total_days": 30,
    "coverage_ratio": 0.5,
    "first_timestamp": "2026-12-01T00:00:00Z",
    "last_timestamp": "2026-12-15T23:00:00Z"
  }
}
```
6. **Error Responses**: `400`, `401`, `403`, `404`, `422` (see common rules).
7. **Aggregation Logic**:
   - Single pass per window using conditional aggregates (`FILTER (WHERE ...)`): `SUM` for `ELECTRICITY`/`WATER`, `AVG`/`MIN`/`MAX` for `TEMPERATURE`, `COUNT(*)`, `COUNT(DISTINCT date_trunc('day', timestamp AT TIME ZONE 'UTC'))`, `MIN(timestamp)`, `MAX(timestamp)`.
   - `total_days = max(1, math.ceil((to - from).total_seconds() / 86400))` — counts calendar days touched in `[from, to)`.
   - `previous` period computed with the exact same query on `[compare_from, compare_to)` (or merged in one SQL statement with two `FILTER` predicates).
8. **Database Queries**: **1** aggregated SQL query joining `consumption_readings` with `buildings` (when `include_archived=false`), returning at most 3 rows (one per `measurement_type`). Zero N+1.
9. **Tenant Isolation**: Mandatory `WHERE cr.organization_id = :org_id` plus building ownership check before querying.

---

### Endpoint 2: `GET /api/v1/organizations/{organization_id}/analytics/trends`

1. **Method & Path**: `GET /api/v1/organizations/{organization_id}/analytics/trends`
2. **Required Permissions**: Any active member (`ADMINISTRATOR`, `BUILDING_MANAGER`, `ANALYST`, `VIEWER`).
3. **Query Parameters**:
   - `measurement_type: MeasurementType` (**required**: `ELECTRICITY` | `WATER` | `TEMPERATURE`)
   - `period: TrendPeriod = "daily"` (`daily` | `weekly` | `monthly`)
   - `building_id: UUID | None = None`
   - `from: datetime | date | None = None`
   - `to: datetime | date | None = None`
   - `include_archived: bool = True`
4. **Validation Constraints**:
   - Max span limits to cap series length (~366–370 buckets max):
     - `daily`: max **366 days**
     - `weekly`: max **730 days** (~104 ISO weeks)
     - `monthly`: max **1826 days** (~60 months)
   - Exceeding max span → `400 Bad Request`.
5. **Response Schema (`AnalyticsTrendsResponse`)**:
```json
{
  "organization_id": "uuid",
  "building_id": "uuid | null",
  "measurement_type": "ELECTRICITY",
  "unit": "kWh",
  "aggregation": "SUM | AVG",
  "period": "daily",
  "timezone": "UTC",
  "include_archived": true,
  "window": {
    "from": "2026-12-01T00:00:00Z",
    "to": "2026-12-04T00:00:00Z"
  },
  "summary": {
    "bucket_count": 3,
    "buckets_with_data": 2,
    "missing_buckets": 1,
    "incomplete_buckets": 0,
    "reading_count": 48,
    "coverage_ratio": 0.6667
  },
  "points": [
    {
      "period_start": "2026-12-01T00:00:00Z",
      "period_end": "2026-12-02T00:00:00Z",
      "reading_count": 24,
      "value": "410.250000",
      "min": null,
      "max": null,
      "is_missing": false,
      "is_incomplete": false
    },
    {
      "period_start": "2026-12-02T00:00:00Z",
      "period_end": "2026-12-03T00:00:00Z",
      "reading_count": 0,
      "value": null,
      "min": null,
      "max": null,
      "is_missing": true,
      "is_incomplete": false
    },
    {
      "period_start": "2026-12-03T00:00:00Z",
      "period_end": "2026-12-04T00:00:00Z",
      "reading_count": 24,
      "value": "0.000000",
      "min": null,
      "max": null,
      "is_missing": false,
      "is_incomplete": false
    }
  ]
}
```
   - For `TEMPERATURE`: `aggregation` is `"AVG"`, `value` is the rounded 2dp mean, and `min` / `max` are populated; for `ELECTRICITY` / `WATER`: `aggregation` is `"SUM"`, `value` is the sum, and `min` / `max` are `null`.
6. **Error Responses**: `400`, `401`, `403`, `404`, `422`.
7. **Aggregation Logic**:
   - Generate the exact series of UTC bucket start timestamps in PostgreSQL via `generate_series(date_trunc(:unit, :from AT TIME ZONE 'UTC'), date_trunc(:unit, (:to - interval '1 microsecond') AT TIME ZONE 'UTC'), :step)`.
   - `LEFT JOIN` aggregated readings grouped by bucket start.
   - `reading_count = COALESCE(agg.reading_count, 0)`.
   - `is_missing = (reading_count == 0)`.
   - `is_incomplete = (period_start < :from) OR (period_end > :to) OR (period_end > :now_utc)`.
   - Missing buckets emit `value: null` (never `0`). Zero readings emit `value: "0.000000"`, `is_missing: false`.
8. **Database Queries**: **1** PostgreSQL query (`generate_series` CTE + `LEFT JOIN` grouped subquery).
9. **Tenant Isolation**: Mandatory `cr.organization_id = :org_id` inside the readings subquery before the `LEFT JOIN`.

---

### Endpoint 3: `GET /api/v1/organizations/{organization_id}/analytics/buildings`

1. **Method & Path**: `GET /api/v1/organizations/{organization_id}/analytics/buildings`
2. **Required Permissions**: Any active member (`ADMINISTRATOR`, `BUILDING_MANAGER`, `ANALYST`, `VIEWER`).
3. **Query Parameters**:
   - `measurement_type: MeasurementType` (**required**: `ELECTRICITY` | `WATER` | `TEMPERATURE`)
   - `from: datetime | date | None = None`
   - `to: datetime | date | None = None`
   - `include_archived: bool = True`
   - `sort: Literal["value_desc", "value_asc", "name_asc", "coverage_desc"] = "value_desc"`
   - `page: int = Query(default=1, ge=1)`
   - `page_size: int = Query(default=20, ge=1, le=100)`
4. **Validation Constraints**:
   - `from < to`; max window span **366 days**.
   - `page >= 1`, `1 <= page_size <= 100`.
5. **Response Schema (`AnalyticsBuildingsResponse`)**:
```json
{
  "organization_id": "uuid",
  "measurement_type": "ELECTRICITY",
  "unit": "kWh",
  "aggregation": "SUM | AVG",
  "timezone": "UTC",
  "include_archived": true,
  "window": {
    "from": "2026-11-22T00:00:00Z",
    "to": "2026-12-22T00:00:00Z",
    "days": 30
  },
  "comparable": false,
  "comparability_note": "Buildings have differing data coverage in this period; totals are not directly equivalent.",
  "total": 2,
  "page": 1,
  "page_size": 20,
  "items": [
    {
      "building_id": "uuid",
      "name": "HQ Paris",
      "city": "Paris",
      "building_type": "OFFICE",
      "surface_area_m2": "1200.00",
      "is_archived": false,
      "status": "HAS_DATA",
      "value": "8200.000000",
      "min": null,
      "max": null,
      "reading_count": 720,
      "days_with_data": 30,
      "total_days": 30,
      "coverage_ratio": 1.0,
      "share_of_total_percent": 65.86,
      "first_timestamp": "2026-11-22T00:00:00Z",
      "last_timestamp": "2026-12-21T23:00:00Z",
      "has_partial_coverage": false
    },
    {
      "building_id": "uuid",
      "name": "Warehouse Lyon",
      "city": "Lyon",
      "building_type": "INDUSTRIAL",
      "surface_area_m2": "3400.00",
      "is_archived": false,
      "status": "HAS_DATA",
      "value": "4250.500000",
      "min": null,
      "max": null,
      "reading_count": 240,
      "days_with_data": 10,
      "total_days": 30,
      "coverage_ratio": 0.3333,
      "share_of_total_percent": 34.14,
      "first_timestamp": "2026-12-12T00:00:00Z",
      "last_timestamp": "2026-12-21T23:00:00Z",
      "has_partial_coverage": true
    }
  ]
}
```
   - `share_of_total_percent`: populated **only** for additive metrics (`ELECTRICITY`/`WATER`) when organization sum > 0 and building has data; `null` for `TEMPERATURE` or zero-total orgs.
   - **Important**: No synthetic "rank" number or "efficiency score" is emitted when `comparable` is `false` (i.e. when buildings with data differ in `days_with_data`). Buildings with `NO_DATA` sort last (`NULLS LAST`) when sorting by `value_desc` or `value_asc`.
6. **Error Responses**: `400`, `401`, `403`, `404`, `422`.
7. **Aggregation Logic**:
   - `LEFT JOIN` `buildings` (filtered by `organization_id` and `include_archived`) to grouped `consumption_readings` so buildings with zero readings in the window still appear with `status: "NO_DATA"`, `value: null`, `reading_count: 0`, `coverage_ratio: 0.0`.
   - `comparable = true` iff all returned buildings with data share the exact same `days_with_data` and `days_with_data == total_days` (computed across the **whole** filtered org set, not just the current page).
   - `share_of_total_percent` uses the unpaginated org-wide total in the same window so percentages are accurate across pages.
8. **Database Queries**: **2** SQL queries (1 count + org-total/comparability summary query, 1 paginated `LEFT JOIN` query). Zero N+1.
9. **Tenant Isolation**: Mandatory `b.organization_id = :org_id` AND `cr.organization_id = :org_id`.

---

### Endpoint 4: `GET /api/v1/organizations/{organization_id}/analytics/data-quality`

1. **Method & Path**: `GET /api/v1/organizations/{organization_id}/analytics/data-quality`
2. **Required Permissions**: Any active member (`ADMINISTRATOR`, `BUILDING_MANAGER`, `ANALYST`, `VIEWER`).
3. **Query Parameters**:
   - `building_id: UUID | None = None`
   - `measurement_type: MeasurementType | None = None` (optional filter; defaults to returning all 3)
   - `period: TrendPeriod = "daily"` (`daily` | `weekly` | `monthly` — defines bucket granularity for missing/incomplete periods)
   - `from: datetime | date | None = None`
   - `to: datetime | date | None = None`
   - `include_archived: bool = True`
   - `missing_periods_limit: int = Query(default=100, ge=1, le=366)` (caps returned gap list)
4. **Validation Constraints**:
   - Same max window span limits as `trends` (`daily`: 366d, `weekly`: 730d, `monthly`: 1826d).
5. **Response Schema (`AnalyticsDataQualityResponse`)**:
```json
{
  "organization_id": "uuid",
  "building_id": "uuid | null",
  "period": "daily",
  "timezone": "UTC",
  "include_archived": true,
  "window": {
    "from": "2026-11-22T00:00:00Z",
    "to": "2026-12-22T00:00:00Z"
  },
  "metrics": [
    {
      "measurement_type": "ELECTRICITY",
      "unit": "kWh",
      "status": "PARTIAL | COMPLETE | NO_DATA",
      "reading_count": 480,
      "zero_value_count": 12,
      "conflicting_timestamp_count": 0,
      "first_timestamp": "2026-11-22T00:00:00Z",
      "last_timestamp": "2026-12-20T23:00:00Z",
      "freshness_lag_hours": 24.5,
      "bucket_count": 30,
      "buckets_with_data": 20,
      "missing_bucket_count": 10,
      "incomplete_bucket_count": 1,
      "coverage_ratio": 0.6667,
      "missing_periods_truncated": false,
      "missing_periods": [
        {
          "period_start": "2026-12-02T00:00:00Z",
          "period_end": "2026-12-03T00:00:00Z"
        }
      ],
      "incomplete_periods": [
        {
          "period_start": "2026-12-22T00:00:00Z",
          "period_end": "2026-12-23T00:00:00Z"
        }
      ],
      "expected_frequency": null,
      "expected_readings_note": "Expected sensor cadence is not configured; completeness is reported at the selected calendar bucket granularity only."
    }
  ],
  "ingestion_quality": {
    "batch_count": 4,
    "committed_batch_count": 3,
    "failed_batch_count": 1,
    "invalid_row_count": 2,
    "duplicate_row_count": 5,
    "imported_row_count": 480
  }
}
```
6. **Error Responses**: `400`, `401`, `403`, `404`, `422`.
7. **Aggregation Logic**:
   - `freshness_lag_hours`: `round((now_utc - last_timestamp).total_seconds() / 3600, 1)` when `last_timestamp` is present (calculated against the latest reading across **all time** or within the selected window? Explicitly compute `last_timestamp` within the selected window, or add `latest_overall_timestamp` if helpful; to stay unambiguous, keep `first_timestamp`/`last_timestamp` scoped to `[from, to)` and compute `freshness_lag_hours` against `now_utc`, clamped to `>= 0.0`).
   - `zero_value_count`: `COUNT(*) FILTER (WHERE value = 0)` — explicitly proves measured zero readings vs. missing buckets.
   - `conflicting_timestamp_count`: count of distinct `(building_id, timestamp)` pairs in the window having `COUNT(*) > 1` for the same `measurement_type` (detects the `uq_consumption_reading_identity` value-collision edge case).
   - `status`: `"NO_DATA"` if `reading_count == 0`, `"COMPLETE"` if `missing_bucket_count == 0 and incomplete_bucket_count == 0`, else `"PARTIAL"`.
   - `expected_frequency`: always `null` in Milestone 5 (never inferred).
   - `ingestion_quality`: aggregated from `import_batches` scoped to `organization_id` (and optional `building_id`) where `created_at >= from AND created_at < to`.
8. **Database Queries**: **3** bounded SQL queries:
   1. Bucket coverage (`generate_series` + `LEFT JOIN` aggregated readings by `(measurement_type, bucket)`).
   2. Conflicting timestamp count (`GROUP BY building_id, measurement_type, timestamp HAVING COUNT(*) > 1`, wrapped in outer `COUNT(*)`).
   3. `import_batches` quality summary.
9. **Tenant Isolation**: Every CTE/subquery filters `organization_id = :org_id`.

---

## 7. Database & Performance Strategy

### Justified Index Addition (Milestone 5.1 Migration `202412010006`)
Current `consumption_readings` indexes:
- `ix_consumption_readings_organization_id` (`organization_id`)
- `ix_consumption_readings_building_id` (`building_id`)
- `ix_consumption_readings_import_id` (`import_id`)
- `uq_consumption_reading_identity` (`UNIQUE (organization_id, building_id, measurement_type, timestamp, value, unit)`)

**Proposed single migration** (`20241201_0006_analytics_index.py`, `down_revision = "202412010005"`):
```python
op.create_index(
    "ix_consumption_readings_org_metric_time",
    "consumption_readings",
    ["organization_id", "measurement_type", "timestamp"],
)
```
- **Why justified**: Covers org-wide time-range aggregations (`overview`, `trends`, `buildings`, `data-quality`) when `building_id` is not specified, avoiding sequential scans across an organization's entire history. Single-building queries remain well-served by `uq_consumption_reading_identity`.
- **No other schema changes**: No analytics tables, no materialized views, no partitioning, no `expected_frequency` or `timezone` columns until product requirements confirm them.
- **Verification**: Run `EXPLAIN ANALYZE` against seeded PostgreSQL test data in Milestone 5.1 to confirm index usage and record findings.

### Performance Guardrails
- Bounded date spans (366d daily, 730d weekly, 1826d monthly).
- Paginated building comparisons (`page_size <= 100`).
- Capped missing-period arrays (`missing_periods_limit <= 366`).
- Zero in-memory loading of raw `consumption_readings` rows.
- Zero N+1 queries (1–3 SQL queries per endpoint).

---

## 8. Authorization & Multi-Tenancy Matrix

| Role | `GET /overview` | `GET /trends` | `GET /buildings` | `GET /data-quality` | Mutation capability |
| --- | :---: | :---: | :---: | :---: | :---: |
| `ADMINISTRATOR` | Allowed | Allowed | Allowed | Allowed | None (read-only) |
| `BUILDING_MANAGER` | Allowed | Allowed | Allowed | Allowed | None (read-only) |
| `ANALYST` | Allowed | Allowed | Allowed | Allowed | None (read-only) |
| `VIEWER` | Allowed | Allowed | Allowed | Allowed | None (read-only) |
| Removed / non-member | `403` | `403` | `403` | `403` | None |
| Unauthenticated | `401` | `401` | `401` | `401` | None |
| Inactive / unknown org | `404` | `404` | `404` | `404` | None |
| Cross-org `building_id` | `404` | `404` | N/A | `404` | None |

All queries enforce `organization_id == context[0].id` (resolved server-side by `require_organization`), never trusting client-supplied IDs without membership validation. Removed members lose access immediately (existing `MembershipStatus.ACTIVE` check in `dependencies.py`).

---

## 9. Frontend Design Plan (Milestone 5.6)

### Visual & UX Principles
Align directly with existing Atlas design tokens (`frontend/src/styles.css`):
- Neutral-first palette (`--bg: #f8f9f8`, `--surface: #ffffff`, `--text: #171b19`, `--muted: #777f79`, `--border: #e8ebe8`).
- Restrained green accent (`--accent: #16834a`) for active series and selected controls only.
- Existing `PageHeader`, `.toolbar`, `.data-table-wrap`, `.status`, `.empty-state` patterns.
- No decorative gradients, no fake KPIs, no AI insight cards, no heavy chart library.

### Navigation & Routing
- Replace the disabled `Analytics` span in `frontend/src/App.tsx` line 195 with `<NavLink to="/analytics" className="app-nav-item"><span aria-hidden="true">⌁</span>Analytics</NavLink>`.
- Add `<Route path="/analytics/*" element={<AnalyticsPage accessToken={accessToken} />} />`.
- Update mobile `.app-nav` in `styles.css:150` from `repeat(3, 1fr)` to `repeat(4, 1fr)`.

### Page Layout & Filters
Single clean workspace with a shared server-backed filter toolbar:
1. **Toolbar**: Organization selector (resets state + cancels stale requests on switch, matching Milestone 4.2), Building selector (`All buildings` or specific building), Date range (`from` / `to`, preset shortcuts: `7d`, `30d`, `90d`, `YTD`), Measurement selector (`ELECTRICITY`, `WATER`, `TEMPERATURE`), Period granularity (`daily`, `weekly`, `monthly`), `Include archived` toggle.
2. **Overview section**: Compact 3-column summary strip (stacks on mobile) showing Electricity (`kWh`), Water (`m³`), Temperature (`°C` avg / min / max), previous-period delta (only when both periods have data), reading count, and coverage badge (`X/Y days`). When `status === "NO_DATA"`, display `No data` (never `0`).
3. **Trends section**: Dependency-free accessible inline SVG chart:
   - Bars for additive metrics (`ELECTRICITY`, `WATER`); line segments for `TEMPERATURE` (breaking lines across missing buckets — **never interpolating across gaps**).
   - Missing buckets rendered as subtle dashed gap slots with `title`/tooltip `"No readings"`.
   - Incomplete current bucket rendered with reduced opacity / hatched indicator and label `"Incomplete period"`.
   - Explicit zero readings rendered visibly on the baseline (distinguishable from missing buckets).
   - Accessible summary `<table>` toggle/companion for screen readers and exact decimal inspection.
4. **Buildings section**: Comparative table (`.data-table-wrap`) showing Building, Type, Status (`Archived` badge if applicable), Total/Avg (`unit`), Readings, Coverage (`days_with_data/total_days`, coverage %), and Share % (additive metrics only). Shows an inline muted notice whenever `comparable === false`: *"Coverage differs across buildings; values are not directly equivalent."* No invented rank/score columns.
5. **Data Quality section**: Per-metric coverage summary (`COMPLETE` / `PARTIAL` / `NO_DATA`), reading count, measured zero count, conflicting-timestamp count, freshness lag, collapsible list of missing/incomplete periods (truncated notice if capped), and ingestion batch quality counts (`invalid`, `duplicate`, `failed` batches).

### States Handled
- Loading (per-section non-blocking status text, buttons disabled during reload).
- Empty (no organizations, no buildings, no readings in selected range).
- Error (`role="alert"`, non-JSON fallback handling).
- Race-condition safe (cancellation guard on org/filter changes, matching Milestone 4.2 pattern in `App.tsx`).

---

## 10. Testing Strategy

### Backend (`backend/tests/test_analytics_postgres.py` — Real PostgreSQL)
1. **Aggregation correctness**: Electricity `SUM` (`kWh`), Water `SUM` (`m³`), Temperature `AVG`/`MIN`/`MAX` (`°C`, confirming no `SUM`).
2. **Decimal precision & zero vs. missing**: Measured `0.000000` returns `"0.000000"` with `is_missing: false`, `status: "HAS_DATA"`; absent readings return `null` with `is_missing: true`, `status: "NO_DATA"`.
3. **Period boundaries & UTC handling**: Readings at `23:59:59Z` vs `00:00:00Z` (half-open `[from, to)`), ISO week boundary (Sunday `23:59:59Z` vs Monday `00:00:00Z`), month boundary, non-UTC input timestamp normalized to UTC at ingestion.
4. **Previous-period comparison**: Auto-computed previous window, explicit `compare_from`/`compare_to`, unpaired compare param (`400`), duration mismatch flag, `percentage_change: null` when previous is `0` or `null`, temperature `average_delta` (no `%`).
5. **Incomplete period detection**: Current UTC bucket marked `is_incomplete: true`; past complete bucket marked `is_incomplete: false`.
6. **Building comparisons & comparability**: `NO_DATA` building included via `LEFT JOIN`, `comparable: false` when coverage differs, `share_of_total_percent` reconciled across pagination, `include_archived=true|false` behavior.
7. **Data quality**: `zero_value_count`, `conflicting_timestamp_count` (two differing values at same timestamp), `missing_periods` + truncation cap, `freshness_lag_hours`, `ingestion_quality` counts from `import_batches`, `expected_frequency: null`.
8. **Authorization & tenant isolation**: All 4 roles allowed (`200`), non-member/removed member (`403`), unauthenticated (`401`), inactive/unknown org (`404`), cross-org `building_id` (`404`).
9. **Validation & boundaries**: `from >= to` (`400`), oversized date spans (`400`), malformed UUID/enum (`422`), empty dataset responses.
10. **OpenAPI contract test**: All 4 endpoints, query params, and response schemas present.

### Frontend (`frontend/src/analytics/AnalyticsPage.test.tsx` — Vitest)
1. Loading states across filter changes.
2. Successful rendering of overview (`kWh`, `m³`, `°C`), trends, buildings table, and data quality.
3. Empty states (`No data`, never `0`).
4. Zero consumption rendered as `0` distinctly from missing periods.
5. API error handling (JSON `detail` and non-JSON `502`).
6. Filter changes (building selector, date range, measurement type, period, `include_archived`) issuing correct server query params.
7. Organization switch isolation (state reset + stale response cancellation).
8. Non-comparable building warning banner rendered when `comparable === false`.
9. Incomplete period & missing-period indicators rendered accurately.

### End-to-End (`frontend/e2e/analytics.spec.ts` or extended `auth.spec.ts` — Playwright Real Backend)
1. Real login + org selection + CSV ingestion (or seeded readings via `provision_e2e.py`).
2. Navigate to `/analytics` and verify real `kWh` / `m³` / `°C` overview numbers match persisted DB records.
3. Switch period (`daily` → `weekly` → `monthly`) and measurement type.
4. Filter to individual building and verify values update.
5. Adjust date range to empty window and verify `No data` (not `0`).
6. Switch to `VIEWER`/`ANALYST` organization and confirm read-only analytics access works without exposing another org's data.
7. Capture desktop (`1440×960`) and mobile (`390×844`) screenshots.

---

## 11. Implementation Phases & Acceptance Criteria

| Phase | Scope | Key Deliverables | Exit / Acceptance Criteria |
| --- | --- | --- | --- |
| **5.0** | Discovery & spec | This document | Approved before starting 5.1 (**Done**). |
| **5.1** | Backend foundation & migration | `backend/app/domains/analytics/{schemas,repository,service,router}.py`, `main.py` mount, `20241201_0006_analytics_index.py`, `EXPLAIN ANALYZE` check, base tenant/role tests | Migration upgrades/downgrades cleanly; `ruff`, `mypy --strict`, and PostgreSQL tenant/role tests pass. |
| **5.2** | Consumption overview | `GET /analytics/overview` + PostgreSQL tests | Electricity/Water totals, Temperature avg/min/max, comparisons, zero vs. null, and coverage verified on PostgreSQL. |
| **5.3** | Historical trends | `GET /analytics/trends` + PostgreSQL tests | Daily/weekly/monthly UTC buckets, `generate_series` missing gaps, incomplete current bucket, span limits verified. |
| **5.4** | Building comparisons | `GET /analytics/buildings` + PostgreSQL tests | Pagination, sorting, `LEFT JOIN` zero-data buildings, `comparable` flag, org-wide `share_of_total_percent`, `include_archived`. |
| **5.5** | Data quality | `GET /analytics/data-quality` + PostgreSQL tests | `zero_value_count`, `conflicting_timestamp_count`, missing/incomplete periods + cap, freshness lag, `ingestion_quality`. |
| **5.6** | Frontend integration | `frontend/src/analytics/*`, `App.tsx` route & nav link, `styles.css` mobile nav fix, Vitest + Playwright E2E | Vitest, ESLint, `tsc`, `vite build`, Playwright real-backend suite (after rebuilding frontend container), and Docker health checks all pass. |

*(Phases 5.1–5.5 can be implemented sequentially or landed together as a cohesive backend PR with per-endpoint test suites before 5.6.)*

---

## 12. Risks, Known Limitations & Open Questions

### Risks & Audit Findings
1. **Cross-metric unit coercion in ingestion (`canonical_unit`)**: `backend/app/domains/ingestion/router.py:50` accepts any unit in `{"kwh", "m3", "m³", "c", "°c"}` regardless of `metric_type`. Fix separately in a small patch with unit tests; in Milestone 5, filter/assert canonical unit per metric type.
2. **Duplicate timestamps with differing values**: `uq_consumption_reading_identity` includes `value`, so two conflicting readings at the same timestamp can coexist. Mitigated in Data Quality via `conflicting_timestamp_count` — long-term fix requires meter/source identity or explicit upsert semantics.
3. **CI branch trigger mismatch**: `.github/workflows/ci.yml` pushes trigger on `main`, while this repository uses `master`. Verify GitHub default branch / workflow config.
4. **No Playwright in CI yet**: Real-backend E2E runs locally against Docker Compose.
5. **Frontend container has no bind mount**: Must rebuild `frontend` image before running Playwright after code edits.

### Resolved Technical Decisions (Milestone 5.1)

The five open decisions from Milestone 5.0 are settled as follows:

1. **Conflicting readings at the same `(building_id, measurement_type, timestamp)`**: Because `uq_consumption_reading_identity` includes `value` and `unit`, and `consumption_readings` has no meter/source priority column, analytics aggregates **all persisted rows** (`SUM` for `ELECTRICITY`/`WATER`, `AVG`/`MIN`/`MAX` for `TEMPERATURE`) rather than silently dropping rows. A dedicated `count_conflicting_timestamps` query counts distinct `(building_id, measurement_type, timestamp)` groups with `COUNT(*) > 1` so conflicts are surfaced transparently.
2. **Incomplete period vs. missing period**: A **missing period** is any UTC bucket in `[from, to)` with `reading_count == 0` (`value: null`, `is_missing: true` — never `0`). An **incomplete period** is any bucket that either has not ended yet (`period_end > now_utc`) or only partially overlaps `[from, to)` (`period_start < from` or `period_end > to`), marked `is_incomplete: true`. A bucket may be both missing and incomplete simultaneously.
3. **Default analytics date window & comparison semantics**: Default window is `[start_of_tomorrow_utc - 30 days, start_of_tomorrow_utc)` (half-open `[from, to)`, spanning 30 calendar UTC days and including any readings recorded today with today marked `is_incomplete: true`). When `compare_from` and `compare_to` are both omitted, compare against `[from - (to - from), from)`. Providing only one comparison bound is a `400` validation error. Unequal custom spans set `duration_mismatch: true`.
4. **Archived buildings (`buildings.archived_at`)**: Default **`include_archived = True`** across all analytics queries so historical consumption for buildings archived after ingestion is preserved and `overview` reconciles with `buildings`. Passing `include_archived = False` restricts results to active (`archived_at IS NULL`) buildings.
5. **Ingestion-quality time scope (`import_batches`)**: Scoped to `import_batches.created_at >= from AND import_batches.created_at < to` (plus `organization_id` and optional `building_id`) so diagnostics align with the selected reporting window without scanning unbounded history.

### Remaining Deferred Items (Outside Milestone 5)
1. **Organization presentation timezone**: Adding an IANA `timezone` column to `organizations` is deferred; Milestone 5 groups strictly in UTC.
2. **Building intensity normalization**: `kWh / m²` (`surface_area_m2`) is deferred to avoid misleading comparisons when surface area is missing or coverage differs.
