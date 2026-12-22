from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.domains.ingestion.models import ImportStatus, MeasurementType


class PreviewRow(BaseModel):
    row_number: int
    raw: dict[str, object]
    measurement_type: MeasurementType | None
    timestamp: datetime | None
    value: Decimal | None
    unit: str | None
    valid: bool
    duplicate: bool
    errors: list[str]


class ImportPreviewResponse(BaseModel):
    import_id: UUID
    filename: str
    status: ImportStatus
    total_rows: int
    valid_rows: int
    invalid_rows: int
    duplicate_rows: int
    can_commit: bool
    rows: list[PreviewRow]


class ImportSummary(BaseModel):
    import_id: UUID
    status: ImportStatus
    imported_count: int
    duplicate_count: int
    invalid_count: int


class CommitRequest(BaseModel):
    acknowledge_invalid_rows: bool = False


class ImportResponse(BaseModel):
    id: UUID
    organization_id: UUID
    building_id: UUID
    filename: str
    status: ImportStatus
    row_count: int
    valid_count: int
    invalid_count: int
    duplicate_count: int
    imported_count: int
    created_at: datetime
    committed_at: datetime | None
