# Consumption CSV imports

Required UTF-8 CSV columns:

```csv
timestamp,building_id,metric_type,value,unit
2026-01-15T12:00:00Z,BUILDING_UUID,ELECTRICITY,125.5,kWh
2026-01-15T12:00:00Z,BUILDING_UUID,WATER,3.2,m3
2026-01-15T12:00:00Z,BUILDING_UUID,TEMPERATURE,21.4,C
```

`building_id` must match the building selected for preview and belong to the selected organization.

Supported metrics and canonical units:

- `ELECTRICITY`: canonical `kWh`
- `WATER`: canonical `m³`
- `TEMPERATURE`: canonical `°C`

Timestamps are parsed as ISO 8601 or documented `%Y/%m/%d %H:%M:%S` and `%Y-%m-%d %H:%M` formats and stored as UTC.

Duplicates are identified by `(organization_id, building_id, measurement_type, UTC timestamp, numeric value, canonical unit)`. A row duplicated in the CSV or already persisted is reported as duplicate. Repeated commit is not an additional insert.

Uploads are limited to 5 MiB and 5,000 data rows. Invalid rows are reported without silent discard.

## Partial imports

If an import contains valid and invalid rows, preview retains both sets. The commit endpoint only inserts rows marked valid and requires `acknowledge_invalid_rows: true` when the preview has invalid rows. Duplicate rows are rejected/not inserted and remain inspectable in preview. The import summary reports valid/imported, invalid and duplicate counts. Repeated commit returns the persisted committed summary and does not create duplicate readings.
