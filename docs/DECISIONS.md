# Architecture Decisions

## Modular monolith

Use a modular monolith for the initial release to minimize deployment and transaction complexity. Domains may be extracted later only if independent scale or ownership requirements justify it.

## PostgreSQL

Use PostgreSQL for transactional integrity and analytical queries. TimescaleDB or dedicated time-series infrastructure is deferred until query/load measurements justify it.

## No Redis in foundation

Redis/background workers are omitted until asynchronous imports, reports or batch anomaly workloads are proven necessary.

## UTC data, zoned presentation

Persist UTC; convert for presentation using a documented organization/user timezone policy.

## Refresh families and replay

Refresh credentials are hashed and grouped into families. PostgreSQL row locks serialize rotation; replay revokes the family. This is preferred to stateless refresh-jwt revocation and avoids Redis in the initial monolith.

## Cookie CSRF

Refresh/logout are double-submit-CSRF protected and origin-checked. The refresh credential remains HttpOnly; only the CSRF correlation value is JavaScript-readable.

## Canonical units

Canonicalize supported measurements at ingestion boundaries to avoid repeated and inconsistent conversion logic.
