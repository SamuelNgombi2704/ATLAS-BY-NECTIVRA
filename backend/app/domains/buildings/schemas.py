from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domains.buildings.models import BuildingType


class BuildingCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    address_line1: str = Field(min_length=1, max_length=255)
    address_line2: str | None = Field(default=None, max_length=255)
    city: str = Field(min_length=1, max_length=100)
    postal_code: str = Field(min_length=1, max_length=30)
    country: str = Field(min_length=1, max_length=100)
    building_type: BuildingType
    surface_area_m2: Decimal | None = Field(default=None, gt=0)
    construction_year: int | None = Field(default=None, ge=1000, le=2100)
    occupancy: int | None = Field(default=None, ge=0)
    description: str | None = Field(default=None, max_length=2000)


class BuildingUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    address_line1: str | None = Field(default=None, min_length=1, max_length=255)
    address_line2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    postal_code: str | None = Field(default=None, min_length=1, max_length=30)
    country: str | None = Field(default=None, min_length=1, max_length=100)
    building_type: BuildingType | None = None
    surface_area_m2: Decimal | None = Field(default=None, gt=0)
    construction_year: int | None = Field(default=None, ge=1000, le=2100)
    occupancy: int | None = Field(default=None, ge=0)
    description: str | None = Field(default=None, max_length=2000)


class BuildingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    name: str
    address_line1: str
    address_line2: str | None
    city: str
    postal_code: str
    country: str
    building_type: BuildingType
    surface_area_m2: Decimal | None
    construction_year: int | None
    occupancy: int | None
    description: str | None
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None


class BuildingPage(BaseModel):
    items: list[BuildingResponse]
    total: int
    page: int
    page_size: int
