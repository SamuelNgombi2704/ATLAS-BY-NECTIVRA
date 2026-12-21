# Deployment

## Environments

Maintain separate development, staging and production configuration. Defaults in Compose are development-only and must not be reused for production.

## Database migrations

Deploy migrations with the pinned application image:

```text
alembic upgrade head
```

Back up the database before production migrations. Stop/reject incompatible application deployments during rollback when the migration is not backward compatible.

## Configuration

Store secrets outside source control and inject them through the deployment platform. Required values include the database URL and CORS origins. Add authentication secrets before identity implementation.

## Health and operations

The foundation exposes `/health` and `/health/database`. Production deployments require external monitoring, structured log collection, database backups, restore drills and a rollback procedure verified against staging.

The deployment provider and cloud topology are intentionally not selected yet.
