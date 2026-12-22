import math
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.domains.analytics.repository import (
    RawMetricAggregate,
    RawOverviewPairRow,
    building_exists_in_org,
    count_buildings_in_scope,
    query_conflicting_timestamp_count,
    query_ingestion_quality,
    query_metric_aggregates,
    query_overview_window_pair,
    query_period_buckets,
)
from app.domains.analytics.schemas import (
    AGGREGATION_METHODS,
    CANONICAL_UNITS,
    DEFAULT_WINDOW_DAYS,
    MAX_OVERVIEW_RANGE_DAYS,
    MAX_RANGE_DAYS_BY_PERIOD,
    AdditiveOverviewMetric,
    AggregationMethod,
    AnalyticsOverviewResponse,
    AnalyticsWindow,
    ComparisonWindow,
    IngestionQualitySummary,
    MetricAggregate,
    MetricStatus,
    PeriodBucket,
    TemperatureOverviewMetric,
    TrendPeriod,
)
from app.domains.ingestion.models import MeasurementType

SIX_DP = Decimal("0.000001")
TWO_DP = Decimal("0.01")


class AnalyticsValidationError(ValueError):
    """Raised when analytics query parameters violate business constraints."""


class BuildingNotFoundError(LookupError):
    """Raised when a building filter is missing or belongs to another organization."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_utc_timestamp(value: datetime | date | str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    else:
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError as exc:
            raise AnalyticsValidationError(f"Invalid timestamp: {value}") from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _window_days(from_ts: datetime, to_ts: datetime) -> int:
    return max(1, math.ceil((to_ts - from_ts).total_seconds() / 86400))


def resolve_window(
    from_ts: datetime | date | str | None,
    to_ts: datetime | date | str | None,
    *,
    max_days: int = MAX_OVERVIEW_RANGE_DAYS,
    now: datetime | None = None,
) -> AnalyticsWindow:
    current = (now or _utc_now()).astimezone(timezone.utc)
    start_of_tomorrow = datetime(
        current.year, current.month, current.day, tzinfo=timezone.utc
    ) + timedelta(days=1)

    end = parse_utc_timestamp(to_ts) if to_ts is not None else start_of_tomorrow
    start = (
        parse_utc_timestamp(from_ts)
        if from_ts is not None
        else end - timedelta(days=DEFAULT_WINDOW_DAYS)
    )
    if start >= end:
        raise AnalyticsValidationError("'from' must be strictly before 'to'")
    if (end - start) > timedelta(days=max_days):
        raise AnalyticsValidationError(f"Date range exceeds maximum of {max_days} days")
    return AnalyticsWindow(from_ts=start, to_ts=end, days=_window_days(start, end))


def resolve_comparison_window(
    primary: AnalyticsWindow,
    compare_from: datetime | date | str | None,
    compare_to: datetime | date | str | None,
    *,
    max_days: int = MAX_OVERVIEW_RANGE_DAYS,
) -> ComparisonWindow:
    if (compare_from is None) != (compare_to is None):
        raise AnalyticsValidationError(
            "Both compare_from and compare_to must be provided together"
        )
    primary_duration = primary.to_ts - primary.from_ts
    if compare_from is None or compare_to is None:
        start = primary.from_ts - primary_duration
        end = primary.from_ts
    else:
        start = parse_utc_timestamp(compare_from)
        end = parse_utc_timestamp(compare_to)
        if start >= end:
            raise AnalyticsValidationError("'compare_from' must be strictly before 'compare_to'")
        if (end - start) > timedelta(days=max_days):
            raise AnalyticsValidationError(
                f"Comparison date range exceeds maximum of {max_days} days"
            )
    return ComparisonWindow(
        from_ts=start,
        to_ts=end,
        days=_window_days(start, end),
        duration_mismatch=(end - start) != primary_duration,
    )


def resolve_building_scope(
    db: Session,
    organization_id: uuid.UUID,
    building_id: uuid.UUID | None,
) -> uuid.UUID | None:
    if building_id is None:
        return None
    if not building_exists_in_org(db, organization_id, building_id):
        raise BuildingNotFoundError("Building not found")
    return building_id


def quantize_value(
    value: Decimal | None,
    measurement_type: MeasurementType,
    *,
    is_average: bool = False,
) -> Decimal | None:
    if value is None:
        return None
    precision = (
        TWO_DP if (is_average and measurement_type == MeasurementType.TEMPERATURE) else SIX_DP
    )
    return value.quantize(precision, rounding=ROUND_HALF_UP)


def compute_additive_change(
    current_total: Decimal | None,
    previous_total: Decimal | None,
) -> tuple[Decimal | None, float | None]:
    if current_total is None or previous_total is None:
        return None, None
    absolute_change = (current_total - previous_total).quantize(SIX_DP, rounding=ROUND_HALF_UP)
    if previous_total <= 0:
        return absolute_change, None
    pct = float(((current_total - previous_total) / previous_total) * Decimal("100"))
    return absolute_change, round(pct, 2)


def classify_bucket(
    period_start: datetime,
    period_end: datetime,
    reading_count: int,
    window: AnalyticsWindow,
    now: datetime,
) -> tuple[bool, bool]:
    start_utc = period_start.astimezone(timezone.utc)
    end_utc = period_end.astimezone(timezone.utc)
    now_utc = now.astimezone(timezone.utc)
    is_missing = reading_count == 0
    is_incomplete = start_utc < window.from_ts or end_utc > window.to_ts or end_utc > now_utc
    return is_missing, is_incomplete


def _to_metric_aggregate(
    measurement_type: MeasurementType,
    raw: RawMetricAggregate | None,
) -> MetricAggregate:
    aggregation = AGGREGATION_METHODS[measurement_type]
    unit = CANONICAL_UNITS[measurement_type]
    if raw is None or raw.reading_count == 0:
        return MetricAggregate(
            measurement_type=measurement_type,
            unit=unit,
            aggregation=aggregation,
            status=MetricStatus.NO_DATA,
            reading_count=0,
            zero_value_count=0,
            sum_value=None,
            avg_value=None,
            min_value=None,
            max_value=None,
            days_with_data=0,
            first_timestamp=None,
            last_timestamp=None,
        )
    sum_val = (
        quantize_value(raw.sum_value, measurement_type)
        if aggregation == AggregationMethod.SUM
        else None
    )
    avg_val = quantize_value(raw.avg_value, measurement_type, is_average=True)
    return MetricAggregate(
        measurement_type=measurement_type,
        unit=unit,
        aggregation=aggregation,
        status=MetricStatus.HAS_DATA,
        reading_count=raw.reading_count,
        zero_value_count=raw.zero_value_count,
        sum_value=sum_val,
        avg_value=avg_val,
        min_value=quantize_value(raw.min_value, measurement_type),
        max_value=quantize_value(raw.max_value, measurement_type),
        days_with_data=raw.days_with_data,
        first_timestamp=raw.first_timestamp.astimezone(timezone.utc)
        if raw.first_timestamp
        else None,
        last_timestamp=raw.last_timestamp.astimezone(timezone.utc) if raw.last_timestamp else None,
    )


def aggregate_metrics(
    db: Session,
    organization_id: uuid.UUID,
    window: AnalyticsWindow,
    *,
    building_id: uuid.UUID | None = None,
    measurement_type: MeasurementType | None = None,
    include_archived: bool = True,
) -> dict[MeasurementType, MetricAggregate]:
    scoped_building = resolve_building_scope(db, organization_id, building_id)
    rows = query_metric_aggregates(
        db,
        organization_id,
        window,
        building_id=scoped_building,
        measurement_type=measurement_type,
        include_archived=include_archived,
    )
    by_type = {row.measurement_type: row for row in rows}
    requested = [measurement_type] if measurement_type is not None else list(MeasurementType)
    return {metric: _to_metric_aggregate(metric, by_type.get(metric)) for metric in requested}


def fetch_period_buckets(
    db: Session,
    organization_id: uuid.UUID,
    measurement_type: MeasurementType,
    period: TrendPeriod,
    window: AnalyticsWindow,
    *,
    building_id: uuid.UUID | None = None,
    include_archived: bool = True,
    now: datetime | None = None,
) -> list[PeriodBucket]:
    max_days = MAX_RANGE_DAYS_BY_PERIOD[period]
    if (window.to_ts - window.from_ts) > timedelta(days=max_days):
        raise AnalyticsValidationError(
            f"Date range exceeds maximum of {max_days} days for '{period.value}' period"
        )
    scoped_building = resolve_building_scope(db, organization_id, building_id)
    current = (now or _utc_now()).astimezone(timezone.utc)
    raw_buckets = query_period_buckets(
        db,
        organization_id,
        measurement_type,
        period,
        window,
        building_id=scoped_building,
        include_archived=include_archived,
    )
    is_additive = AGGREGATION_METHODS[measurement_type] == AggregationMethod.SUM
    results: list[PeriodBucket] = []
    for raw in raw_buckets:
        is_missing, is_incomplete = classify_bucket(
            raw.period_start,
            raw.period_end,
            raw.reading_count,
            window,
            current,
        )
        if is_missing:
            value = None
            min_value = None
            max_value = None
        elif is_additive:
            value = quantize_value(raw.sum_value, measurement_type)
            min_value = None
            max_value = None
        else:
            value = quantize_value(raw.avg_value, measurement_type, is_average=True)
            min_value = quantize_value(raw.min_value, measurement_type)
            max_value = quantize_value(raw.max_value, measurement_type)
        results.append(
            PeriodBucket(
                period_start=raw.period_start.astimezone(timezone.utc),
                period_end=raw.period_end.astimezone(timezone.utc),
                reading_count=raw.reading_count,
                value=value,
                min_value=min_value,
                max_value=max_value,
                is_missing=is_missing,
                is_incomplete=is_incomplete,
            )
        )
    return results


def count_conflicting_timestamps(
    db: Session,
    organization_id: uuid.UUID,
    window: AnalyticsWindow,
    *,
    building_id: uuid.UUID | None = None,
    measurement_type: MeasurementType | None = None,
    include_archived: bool = True,
) -> int:
    scoped_building = resolve_building_scope(db, organization_id, building_id)
    return query_conflicting_timestamp_count(
        db,
        organization_id,
        window,
        building_id=scoped_building,
        measurement_type=measurement_type,
        include_archived=include_archived,
    )


def fetch_ingestion_quality(
    db: Session,
    organization_id: uuid.UUID,
    window: AnalyticsWindow,
    *,
    building_id: uuid.UUID | None = None,
) -> IngestionQualitySummary:
    scoped_building = resolve_building_scope(db, organization_id, building_id)
    return query_ingestion_quality(
        db,
        organization_id,
        window,
        building_id=scoped_building,
    )


def _coverage_ratio(days_with_data: int, total_days: int) -> float:
    if total_days <= 0:
        return 0.0
    return round(min(1.0, days_with_data / total_days), 4)


def _build_additive_overview(
    metric: MeasurementType,
    row: RawOverviewPairRow | None,
    total_days: int,
) -> AdditiveOverviewMetric:
    unit = CANONICAL_UNITS[metric]
    if row is None:
        return AdditiveOverviewMetric(
            measurement_type=metric,
            unit=unit,
            status=MetricStatus.NO_DATA,
            total=None,
            reading_count=0,
            zero_value_count=0,
            previous_total=None,
            previous_reading_count=0,
            absolute_change=None,
            percentage_change=None,
            days_with_data=0,
            total_days=total_days,
            coverage_ratio=0.0,
            first_timestamp=None,
            last_timestamp=None,
        )
    has_cur = row.reading_count > 0
    has_prev = row.previous_reading_count > 0
    total = quantize_value(row.sum_value, metric) if has_cur else None
    previous_total = quantize_value(row.previous_sum_value, metric) if has_prev else None
    abs_change, pct_change = compute_additive_change(total, previous_total)
    return AdditiveOverviewMetric(
        measurement_type=metric,
        unit=unit,
        status=MetricStatus.HAS_DATA if has_cur else MetricStatus.NO_DATA,
        total=total,
        reading_count=row.reading_count,
        zero_value_count=row.zero_value_count,
        previous_total=previous_total,
        previous_reading_count=row.previous_reading_count,
        absolute_change=abs_change,
        percentage_change=pct_change,
        days_with_data=row.days_with_data,
        total_days=total_days,
        coverage_ratio=_coverage_ratio(row.days_with_data, total_days),
        first_timestamp=row.first_timestamp.astimezone(timezone.utc)
        if row.first_timestamp
        else None,
        last_timestamp=row.last_timestamp.astimezone(timezone.utc) if row.last_timestamp else None,
    )


def _build_temperature_overview(
    row: RawOverviewPairRow | None,
    total_days: int,
) -> TemperatureOverviewMetric:
    metric = MeasurementType.TEMPERATURE
    unit = CANONICAL_UNITS[metric]
    if row is None:
        return TemperatureOverviewMetric(
            measurement_type=metric,
            unit=unit,
            status=MetricStatus.NO_DATA,
            average=None,
            min=None,
            max=None,
            reading_count=0,
            previous_average=None,
            previous_reading_count=0,
            average_delta=None,
            days_with_data=0,
            total_days=total_days,
            coverage_ratio=0.0,
            first_timestamp=None,
            last_timestamp=None,
        )
    has_cur = row.reading_count > 0
    has_prev = row.previous_reading_count > 0
    average = quantize_value(row.avg_value, metric, is_average=True) if has_cur else None
    prev_average = (
        quantize_value(row.previous_avg_value, metric, is_average=True) if has_prev else None
    )
    average_delta = (
        (average - prev_average).quantize(TWO_DP, rounding=ROUND_HALF_UP)
        if average is not None and prev_average is not None
        else None
    )
    return TemperatureOverviewMetric(
        measurement_type=metric,
        unit=unit,
        status=MetricStatus.HAS_DATA if has_cur else MetricStatus.NO_DATA,
        average=average,
        min=quantize_value(row.min_value, metric) if has_cur else None,
        max=quantize_value(row.max_value, metric) if has_cur else None,
        reading_count=row.reading_count,
        previous_average=prev_average,
        previous_reading_count=row.previous_reading_count,
        average_delta=average_delta,
        days_with_data=row.days_with_data,
        total_days=total_days,
        coverage_ratio=_coverage_ratio(row.days_with_data, total_days),
        first_timestamp=row.first_timestamp.astimezone(timezone.utc)
        if row.first_timestamp
        else None,
        last_timestamp=row.last_timestamp.astimezone(timezone.utc) if row.last_timestamp else None,
    )


def get_consumption_overview(
    db: Session,
    organization_id: uuid.UUID,
    *,
    building_id: uuid.UUID | None = None,
    from_ts: datetime | date | str | None = None,
    to_ts: datetime | date | str | None = None,
    compare_from: datetime | date | str | None = None,
    compare_to: datetime | date | str | None = None,
    include_archived: bool = True,
    now: datetime | None = None,
) -> AnalyticsOverviewResponse:
    scoped_building = resolve_building_scope(db, organization_id, building_id)
    window = resolve_window(from_ts, to_ts, max_days=MAX_OVERVIEW_RANGE_DAYS, now=now)
    comparison_window = resolve_comparison_window(
        window,
        compare_from,
        compare_to,
        max_days=MAX_OVERVIEW_RANGE_DAYS,
    )
    pair_rows = query_overview_window_pair(
        db,
        organization_id,
        window,
        comparison_window,
        building_id=scoped_building,
        include_archived=include_archived,
    )
    by_type = {row.measurement_type: row for row in pair_rows}
    electricity = _build_additive_overview(
        MeasurementType.ELECTRICITY, by_type.get(MeasurementType.ELECTRICITY), window.days
    )
    water = _build_additive_overview(
        MeasurementType.WATER, by_type.get(MeasurementType.WATER), window.days
    )
    temperature = _build_temperature_overview(
        by_type.get(MeasurementType.TEMPERATURE), window.days
    )
    total_reading_count = (
        electricity.reading_count + water.reading_count + temperature.reading_count
    )
    building_count = count_buildings_in_scope(
        db,
        organization_id,
        building_id=scoped_building,
        include_archived=include_archived,
    )
    return AnalyticsOverviewResponse(
        organization_id=organization_id,
        building_id=scoped_building,
        timezone="UTC",
        include_archived=include_archived,
        window=window,
        comparison_window=comparison_window,
        has_data=total_reading_count > 0,
        total_reading_count=total_reading_count,
        building_count=building_count,
        electricity=electricity,
        water=water,
        temperature=temperature,
    )
