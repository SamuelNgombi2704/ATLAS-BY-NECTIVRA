import csv
import hashlib
import io
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.domains.buildings.models import Building
from app.domains.identity.dependencies import require_organization
from app.domains.identity.models import Membership, Organization, OrganizationRole
from app.domains.ingestion.models import (
    ConsumptionReading,
    ImportBatch,
    ImportPreviewRow,
    ImportStatus,
    MeasurementType,
)
from app.domains.ingestion.schemas import (
    CommitRequest,
    ImportPreviewResponse,
    ImportResponse,
    ImportSummary,
    PreviewRow,
)

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
csv.field_size_limit(MAX_FILE_BYTES)
REQUIRED_COLUMNS = {"timestamp", "building_id", "metric_type", "value", "unit"}
MANAGE = {OrganizationRole.ADMINISTRATOR, OrganizationRole.BUILDING_MANAGER}
UNITS = {
    MeasurementType.ELECTRICITY: {"kwh", "kWh"},
    MeasurementType.WATER: {"m3", "m³"},
    MeasurementType.TEMPERATURE: {"c", "°c", "°C"},
}

ingestion_router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/imports", tags=["imports"]
)


def canonical_unit(metric: MeasurementType, unit: str) -> str | None:
    normalized = unit.strip()
    if normalized in UNITS[metric] or normalized.lower() in {"kwh", "m3", "m³", "c", "°c"}:
        return {"ELECTRICITY": "kWh", "WATER": "m³", "TEMPERATURE": "°C"}[metric.value]
    return None


def parse_timestamp(raw: str) -> datetime | None:
    value = raw.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                parsed = datetime.strptime(raw.strip(), fmt).replace(tzinfo=timezone.utc)
                break
            except ValueError:
                continue
        else:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


@ingestion_router.post("/preview", response_model=ImportPreviewResponse)
async def preview_import(
    organization_id: uuid.UUID,
    building_id: uuid.UUID = Form(...),
    file: UploadFile = File(...),
    context: tuple[Organization, Membership] = Depends(require_organization(MANAGE)),
    db: Session = Depends(get_db),
) -> ImportPreviewResponse:
    if file.content_type not in (None, "", "text/csv", "application/vnd.ms-excel"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unsupported file type")
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="A .csv file is required"
        )
    content = await file.read(MAX_FILE_BYTES + 1)
    if len(content) > MAX_FILE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="File exceeds 5 MB"
        )
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="CSV must be UTF-8 encoded"
        )

    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;")
    except csv.Error:
        dialect = csv.excel
    try:
        list(csv.reader(io.StringIO(text), dialect=dialect, strict=True))
    except csv.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed CSV",
        ) from exc
    try:
        reader = csv.DictReader(io.StringIO(text), dialect=dialect, strict=True)
    except csv.Error as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed CSV",
        ) from exc
    if reader.fieldnames is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="CSV header is required"
        )
    normalized_headers = {header.strip() for header in reader.fieldnames}
    missing = sorted(REQUIRED_COLUMNS - normalized_headers)
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=f"Missing columns: {', '.join(missing)}"
        )

    building = db.scalar(
        select(Building).where(
            Building.id == building_id, Building.organization_id == context[0].id
        )
    )
    if building is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Building not found")

    import_batch = ImportBatch(
        organization_id=context[0].id,
        building_id=building.id,
        filename=file.filename,
        source_sha256=hashlib.sha256(content).hexdigest(),
        row_count=0,
        valid_count=0,
        invalid_count=0,
        duplicate_count=0,
    )
    db.add(import_batch)
    db.flush()

    seen = set()
    preview_rows = []
    valid_count = invalid_count = duplicate_count = 0
    existing_keys = set()
    for existing in db.scalars(
        select(ConsumptionReading).where(
            ConsumptionReading.organization_id == context[0].id,
            ConsumptionReading.building_id == building.id,
        )
    ):
        existing_keys.add(
            (
                existing.building_id,
                existing.measurement_type,
                existing.timestamp,
                existing.value,
                existing.unit,
            )
        )

    for index, row in enumerate(reader, start=2):
        if index - 1 > MAX_ROWS:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="CSV exceeds 5000 rows"
            )
        raw = {
            str(key).strip(): (value.strip() if isinstance(value, str) else value)
            for key, value in row.items()
        }
        errors = []
        metric = None
        timestamp = None
        value = None
        unit = None
        try:
            metric_value = raw.get("metric_type", "").upper()
            metric = MeasurementType(metric_value)
        except (KeyError, ValueError):
            errors.append("Unsupported metric_type")
        try:
            row_building = uuid.UUID(raw.get("building_id", ""))
            if row_building != building.id:
                errors.append("building_id does not match selected building")
        except (ValueError, AttributeError):
            errors.append("Invalid building_id")
        timestamp = parse_timestamp(raw.get("timestamp", ""))
        if timestamp is None:
            errors.append("Invalid timestamp")
        try:
            value = Decimal(raw.get("value", ""))
        except (InvalidOperation, AttributeError):
            errors.append("Invalid numeric value")
        if metric and raw.get("unit"):
            unit = canonical_unit(metric, raw["unit"])
            if unit is None:
                errors.append("Unsupported unit")
        else:
            errors.append("Missing unit")
        if (
            value is not None
            and metric == MeasurementType.TEMPERATURE
            and not (-100 <= value <= 150)
        ):
            errors.append("Temperature outside supported range")
        if (
            value is not None
            and metric in (MeasurementType.ELECTRICITY, MeasurementType.WATER)
            and value < 0
        ):
            errors.append("Negative value not allowed")

        duplicate = False
        if metric and timestamp and value is not None and unit:
            key = (building.id, metric, timestamp, value, unit)
            duplicate = key in seen or key in existing_keys
            seen.add(key)
        if duplicate:
            duplicate_count += 1
        if errors:
            invalid_count += 1
        elif not duplicate:
            valid_count += 1

        preview_rows.append(
            ImportPreviewRow(
                import_id=import_batch.id,
                row_number=index,
                raw=raw,
                measurement_type=metric.value if metric else None,
                timestamp=timestamp,
                value=value,
                unit=unit,
                valid=not errors and not duplicate,
                duplicate=duplicate,
                errors=errors,
            )
        )
    db.add_all(preview_rows)
    import_batch.row_count = len(preview_rows)
    import_batch.valid_count = valid_count
    import_batch.invalid_count = invalid_count
    import_batch.duplicate_count = duplicate_count
    import_batch.summary = {
        "valid_rows": valid_count,
        "invalid_rows": invalid_count,
        "duplicate_rows": duplicate_count,
    }
    db.commit()

    return ImportPreviewResponse(
        import_id=import_batch.id,
        filename=file.filename,
        status=import_batch.status,
        total_rows=len(preview_rows),
        valid_rows=valid_count,
        invalid_rows=invalid_count,
        duplicate_rows=duplicate_count,
        can_commit=valid_count > 0,
        rows=[
            PreviewRow.model_validate(
                {
                    "row_number": row.row_number,
                    "raw": row.raw,
                    "measurement_type": row.measurement_type,
                    "timestamp": row.timestamp,
                    "value": row.value,
                    "unit": row.unit,
                    "valid": row.valid,
                    "duplicate": row.duplicate,
                    "errors": row.errors,
                }
            )
            for row in preview_rows
        ],
    )


@ingestion_router.post("/{import_id}/commit", response_model=ImportSummary)
def commit_import(
    organization_id: uuid.UUID,
    import_id: uuid.UUID,
    request: CommitRequest | None = Body(default=None),
    context: tuple[Organization, Membership] = Depends(require_organization(MANAGE)),
    db: Session = Depends(get_db),
) -> ImportSummary:
    import_batch = db.scalar(
        select(ImportBatch)
        .where(
            ImportBatch.id == import_id,
            ImportBatch.organization_id == context[0].id,
        )
        .with_for_update()
    )
    if import_batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import not found")
    if import_batch.status == ImportStatus.COMMITTED:
        return ImportSummary(
            import_id=import_batch.id,
            status=import_batch.status,
            imported_count=import_batch.imported_count,
            duplicate_count=import_batch.duplicate_count,
            invalid_count=import_batch.invalid_count,
        )
    if import_batch.invalid_count and (request is None or not request.acknowledge_invalid_rows):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Invalid rows require explicit acknowledgement",
        )
    rows = db.scalars(
        select(ImportPreviewRow).where(
            ImportPreviewRow.import_id == import_id, ImportPreviewRow.valid
        )
    )
    imported = 0
    try:
        for row in rows:
            exists = db.scalar(
                select(ConsumptionReading).where(
                    ConsumptionReading.organization_id == context[0].id,
                    ConsumptionReading.building_id == import_batch.building_id,
                    ConsumptionReading.measurement_type == MeasurementType(row.measurement_type),
                    ConsumptionReading.timestamp == row.timestamp,
                    ConsumptionReading.value == row.value,
                    ConsumptionReading.unit == row.unit,
                )
            )
            if exists:
                continue
            db.add(
                ConsumptionReading(
                    organization_id=context[0].id,
                    building_id=import_batch.building_id,
                    import_id=import_batch.id,
                    measurement_type=MeasurementType(row.measurement_type),
                    timestamp=row.timestamp,
                    value=row.value,
                    unit=row.unit,
                )
            )
            imported += 1
        import_batch.status = ImportStatus.COMMITTED
        import_batch.imported_count = imported
        import_batch.committed_at = datetime.now(timezone.utc)
        db.commit()
    except IntegrityError:
        db.rollback()
        committed = db.scalar(
            select(ImportBatch).where(
                ImportBatch.id == import_id,
                ImportBatch.organization_id == context[0].id,
            )
        )
        if committed is not None and committed.status == ImportStatus.COMMITTED:
            return ImportSummary(
                import_id=committed.id,
                status=committed.status,
                imported_count=committed.imported_count,
                duplicate_count=committed.duplicate_count,
                invalid_count=committed.invalid_count,
            )
        if committed is not None:
            committed.status = ImportStatus.FAILED
            db.commit()
        raise
    except Exception:
        db.rollback()
        failed = db.scalar(select(ImportBatch).where(ImportBatch.id == import_id))
        if failed is not None:
            failed.status = ImportStatus.FAILED
            db.commit()
        db.commit()
        raise
    return ImportSummary(
        import_id=import_batch.id,
        status=import_batch.status,
        imported_count=imported,
        duplicate_count=import_batch.duplicate_count,
        invalid_count=import_batch.invalid_count,
    )


@ingestion_router.get("", response_model=list[ImportResponse])
def list_imports(
    organization_id: uuid.UUID,
    context: tuple[Organization, Membership] = Depends(require_organization(set(OrganizationRole))),
    db: Session = Depends(get_db),
) -> list[ImportBatch]:
    return list(
        db.scalars(
            select(ImportBatch)
            .where(ImportBatch.organization_id == context[0].id)
            .order_by(ImportBatch.created_at.desc())
        )
    )


@ingestion_router.get("/{import_id}", response_model=ImportResponse)
def get_import(
    organization_id: uuid.UUID,
    import_id: uuid.UUID,
    context: tuple[Organization, Membership] = Depends(require_organization(set(OrganizationRole))),
    db: Session = Depends(get_db),
) -> ImportBatch:
    batch = db.scalar(
        select(ImportBatch).where(
            ImportBatch.id == import_id, ImportBatch.organization_id == context[0].id
        )
    )
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Import not found")
    return batch
