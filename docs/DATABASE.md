# Database

PostgreSQL is the initial system of record.

Planned core entities:

- users
- organizations
- memberships
- buildings
- imports
- consumption records
- anomalies
- recommendations
- alerts
- corrective actions
- audit logs

Tenant-scoped tables require organization foreign keys and suitable indexes. Consumption/time-series queries should use organization/building/metric/time indexes and test query plans before denormalization or partitions.

The foundation migration is intentionally empty. It establishes migration execution, not an initial domain schema.

## Timestamp and unit policy

Persist timestamps in UTC and use `TIMESTAMPTZ`. Canonical units are kWh, m³ and °C. Conversion rules and duplicate identity are defined before ingestion implementation.

## Buildings

The `buildings` table is organization-scoped and references organizations with cascading deletion. Address data is represented as structured address-line, city, postal-code and country fields. Canonical building types are an PostgreSQL enum. Surface area, construction year and occupancy have database checks. `archived_at` is nullable and archive is a reversible data-state operation in API semantics (a separate archive timestamp, not deletion).

## Consumption ingestion

`import_batches` records organization/building/file identity and preview/commit state. `import_preview_rows` persists server-validated staged rows. `consumption_readings` stores UTC timestamps, canonical units and the import batch. A unique reading identity is organization, building, measurement type, timestamp, numeric value and canonical unit.

Duplicates are identified as the same `(organization_id, building_id, measurement_type, UTC timestamp, numeric value, canonical unit)`. Repeated commits do not insert readings; existing readings or in-batch duplicates are deterministic duplicates.
