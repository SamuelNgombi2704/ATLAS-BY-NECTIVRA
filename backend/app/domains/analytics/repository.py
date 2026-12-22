import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.domains.analytics.schemas import AnalyticsWindow, IngestionQualitySummary, TrendPeriod
from app.domains.buildings.models import Building
from app.domains.ingestion.models import MeasurementType

PERIOD_SQL_CONFIG: dict[TrendPeriod, tuple[str, str]] = {
    TrendPeriod.DAILY: ("day", "1 day"),
    TrendPeriod.WEEKLY: ("week", "1 week"),
    TrendPeriod.MONTHLY: ("month", "1 month"),
}


@dataclass(frozen=True)
class RawMetricAggregate:
    measurement_type: MeasurementType
    reading_count: int
    zero_value_count: int
    sum_value: Decimal | None
    avg_value: Decimal | None
    min_value: Decimal | None
    max_value: Decimal | None
    days_with_data: int
    first_timestamp: datetime | None
    last_timestamp: datetime | None


@dataclass(frozen=True)
class RawPeriodBucket:
    period_start: datetime
    period_end: datetime
    reading_count: int
    sum_value: Decimal | None
    avg_value: Decimal | None
    min_value: Decimal | None
    max_value: Decimal | None


def building_exists_in_org(
    db: Session,
    organization_id: uuid.UUID,
    building_id: uuid.UUID,
) -> bool:
    found = db.scalar(
        select(Building.id).where(
            Building.id == building_id,
            Building.organization_id == organization_id,
        )
    )
    return found is not None


def _building_filter_sql(
    *,
    include_archived: bool,
    building_id: uuid.UUID | None,
) -> tuple[str, str]:
    join_sql = ""
    where_parts: list[str] = []
    if not include_archived:
        join_sql = (
            "JOIN buildings b ON b.id = cr.building_id "
            "AND b.organization_id = cr.organization_id"
        )
        where_parts.append("AND b.archived_at IS NULL")
    if building_id is not None:
        where_parts.append("AND cr.building_id = :building_id")
    return join_sql, " ".join(where_parts)


def query_metric_aggregates(
    db: Session,
    organization_id: uuid.UUID,
    window: AnalyticsWindow,
    *,
    building_id: uuid.UUID | None = None,
    measurement_type: MeasurementType | None = None,
    include_archived: bool = True,
) -> list[RawMetricAggregate]:
    join_sql, extra_where = _building_filter_sql(
        include_archived=include_archived, building_id=building_id
    )
    params: dict[str, Any] = {
        "organization_id": organization_id,
        "from_ts": window.from_ts,
        "to_ts": window.to_ts,
    }
    if building_id is not None:
        params["building_id"] = building_id
    metric_clause = ""
    if measurement_type is not None:
        metric_clause = "AND cr.measurement_type = CAST(:measurement_type AS measurement_type)"
        params["measurement_type"] = measurement_type.value

    statement = text(
        f"""
        SELECT
            cr.measurement_type AS measurement_type,
            COUNT(*)::integer AS reading_count,
            COUNT(*) FILTER (WHERE cr.value = 0)::integer AS zero_value_count,
            CASE
                WHEN cr.measurement_type <> 'TEMPERATURE' THEN SUM(cr.value)
                ELSE NULL
            END AS sum_value,
            AVG(cr.value) AS avg_value,
            MIN(cr.value) AS min_value,
            MAX(cr.value) AS max_value,
            COUNT(DISTINCT date_trunc('day', cr.timestamp AT TIME ZONE 'UTC'))::integer
                AS days_with_data,
            MIN(cr.timestamp) AS first_timestamp,
            MAX(cr.timestamp) AS last_timestamp
        FROM consumption_readings cr
        {join_sql}
        WHERE cr.organization_id = :organization_id
          AND cr.timestamp >= :from_ts
          AND cr.timestamp < :to_ts
          AND cr.unit = CASE cr.measurement_type
              WHEN 'ELECTRICITY' THEN 'kWh'
              WHEN 'WATER' THEN 'm³'
              WHEN 'TEMPERATURE' THEN '°C'
          END
          {metric_clause}
          {extra_where}
        GROUP BY cr.measurement_type
        ORDER BY cr.measurement_type
        """
    )
    rows = db.execute(statement, params).mappings().all()
    return [
        RawMetricAggregate(
            measurement_type=MeasurementType(str(row["measurement_type"])),
            reading_count=int(row["reading_count"]),
            zero_value_count=int(row["zero_value_count"]),
            sum_value=row["sum_value"],
            avg_value=row["avg_value"],
            min_value=row["min_value"],
            max_value=row["max_value"],
            days_with_data=int(row["days_with_data"]),
            first_timestamp=row["first_timestamp"],
            last_timestamp=row["last_timestamp"],
        )
        for row in rows
    ]


def query_period_buckets(
    db: Session,
    organization_id: uuid.UUID,
    measurement_type: MeasurementType,
    period: TrendPeriod,
    window: AnalyticsWindow,
    *,
    building_id: uuid.UUID | None = None,
    include_archived: bool = True,
) -> list[RawPeriodBucket]:
    trunc_unit, step_interval = PERIOD_SQL_CONFIG[period]
    join_sql, extra_where = _building_filter_sql(
        include_archived=include_archived, building_id=building_id
    )
    canonical_unit = {
        MeasurementType.ELECTRICITY: "kWh",
        MeasurementType.WATER: "m³",
        MeasurementType.TEMPERATURE: "°C",
    }[measurement_type]
    params: dict[str, Any] = {
        "organization_id": organization_id,
        "measurement_type": measurement_type.value,
        "canonical_unit": canonical_unit,
        "from_ts": window.from_ts,
        "to_ts": window.to_ts,
        "trunc_unit": trunc_unit,
        "step_interval": step_interval,
    }
    if building_id is not None:
        params["building_id"] = building_id

    # Compute buckets in UTC timestamp-without-timezone space so server timezone/DST
    # settings can never shift daily, ISO-weekly, or monthly boundaries.
    statement = text(
        f"""
        WITH buckets AS (
            SELECT generate_series(
                date_trunc(:trunc_unit, CAST(:from_ts AS timestamptz) AT TIME ZONE 'UTC'),
                date_trunc(
                    :trunc_unit,
                    (CAST(:to_ts AS timestamptz) - INTERVAL '1 microsecond') AT TIME ZONE 'UTC'
                ),
                CAST(:step_interval AS interval)
            ) AS bucket_start_utc
        ),
        agg AS (
            SELECT
                date_trunc(:trunc_unit, cr.timestamp AT TIME ZONE 'UTC') AS bucket_start_utc,
                COUNT(*)::integer AS reading_count,
                CASE
                    WHEN CAST(:measurement_type AS measurement_type) <> 'TEMPERATURE'
                        THEN SUM(cr.value)
                    ELSE NULL
                END AS sum_value,
                AVG(cr.value) AS avg_value,
                MIN(cr.value) AS min_value,
                MAX(cr.value) AS max_value
            FROM consumption_readings cr
            {join_sql}
            WHERE cr.organization_id = :organization_id
              AND cr.measurement_type = CAST(:measurement_type AS measurement_type)
              AND cr.unit = :canonical_unit
              AND cr.timestamp >= :from_ts
              AND cr.timestamp < :to_ts
              {extra_where}
            GROUP BY date_trunc(:trunc_unit, cr.timestamp AT TIME ZONE 'UTC')
        )
        SELECT
            (b.bucket_start_utc AT TIME ZONE 'UTC') AS period_start,
            ((b.bucket_start_utc + CAST(:step_interval AS interval)) AT TIME ZONE 'UTC')
                AS period_end,
            COALESCE(a.reading_count, 0)::integer AS reading_count,
            a.sum_value AS sum_value,
            a.avg_value AS avg_value,
            a.min_value AS min_value,
            a.max_value AS max_value
        FROM buckets b
        LEFT JOIN agg a ON a.bucket_start_utc = b.bucket_start_utc
        ORDER BY b.bucket_start_utc ASC
        """
    )
    rows = db.execute(statement, params).mappings().all()
    return [
        RawPeriodBucket(
            period_start=row["period_start"],
            period_end=row["period_end"],
            reading_count=int(row["reading_count"]),
            sum_value=row["sum_value"],
            avg_value=row["avg_value"],
            min_value=row["min_value"],
            max_value=row["max_value"],
        )
        for row in rows
    ]


def query_conflicting_timestamp_count(
    db: Session,
    organization_id: uuid.UUID,
    window: AnalyticsWindow,
    *,
    building_id: uuid.UUID | None = None,
    measurement_type: MeasurementType | None = None,
    include_archived: bool = True,
) -> int:
    join_sql, extra_where = _building_filter_sql(
        include_archived=include_archived, building_id=building_id
    )
    params: dict[str, Any] = {
        "organization_id": organization_id,
        "from_ts": window.from_ts,
        "to_ts": window.to_ts,
    }
    if building_id is not None:
        params["building_id"] = building_id
    metric_clause = ""
    if measurement_type is not None:
        metric_clause = "AND cr.measurement_type = CAST(:measurement_type AS measurement_type)"
        params["measurement_type"] = measurement_type.value

    statement = text(
        f"""
        SELECT COUNT(*)::integer
        FROM (
            SELECT cr.building_id, cr.measurement_type, cr.timestamp
            FROM consumption_readings cr
            {join_sql}
            WHERE cr.organization_id = :organization_id
              AND cr.timestamp >= :from_ts
              AND cr.timestamp < :to_ts
              {metric_clause}
              {extra_where}
            GROUP BY cr.building_id, cr.measurement_type, cr.timestamp
            HAVING COUNT(*) > 1
        ) conflicts
        """
    )
    count = db.scalar(statement, params)
    return int(count or 0)


def query_ingestion_quality(
    db: Session,
    organization_id: uuid.UUID,
    window: AnalyticsWindow,
    *,
    building_id: uuid.UUID | None = None,
) -> IngestionQualitySummary:
    params: dict[str, Any] = {
        "organization_id": organization_id,
        "from_ts": window.from_ts,
        "to_ts": window.to_ts,
    }
    building_clause = ""
    if building_id is not None:
        building_clause = "AND ib.building_id = :building_id"
        params["building_id"] = building_id

    statement = text(
        f"""
        SELECT
            COUNT(*)::integer AS batch_count,
            COUNT(*) FILTER (WHERE ib.status = 'COMMITTED')::integer AS committed_batch_count,
            COUNT(*) FILTER (WHERE ib.status = 'FAILED')::integer AS failed_batch_count,
            COALESCE(SUM(ib.invalid_count), 0)::integer AS invalid_row_count,
            COALESCE(SUM(ib.duplicate_count), 0)::integer AS duplicate_row_count,
            COALESCE(SUM(ib.imported_count), 0)::integer AS imported_row_count
        FROM import_batches ib
        WHERE ib.organization_id = :organization_id
          AND ib.created_at >= :from_ts
          AND ib.created_at < :to_ts
          {building_clause}
        """
    )
    row = db.execute(statement, params).mappings().one()
    return IngestionQualitySummary(
        batch_count=int(row["batch_count"]),
        committed_batch_count=int(row["committed_batch_count"]),
        failed_batch_count=int(row["failed_batch_count"]),
        invalid_row_count=int(row["invalid_row_count"]),
        duplicate_row_count=int(row["duplicate_row_count"]),
        imported_row_count=int(row["imported_row_count"]),
    )


@dataclass(frozen=True)
class RawOverviewPairRow:
    measurement_type: MeasurementType
    reading_count: int
    zero_value_count: int
    sum_value: Decimal | None
    avg_value: Decimal | None
    min_value: Decimal | None
    max_value: Decimal | None
    days_with_data: int
    first_timestamp: datetime | None
    last_timestamp: datetime | None
    previous_reading_count: int
    previous_sum_value: Decimal | None
    previous_avg_value: Decimal | None


def count_buildings_in_scope(
    db: Session,
    organization_id: uuid.UUID,
    *,
    building_id: uuid.UUID | None = None,
    include_archived: bool = True,
) -> int:
    params: dict[str, Any] = {"organization_id": organization_id}
    clauses = ["b.organization_id = :organization_id"]
    if building_id is not None:
        clauses.append("b.id = :building_id")
        params["building_id"] = building_id
    if not include_archived:
        clauses.append("b.archived_at IS NULL")
    where_sql = " AND ".join(clauses)
    statement = text(f"SELECT COUNT(*)::integer FROM buildings b WHERE {where_sql}")
    return int(db.scalar(statement, params) or 0)


def query_overview_window_pair(
    db: Session,
    organization_id: uuid.UUID,
    window: AnalyticsWindow,
    comparison_window: AnalyticsWindow,
    *,
    building_id: uuid.UUID | None = None,
    include_archived: bool = True,
) -> list[RawOverviewPairRow]:
    join_sql, extra_where = _building_filter_sql(
        include_archived=include_archived, building_id=building_id
    )
    params: dict[str, Any] = {
        "organization_id": organization_id,
        "from_ts": window.from_ts,
        "to_ts": window.to_ts,
        "cmp_from_ts": comparison_window.from_ts,
        "cmp_to_ts": comparison_window.to_ts,
    }
    if building_id is not None:
        params["building_id"] = building_id

    cur_cond = "cr.timestamp >= :from_ts AND cr.timestamp < :to_ts"
    cmp_cond = "cr.timestamp >= :cmp_from_ts AND cr.timestamp < :cmp_to_ts"

    statement = text(
        f"""
        SELECT
            cr.measurement_type AS measurement_type,
            COUNT(*) FILTER (WHERE {cur_cond})::integer AS reading_count,
            COUNT(*) FILTER (WHERE {cur_cond} AND cr.value = 0)::integer AS zero_value_count,
            CASE
                WHEN cr.measurement_type <> 'TEMPERATURE'
                    THEN SUM(cr.value) FILTER (WHERE {cur_cond})
                ELSE NULL
            END AS sum_value,
            AVG(cr.value) FILTER (WHERE {cur_cond}) AS avg_value,
            MIN(cr.value) FILTER (WHERE {cur_cond}) AS min_value,
            MAX(cr.value) FILTER (WHERE {cur_cond}) AS max_value,
            COUNT(DISTINCT date_trunc('day', cr.timestamp AT TIME ZONE 'UTC'))
                FILTER (WHERE {cur_cond})::integer AS days_with_data,
            MIN(cr.timestamp) FILTER (WHERE {cur_cond}) AS first_timestamp,
            MAX(cr.timestamp) FILTER (WHERE {cur_cond}) AS last_timestamp,
            COUNT(*) FILTER (WHERE {cmp_cond})::integer AS previous_reading_count,
            CASE
                WHEN cr.measurement_type <> 'TEMPERATURE'
                    THEN SUM(cr.value) FILTER (WHERE {cmp_cond})
                ELSE NULL
            END AS previous_sum_value,
            AVG(cr.value) FILTER (WHERE {cmp_cond}) AS previous_avg_value
        FROM consumption_readings cr
        {join_sql}
        WHERE cr.organization_id = :organization_id
          AND (({cur_cond}) OR ({cmp_cond}))
          AND cr.unit = CASE cr.measurement_type
              WHEN 'ELECTRICITY' THEN 'kWh'
              WHEN 'WATER' THEN 'm³'
              WHEN 'TEMPERATURE' THEN '°C'
          END
          {extra_where}
        GROUP BY cr.measurement_type
        ORDER BY cr.measurement_type
        """
    )
    rows = db.execute(statement, params).mappings().all()
    return [
        RawOverviewPairRow(
            measurement_type=MeasurementType(str(row["measurement_type"])),
            reading_count=int(row["reading_count"]),
            zero_value_count=int(row["zero_value_count"]),
            sum_value=row["sum_value"],
            avg_value=row["avg_value"],
            min_value=row["min_value"],
            max_value=row["max_value"],
            days_with_data=int(row["days_with_data"]),
            first_timestamp=row["first_timestamp"],
            last_timestamp=row["last_timestamp"],
            previous_reading_count=int(row["previous_reading_count"]),
            previous_sum_value=row["previous_sum_value"],
            previous_avg_value=row["previous_avg_value"],
        )
        for row in rows
    ]
