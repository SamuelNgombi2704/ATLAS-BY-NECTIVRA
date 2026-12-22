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

PostgreSQL tests cover preview non-persistence, valid commit, duplicates and repeated commit behavior. Additional upload, malformed timestamp/unit, negative value, cross-tenant, role and rollback cases should run before acceptance.
Acceptance verification status: **OPEN**. Expanded PostgreSQL coverage now executes malformed/missing/empty CSV, unsupported values/types/units, exact file and row boundaries, tenant/role, replay, partial acknowledgement and duplicate constraints. Frontend focused Vitest coverage remains limited to the template/application shell rather than isolated import preview/error/empty/history states.

Milestone 4 frontend verification update:

- Vitest now executes file-type, empty-file and 5 MiB client-side validation, plus import-history loading coverage.
- Playwright executes a real-backend preview/commit import journey.
- Remaining focused coverage: preview valid/invalid/duplicate/empty states, commit success/failure/repeat, API error states, role matrix in the interface, and isolated import-history success/error/organization-isolation states.
