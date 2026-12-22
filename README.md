# Nectivra Atlas

Nectivra Atlas is a modular-monolith energy intelligence SaaS foundation. This repository is at the foundation milestone; no production product features or synthetic demo datasets are implemented yet.

## Development status

The repository uses development version `0.1.0-dev`.

Consumption Data Ingestion is **Implemented — awaiting formal acceptance and additional verification.** Its implementation is present but must not be treated as accepted or release-ready.

## Milestone 4 follow-up

The following acceptance tests remain explicit follow-up work:

1. Malformed CSV handling.
2. Unsupported units.
3. Negative values and invalid measurements.
4. File-size and row-count boundaries.
5. Cross-tenant building ownership.
6. Import role authorization.
7. Transaction rollback.
8. Invalid-row and partial-commit behavior.
9. Import history and frontend error/empty states.
10. API schema validation.

No stable release or tag should imply Milestone 4 acceptance.

Milestone 4 acceptance status: **OPEN** pending focused frontend import-state tests and remaining acceptance verification documentation. Expanded backend PostgreSQL boundaries and authorization tests execute, but this milestone is not formally accepted.

Stable-release gates are documented in [docs/RELEASE_POLICY.md](docs/RELEASE_POLICY.md).

## Local development

Prerequisites:

- Docker Desktop with the Linux engine running
- Docker Compose v2
- Node.js 22+ and Python 3.12+ for non-container commands

Copy the environment template:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Services:

- Frontend: http://localhost:5173
- Backend: http://localhost:8000
- API docs: http://localhost:8000/docs
- PostgreSQL: localhost:55432 (host; container port 5432)

The backend container applies Alembic migrations before startup.

## Checks

Backend:

```powershell
cd backend
python -m pip install -r requirements.txt
python -m pytest
ruff check .
mypy app
alembic upgrade head
```

Frontend:

```powershell
cd frontend
npm install
npm test
npm run lint
npm run typecheck
npm run build
```

## Repository boundaries

- `backend/`: FastAPI, SQLAlchemy, Alembic and backend tests.
- `frontend/`: React/TypeScript foundation.
- `docs/`: architecture, security, deployment and operating documentation.
- `docker-compose.yml`: development-only service topology.

Redis is intentionally not included until asynchronous workloads justify it.

## Identity and organization setup

The API exposes `/api/v1/auth/*`, `/api/v1/organizations/*`, and `/api/v1/memberships/*`. Register, login, create an organization, then use the returned access token as `Authorization: Bearer <token>`. Refresh tokens are HttpOnly cookies; browser calls to the API use credentials.

For local Docker development:

1. Start Compose.
2. Register via FastAPI docs or the frontend.
3. Login and create an organization.
4. The creator is assigned the ADMINISTRATOR role.

Invitation/deferred invitation: only existing users can be associated through direct database/application integration yet; public email invitation is deferred.
