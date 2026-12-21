# Playwright E2E testing

## Primitives

Playwright provisions deterministic fixture users and organizations through `backend/scripts/provision_e2e.py`. It does not call a test endpoint and does not use Docker or `psql`.

Prerequisites:

1. PostgreSQL is running and migrations are at head.
2. Backend and frontend are running.
3. Backend Python dependencies are installed.
4. Node dependencies and Playwright Chromium are installed.

Development:

```powershell
docker compose up -d postgres backend frontend
docker compose exec backend alembic upgrade head
cd backend
python -m pip install -r requirements.txt
cd ../frontend
npm install
npx playwright install chromium
set E2E_PYTHON=C:\path\to\python
npm run test:e2e
```

`E2E_PYTHON` is optional; when omitted, Playwright uses `backend/.venv/Scripts/python.exe` on Windows if present, otherwise `python`. The Python interpreter must have backend dependencies installed. `TEST_DATABASE_URL` may be set in the provisioner environment; the Playwright command defaults to the local Compose host URL.

CI should start PostgreSQL/backend/frontend, run migrations, install backend requirements, set `E2E_PYTHON` to the CI Python executable, and run `npm run test:e2e`. Cleanup runs from Playwright's `afterAll`.

Fixtures are deterministic for suffix `portable-verification`. Provisioning removes prior fixture memberships, sessions, users and organizations before re-seeding. No production provisioning endpoint exists.
