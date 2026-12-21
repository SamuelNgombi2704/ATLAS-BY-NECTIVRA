# Architecture

Nectivra Atlas uses a modular monolith. Domain modules are separated within one deployable backend and share a PostgreSQL system of record.

Planned domains: authentication, organizations, buildings, ingestion, analytics, anomalies, recommendations, alerts, reporting and audit.

## Initial topology

- React/Vite frontend
- FastAPI backend
- PostgreSQL
- Docker Compose for local development

Redis and a worker are deferred until measurable asynchronous workload requirements exist.

## Data and tenant boundaries

Tenant-scoped operations require an authenticated organization context and organization membership. Every tenant-scoped repository/service query must include the organization boundary. Frontend route/role checks are not authorization controls.

## Time and units

- Store timestamps as UTC `TIMESTAMPTZ`.
- Present timestamps in a documented organization/user timezone.
- Canonical units are kWh, m³ and °C.
- Unit conversion occurs at ingestion boundaries and is explicitly tested.
- Unsupported metric/unit combinations are rejected.

## Imports

CSV imports are staged, previewed and committed explicitly. Duplicates are detected deterministically and committed operations are idempotent. Row-level errors must identify row and field.

## Analytics

Aggregations are service-backed and derive from persisted records. Period (daily/weekly/monthly), building and metric filters are reusable inputs rather than independently duplicated dashboard calculations.

## Buildings

Building management is a domain module in the modular monolith. Building routes are organization-scoped and use the central membership/role dependency. Buildings have no meter/sensor entities in this milestone; organization and building identifiers are designed to support future meter-to-building relationships.
