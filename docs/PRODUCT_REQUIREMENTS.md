# Product Requirements

Nectivra Atlas is an energy intelligence SaaS platform for monitoring building electricity, water and temperature data and turning it into operational insights.

## Initial release scope

- Organization-scoped authentication and RBAC.
- Building management.
- CSV ingestion with preview and row-level validation.
- Database-backed analytics and dashboard views.
- Statistical anomaly detection and actionable recommendations.
- Alert workflows and corrective-action audit history.
- CSV/PDF reporting.

## Data principles

- Synthetic and demonstration data must be visibly identified.
- Dashboard metrics must originate from stored records.
- Savings must distinguish measured reductions from estimated potential.
- Recommendations must not claim actions occurred unless recorded.

## Roles

Initial roles: Administrator, Building Manager, Analyst and Viewer. Role and organization membership checks are enforced by the backend.
