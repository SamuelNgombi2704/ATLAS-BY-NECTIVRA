# Changelog

## Milestone 3 — Building management

- Added organization-scoped building persistence and Alembic migration.
- Added building CRUD, archive, pagination, search and type filtering.
- Added backend role enforcement for Administrator and Building Manager management operations.
- Added frontend building overview, creation, editing, details and archive flows.
- Added PostgreSQL building CRUD, validation, tenant and role tests.

## Milestone 4 — Consumption ingestion

Status: **Implemented — awaiting formal acceptance and additional verification.**

- Added staged CSV import batches and server-persisted previews.
- Added consumption readings and deterministic duplicate identity.
- Added preview/commit/import-history API and frontend workflow.
- Added CSV template and canonical electricity/water/temperature units.

This entry records implementation only. It does not indicate acceptance or release readiness.
Acceptance status: **OPEN**; focused frontend import-state coverage and remaining formal acceptance review are incomplete.
