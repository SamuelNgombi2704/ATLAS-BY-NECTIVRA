# Security

## Identity

Passwords will use Argon2id or another reviewed password-hashing algorithm with an appropriate work factor. Access tokens will be short lived; refresh tokens will rotate and be revocable. Browser handling should prefer secure, HttpOnly, SameSite cookies for refresh credentials where compatible with the deployment, or document an alternative with XSS and CSRF mitigations.

## Authorization

Backend role and organization membership checks are authoritative. No tenant-scoped endpoint accepts a requested organization/building/record identifier without verifying that the caller belongs to the organization and has permission.

## Data ingestion

Uploads require file type and size checks, schema validation, bounded record counts, timestamp/value validation and row-level errors. Duplicate/stale retry behavior must be deterministic.

## Platform controls

- CORS allow-list
- Rate limiting on sensitive endpoints
- Parameterized ORM queries
- Audit logs for important operations
- Structured logs without secrets or unnecessary personal data
- Environment-managed secrets

## Foundation limitations

Authentication and RBAC are not implemented in the foundation milestone. Production enablement requires security review and tests before the relevant domains are declared complete.

## Milestone 2 authentication

Passwords use Argon2id. Access tokens are short-lived JWT bearer tokens. Refresh tokens are random 256-bit-class secrets stored in PostgreSQL only as SHA-256 hashes and delivered in an HttpOnly cookie. Rotation revokes the presented refresh session; reuse of a revoked session is rejected. Development uses a non-Secure cookie for local HTTP; production must configure Secure and an appropriately constrained SameSite policy.

Organization authorization is enforced on the backend from membership records. Organization IDs in paths are resolved only after current-user membership and role checks.

## Refresh replay

Refresh credentials belong to a token family. A successful refresh atomically consumes the presented session and creates its replacement under row locking. If an already-consumed token is presented again, all sessions in that family are revoked. Logout revokes the family. Concurrent presentations serialize on the presented row; a waiter then appears as replay and revokes the family.

Cookie-authenticated refresh and logout require an allowed Origin plus matching readable CSRF cookie and `X-CSRF-Token` header. Refresh cookies are HttpOnly; the CSRF token is deliberately readable by the same application origin. Production requires explicit CORS origins, Secure cookies, and a strong JWT secret.

## Milestone 2.2 verification model

Concurrent refresh presentations are serialized with PostgreSQL row locking on the presented refresh session. One request can consume and replace the session; a competing request observes the consumed row as replay and revokes the family. Expired and explicitly revoked sessions/families are rejected. Organization authorization is centralized in the organization dependency and membership listing is administrator-only. The frontend route guard is presentation-only; every protected API operation remains server-authorized.

## Consumption import security

Preview and commit require organization membership and Administrator/Building Manager role. Upload is limited to 5 MiB and 5,000 rows, extension and decoded UTF-8 content are validated, and the selected building must belong to the organization. Preview rows and commit state are server-persisted; commit does not accept client-submitted row data.

## Role permission matrix

| Capability | ADMINISTRATOR | BUILDING_MANAGER | ANALYST | VIEWER |
| --- | --- | --- | --- | --- |
| View organization and organization resources | Yes | Yes | Yes | Yes |
| Update organization settings | Yes | No | No | No |
| List memberships | Yes | No | No | No |
| Modify memberships | Yes | No | No | No |
| Remove memberships | Yes | No | No | No |

Only an administrator can manage settings/memberships. Role changes and removals cannot remove or demote the final active administrator. Users cannot change their own role or remove themselves through membership management.

Membership removal revokes refresh-token families for the removed user. This is intentionally a session-wide revocation to ensure an existing organization session cannot be refreshed after removal; the user must authenticate again and is still subject to all active membership checks.
