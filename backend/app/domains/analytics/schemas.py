import enum
import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.domains.ingestion.models import MeasurementType


class TrendPeriod(str, enum.Enum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


class MetricStatus(str, enum.Enum):
    HAS_DATA = "HAS_DATA"
    NO_DATA = "NO_DATA"


class AggregationMethod(str, enum.Enum):
    SUM = "SUM"
    AVG = "AVG"


CANONICAL_UNITS: dict[MeasurementType, str] = {
    MeasurementType.ELECTRICITY: "kWh",
    MeasurementType.WATER: "m³",
    MeasurementType.TEMPERATURE: "°C",
}

AGGREGATION_METHODS: dict[MeasurementType, AggregationMethod] = {
    MeasurementType.ELECTRICITY: AggregationMethod.SUM,
    MeasurementType.WATER: AggregationMethod.SUM,
    MeasurementType.TEMPERATURE: AggregationMethod.AVG,
}

DEFAULT_WINDOW_DAYS = 30
MAX_OVERVIEW_RANGE_DAYS = 366
MAX_RANGE_DAYS_BY_PERIOD: dict[TrendPeriod, int] = {
    TrendPeriod.DAILY: 366,
    TrendPeriod.WEEKLY: 730,
    TrendPeriod.MONTHLY: 1826,
}


class AnalyticsWindow(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_ts: datetime = Field(serialization_alias="from")
    to_ts: datetime = Field(serialization_alias="to")
    days: int


class ComparisonWindow(AnalyticsWindow):
    duration_mismatch: bool


class MetricAggregate(BaseModel):
    measurement_type: MeasurementType
    unit: str
    aggregation: AggregationMethod
    status: MetricStatus
    reading_count: int
    zero_value_count: int
    sum_value: Decimal | None = None
    avg_value: Decimal | None = None
    min_value: Decimal | None = None
    max_value: Decimal | None = None
    days_with_data: int
    first_timestamp: datetime | None = None
    last_timestamp: datetime | None = None


class PeriodBucket(BaseModel):
    period_start: datetime
    period_end: datetime
    reading_count: int
    value: Decimal | None = None
    min_value: Decimal | None = None
    max_value: Decimal | None = None
    is_missing: bool
    is_incomplete: bool


class IngestionQualitySummary(BaseModel):
    batch_count: int
    committed_batch_count: int
    failed_batch_count: int
    invalid_row_count: int
    duplicate_row_count: int
    imported_row_count: int


class AdditiveOverviewMetric(BaseModel):
    measurement_type: MeasurementType
    unit: str
    status: MetricStatus
    total: Decimal | None = None
    reading_count: int
    zero_value_count: int
    previous_total: Decimal | None = None
    previous_reading_count: int
    absolute_change: Decimal | None = None
    percentage_change: float | None = None
    days_with_data: int
    total_days: int
    coverage_ratio: float
    first_timestamp: datetime | None = None
    last_timestamp: datetime | None = None


class TemperatureOverviewMetric(BaseModel):
    measurement_type: MeasurementType
    unit: str
    status: MetricStatus
    average: Decimal | None = None
    min: Decimal | None = None
    max: Decimal | None = None
    reading_count: int
    previous_average: Decimal | None = None
    previous_reading_count: int
    average_delta: Decimal | None = None
    days_with_data: int
    total_days: int
    coverage_ratio: float
    first_timestamp: datetime | None = None
    last_timestamp: datetime | None = None


class AnalyticsOverviewResponse(BaseModel):
    organization_id: uuid.UUID
    building_id: uuid.UUID | None = None
    timezone: str = "UTC"
    include_archived: bool
    window: AnalyticsWindow
    comparison_window: ComparisonWindow
    has_data: bool
    total_reading_count: int
    building_count: int
    electricity: AdditiveOverviewMetric
    water: AdditiveOverviewMetric
    temperature: TemperatureOverviewMetric
