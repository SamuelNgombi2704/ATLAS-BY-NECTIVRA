from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.domains.analytics.router import analytics_router
from app.domains.buildings.router import building_router
from app.domains.identity.router import (
    auth_router,
    membership_router,
    organization_router,
)
from app.domains.ingestion.router import ingestion_router

app = FastAPI(title="Nectivra Atlas API", version="0.1.0-dev")
settings = get_settings()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(organization_router)
app.include_router(membership_router)
app.include_router(building_router)
app.include_router(ingestion_router)
app.include_router(analytics_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/database")
def database_health() -> dict[str, str]:
    with SessionLocal() as session:
        session.execute(text("SELECT 1"))
    return {"status": "ok"}
