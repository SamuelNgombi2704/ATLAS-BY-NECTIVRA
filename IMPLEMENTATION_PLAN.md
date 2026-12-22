# Nectivra Atlas Implementation Plan

## Repository assessment

The workspace contains only a VS Code settings file and no application source, dependency manifests, or Git repository metadata. This is a greenfield implementation.

## Approved architectural refinements

### Data integrity

- Persist timestamps in UTC (`TIMESTAMPTZ`) and present them in the user's/organization's configured timezone.
- Store canonical measurements in base units: electricity in kWh, water in m³, and temperature in °C.
- Define explicit unit conversion rules and reject unsupported unit/metric combinations.
- Detect duplicates using an import identity (organization, building, metric, timestamp, canonical value/unit) or a stable source record key when available.
- Imports are staged and previewed before commit; committed imports are idempotent.
- Row-level validation errors include row number, field, code, and human-readable reason.
- Retention policy and archival behavior must be configurable; initial implementation will not silently delete historical records.

### Multi-tenancy

- Every tenant-scoped query is organization-bound.
- Authorization checks cannot rely on request-facing organization IDs without membership validation.
- Automated tests cover cross-organization building and consumption access, parameter tampering, and tenant context propagation through background jobs.

### Authentication

- Passwords use a modern password-hashing algorithm.
- Short-lived access tokens and rotating refresh tokens are used.
- Refresh-token reuse and logout revoke state.
- Browser-side token handling is documented; the initial implementation will avoid placing sensitive tokens in persistent script-readable storage if a secure cookie strategy is adopted.
- Backend roles and organization membership remain authoritative.

### Analytics

- Dashboard values come from persisted records.
- Aggregation services have reusable period and building filters for daily, weekly, monthly, comparison and building-level views.
- Initial queries favor maintainable SQLAlchemy/PostgreSQL queries over speculative pre-aggregation.

### Engineering and deployment

- Automated backend/frontend tests, lint/format/type checks and Docker builds run in CI.
- Development, staging and production configuration are separated.
- Alembic migrations are the database schema deployment mechanism.
- Deployment, rollback, monitoring and backup procedures are documented.

## Phase 0 — Repository and architecture baseline

Required outputs:

1. Product requirements.
2. Architecture proposal.
3. Repository structure.
4. Database ERD.
5. API design.
6. Security and threat assessment.
7. Implementation roadmap.
8. Dependency list.
9. First milestone acceptance criteria.

## Proposed repository structure

```text
backend/
  app/
    core/
    domains/
  alembic/
  tests/
  Dockerfile
  pyproject.toml
frontend/
  src/
  Dockerfile
  package.json
docs/
.github/workflows/
docker-compose.yml
.env.example
README.md
```

## Phase 1 — Foundation milestone

Scope:

- Backend and frontend initialization.
- PostgreSQL integration.
- Initial migration and health checks.
- Docker Compose development startup.
- Environment and configuration conventions.
- CI foundations.
- Minimal backend/frontend tests.

Acceptance criteria:

- Documented `docker compose up` starts development services (subject to Docker Desktop availability).
- Backend health endpoint succeeds.
- Frontend loads and communicates with the backend.
- Migrations run on a clean database.
- Backend/frontend checks pass.
- No committed secret or plaintext credential.

## Delivery sequence

1. **Foundation:** project setup, PostgreSQL, migrations, health checks, Docker, CI basics.
2. **Identity and multi-tenancy:** organizations, memberships, authentication, roles, tenant isolation.
3. **Buildings:** organization-scoped building CRUD, archive, search/filter and role permissions.
4. **Ingestion:** staged CSV preview/commit, duplicate detection, normalization, import history and summary — **Implemented — awaiting formal acceptance and additional verification.**
   Acceptance status: **OPEN**; expanded PostgreSQL coverage is implemented, but focused frontend import-state coverage and formal review remain incomplete.
5. **Analytics:** database-backed aggregates, dashboard KPIs, filters, trends and building comparisons.
6. **Intelligence:** reproducible baseline/anomaly detectors, explanations, severity, persistence and recommendations.
7. **Operations:** alert lifecycle, assignments, comments, corrective actions and audit history.
8. **Reporting and readiness:** CSV/PDF reports, tests, security hardening, performance and deployment.

Redis and background workers will not be introduced until asynchronous import, report, or batch anomaly workloads justify them.

## Verification matrix

| Area | Minimum verification |
| --- | --- |
| Authentication | Hashing, expiry, refresh rotation/revocation and role tests |
| Tenant isolation | Cross-org denial, parameter tampering and background tenant-context tests |
| Ingestion | Valid upload, malformed CSV, wrong schema, bad values/timestamps, units, duplicates and commit |
| Analytics | Stored-record KPI/filter tests and frontend tests |
| Anomalies | Deterministic abnormal reading and baseline tests |
| Alerts | Lifecycle and audit-history tests |
| Reporting | CSV/PDF content tests against stored records |
| Platform | Clean migrations, Compose startup, health checks and container builds |

## Definition of done

- Acceptance criteria pass.
- Critical tests are executed.
- Configuration and run commands are documented.
- Known limitations are recorded.
- Security-sensitive changes receive targeted review.
- The application remains runnable after the milestone.
