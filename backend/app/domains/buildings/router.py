import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.domains.buildings.models import Building, BuildingType
from app.domains.buildings.schemas import (
    BuildingCreate,
    BuildingPage,
    BuildingResponse,
    BuildingUpdate,
)
from app.domains.identity.dependencies import require_organization
from app.domains.identity.models import Membership, Organization, OrganizationRole

building_router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/buildings", tags=["buildings"]
)

MANAGE_BUILDINGS = {
    OrganizationRole.ADMINISTRATOR,
    OrganizationRole.BUILDING_MANAGER,
}


@building_router.get("", response_model=BuildingPage)
def list_buildings(
    organization_id: uuid.UUID,
    context: tuple[Organization, Membership] = Depends(require_organization(set(OrganizationRole))),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = None,
    building_type: BuildingType | None = None,
    include_archived: bool = False,
    db: Session = Depends(get_db),
) -> BuildingPage:
    organization = context[0]
    statement = select(Building).where(Building.organization_id == organization.id)
    if not include_archived:
        statement = statement.where(Building.archived_at.is_(None))
    if search:
        pattern = f"%{search}%"
        statement = statement.where(
            or_(
                Building.name.ilike(pattern),
                Building.address_line1.ilike(pattern),
                Building.city.ilike(pattern),
            )
        )
    if building_type:
        statement = statement.where(Building.building_type == building_type)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    buildings = list(
        db.scalars(
            statement.order_by(Building.name).offset((page - 1) * page_size).limit(page_size)
        )
    )
    return BuildingPage(
        items=[BuildingResponse.model_validate(building) for building in buildings],
        total=total,
        page=page,
        page_size=page_size,
    )


@building_router.post("", response_model=BuildingResponse, status_code=status.HTTP_201_CREATED)
def create_building(
    organization_id: uuid.UUID,
    payload: BuildingCreate,
    context: tuple[Organization, Membership] = Depends(require_organization(MANAGE_BUILDINGS)),
    db: Session = Depends(get_db),
) -> Building:
    building = Building(organization_id=context[0].id, **payload.model_dump())
    db.add(building)
    db.commit()
    db.refresh(building)
    return building


@building_router.get("/{building_id}", response_model=BuildingResponse)
def get_building(
    organization_id: uuid.UUID,
    building_id: uuid.UUID,
    context: tuple[Organization, Membership] = Depends(require_organization(set(OrganizationRole))),
    db: Session = Depends(get_db),
) -> Building:
    building = db.scalar(
        select(Building).where(
            Building.id == building_id,
            Building.organization_id == context[0].id,
        )
    )
    if building is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Building not found")
    return building


@building_router.patch("/{building_id}", response_model=BuildingResponse)
def update_building(
    organization_id: uuid.UUID,
    building_id: uuid.UUID,
    payload: BuildingUpdate,
    context: tuple[Organization, Membership] = Depends(require_organization(MANAGE_BUILDINGS)),
    db: Session = Depends(get_db),
) -> Building:
    building = db.scalar(
        select(Building).where(
            Building.id == building_id, Building.organization_id == context[0].id
        )
    )
    if building is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Building not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(building, field, value)
    db.commit()
    db.refresh(building)
    return building


@building_router.post("/{building_id}/archive", response_model=BuildingResponse)
def archive_building(
    organization_id: uuid.UUID,
    building_id: uuid.UUID,
    context: tuple[Organization, Membership] = Depends(require_organization(MANAGE_BUILDINGS)),
    db: Session = Depends(get_db),
) -> Building:
    building = db.scalar(
        select(Building).where(
            Building.id == building_id, Building.organization_id == context[0].id
        )
    )
    if building is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Building not found")
    if building.archived_at is None:
        building.archived_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(building)
    return building
