# API

The foundation API provides health endpoints. Domain endpoints will be versioned and documented via OpenAPI.

## Current endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Application liveness |
| GET | `/health/database` | PostgreSQL connectivity |
| GET | `/docs` | OpenAPI documentation |

## Conventions for future endpoints

- Tenant-scoped resources include validated organization context and membership.
- Responses use typed Pydantic schemas.
- Filtering and pagination use documented query parameters.
- Errors use stable machine-readable codes and safe human-readable messages.
- Important mutation operations create audit records.

## Authentication and tenant context

Refresh-cookie endpoints require matching readable CSRF cookie and `X-CSRF-Token` header plus an allowed Origin. Access-protected organization endpoints require a bearer access token, active user, active organization, active membership and, for administrative operations, an administrator role.

## Buildings

Building endpoints are organization-scoped:

- `GET /api/v1/organizations/{organization_id}/buildings`
- `POST /api/v1/organizations/{organization_id}/buildings`
- `GET /api/v1/organizations/{organization_id}/buildings/{building_id}`
- `PATCH /api/v1/organizations/{organization_id}/buildings/{building_id}`
- `POST /api/v1/organizations/{organization_id}/buildings/{building_id}/archive`

List supports `page`, `page_size`, `search`, `building_type`, and `include_archived`. Active buildings are returned by default.

## Consumption imports

- `POST /api/v1/organizations/{organization_id}/imports/preview`
- `POST /api/v1/organizations/{organization_id}/imports/{import_id}/commit`
- `GET /api/v1/organizations/{organization_id}/imports`
- `GET /api/v1/organizations/{organization_id}/imports/{import_id}`

Preview is multipart with `building_id` and `file`. It persists an import batch and row preview but never consumption readings. Commit uses the persisted preview and cannot accept replacement row data from the client.
Commit request body is `{"acknowledge_invalid_rows": true|false}`. If previewed invalid rows exist, commit requires explicit acknowledgement.
