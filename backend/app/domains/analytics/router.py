"""Analytics API router, authorization dependency, and error mapping."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.domains.analytics.schemas import AnalyticsOverviewResponse
from app.domains.analytics.service import (
    AnalyticsValidationError,
    BuildingNotFoundError,
    get_consumption_overview,
)
from app.domains.identity.dependencies import require_organization
from app.domains.identity.models import Membership, Organization, OrganizationRole

ANALYTICS_ROLES: set[OrganizationRole] = set(OrganizationRole)

require_analytics_access = require_organization(ANALYTICS_ROLES)

analytics_router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/analytics",
    tags=["analytics"],
)


@contextmanager
def map_analytics_errors() -> Iterator[None]:
    """Translate domain validation and cross-tenant building errors to HTTP responses."""
    try:
        yield
    except AnalyticsValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except BuildingNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@analytics_router.get("/overview", response_model=AnalyticsOverviewResponse)
def overview(
    organization_id: uuid.UUID,
    building_id: uuid.UUID | None = None,
    from_ts: str | None = Query(default=None, alias="from"),
    to_ts: str | None = Query(default=None, alias="to"),
    compare_from: str | None = None,
    compare_to: str | None = None,
    include_archived: bool = True,
    context: tuple[Organization, Membership] = Depends(require_analytics_access),
    db: Session = Depends(get_db),
) -> AnalyticsOverviewResponse:
    with map_analytics_errors():
        return get_consumption_overview(
            db,
            context[0].id,
            building_id=building_id,
            from_ts=from_ts,
            to_ts=to_ts,
            compare_from=compare_from,
            compare_to=compare_to,
            include_archived=include_archived,
        )
