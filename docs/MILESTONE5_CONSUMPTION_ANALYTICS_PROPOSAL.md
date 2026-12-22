# Milestone 5 — Consumption Analytics

Milestone 5 must not begin until Milestone 4 is formally accepted.

Current status: proposed only. No analytics implementation is included.

## Objective

Turn persisted, organization-scoped consumption readings into clear operational views.

## Initial scope

- Electricity, water and temperature trends.
- Daily, weekly and monthly aggregation.
- Building-level filtering.
- Historical period comparison.
- Consumption summaries.
- Data-quality indicators that distinguish missing data from measured zero consumption.

## Explicitly excluded

- Predictive AI.
- Anomaly claims or anomaly detection.
- Fabricated metrics.
- Cross-organization aggregation.

## Data model

Reuse `consumption_readings` and `buildings`. Add only derived/aggregate structures if measured query workload or retention requirements justify them. Initial implementation should query PostgreSQL directly and not introduce Redis or pre-aggregation infrastructure prematurely.

## API proposal

- `GET /api/v1/organizations/{organization_id}/analytics/summary`
- `GET /api/v1/organizations/{organization_id}/analytics/trends`
- `GET /api/v1/organizations/{organization_id}/analytics/data-quality`

Common filters:

- `building_id`
- `measurement_type`
- `period=daily|weekly|monthly`
- `from`
- `to`
- `compare_from`
- `compare_to`

## Aggregation rules

- Electricity: sum canonical kWh.
- Water: sum canonical m³.
- Temperature: report average canonical °C and document whether missing periods are omitted or rendered as missing.
- Missing periods are `null/missing`, not zero.
- Zero readings remain zero.
- Time zones are stored UTC and grouped according to the documented organization presentation timezone.

## Authorization

All analytics endpoints use organization membership and active organization state. Role access should match read-only organizational analytics policy; write/management roles may read, but no analytics endpoint grants mutation.

## Implementation sequence

1. Formally accept Milestone 4.
2. Add aggregate/repository services.
3. Add PostgreSQL integration tests for missing versus zero values, periods and tenant isolation.
4. Add API response schemas.
5. Add restrained frontend analytics pages.
6. Add Playwright/building-filter verification.
7. Run full regression and release gate.
