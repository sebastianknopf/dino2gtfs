# GTFS Field Mapping

The `dino212_default` profile maps selected GTFS fields from DINO data. Mapping settings change field values; they do not create additional GTFS entities.

## Configure a Mapping

1. Select an entity and field from the lists below. GTFS entity and field names must match exactly.
2. Choose `defaults` for a fallback or `overrides` to replace the transformed value.
3. Set a literal value or a quoted template containing one or more `{source.COLUMN}` placeholders. Choose `source` from the entity's DINO context below and `COLUMN` from that DINO table.
4. Enable any required feature or option, then run the conversion with the configuration.

Precedence is **override > implemented value > default**. A default is used only when the implemented value is absent, null, empty, or whitespace-only; zero and `false` are not missing. An override is applied even when its value is `null` or empty. Without a configured mapping, the implementation's normal behavior applies. Required fields and structural constraints are still validated.

Both sections accept strings, numbers, booleans and `null`. Template source names are case-sensitive; DINO column names are case-insensitive. Values substituted into templates are trimmed. Use `{{` and `}}` for literal braces; format specifications and conversions are not supported. Integer and real fields must resolve to valid numbers.

If a referenced row or value is missing or blank, the **entire template** resolves to `null`, even if it also contains literal text. An unknown source or a missing referenced column in an available source table is an error. When multiple related rows match, the last imported matching row is used; see the context notes below for entity-specific selection.

ID and reference fields are not mappable through `defaults` or `overrides`; configure identifiers separately. Area IDs are configured only through `ids.areas`. `stops.zone_id` and `direction_id` are exceptions. Other GTFS entities are not accepted in these sections.

## Implementation Defaults

The following values describe the transformer behavior **without a configured field mapping**. They are distinct from the values in the sample configuration, which may supply defaults or overrides. Mappable fields not listed for an entity are left `null` unless configured.

| Entity | Field | Implemented value or fallback |
|---|---|---|
| `agency` | `agency_name` | First nonblank operator value among `OP_TRADING_NAME`, `OP_LONG_NAME`, and `OP_PUBLIC_SHORT`; an agency name is required. |
| `agency` | `agency_url` | The `OBO_URL` from the last matching `operator_branch_office` row for the selected operator version and code, when non-`null`; otherwise a configured default or override must resolve to a nonblank value. |
| `agency` | `agency_timezone` | No implementation default; a configured default or override must resolve to a nonblank value. |
| `agency` | `agency_phone` | The `OBO_PUBLIC_PHONE` from the last matching `operator_branch_office` row for the selected operator version and code, when non-`null`; otherwise `null` unless configured. |
| `stops` | `stop_name` | Station `STOP_NAME`; boarding stops use their parent station's name. A nonblank name is required. |
| `stops` | `stop_code` | Station `STOP_SHORTNAME` or boarding-point `STOPPING_POINT_SHORTNAME`. |
| `stops` | `stop_lat`, `stop_lon` | WGS84 coordinates from the stop; for boarding stops, use the point, then area, then station coordinates. Missing coordinates fall back to `0.0` with a warning, after configured defaults are considered. |
| `stops` | `location_type` | `1` for stations and `0` for boarding stops. |
| `stops` | `stop_access` | For boarding stops, `0` when `STREET_ACCESS` is zero, `1` when positive, or `null` when blank or absent; negative or non-integer values are errors. Stations use `null`. |
| `stops` | `platform_code` | `null` without a mapping, even if extraction is enabled. |
| `stops` | `zone_id` | When fares v1 is enabled, `stop.FARE_ZONE1_NR`, or `null` when blank or absent. |
| `routes` | `route_short_name`, `route_long_name` | Short name from `line.LINE_NAME`; long name is `null`. At least one name must be present after mapping. |
| `routes` | `route_type` | Resolve `line.MOT_NR` through `means_of_transport_desc.TMOT_NR` and `mapping.mode_of_transport`; if unresolved, a configured default or override is required. |
| `trips` | `trip_headsign` | When headsigns are enabled, use the destination text at the first passenger stop, then the last stop's name; otherwise `null`. |
| `trips` | `trip_short_name` | `trip.TRAIN_NR`, or `null` when blank or absent. |
| `trips` | `direction_id` | `0` for DINO direction `1`, `1` for direction `2`; other values are errors. |
| `trips` | `bikes_allowed` | DINO `BIKE_ALLOWED` values `0` and `1` become GTFS `2` and `1`, respectively; other or missing values become `0`. |
| `stop_times` | `timepoint` | `null`. |
| `notices` | `display_text` | `notice.NOTICE_TEXT`; a blank notice is skipped with a warning, and text over 250 characters is truncated. |
| `areas` | `area_name` | `fare_zone.FARE_ZONE_LONG_NAME`, or `null` when blank or absent. |
| `ticketing_deep_links` | `web_url`, `android_intent_uri`, `ios_universal_link_url` | The corresponding DINO line attribute, or `null` if absent or blank. |

The sample configuration supplies agency timezone `Europe/Berlin`, language `de`, URL `https://example.org`, email `example@example.org`, and `cemv_support: 0`; route type `3` and `cemv_support: 0`; platform code `{stop_place.STOPPING_POINT_SHORTNAME}`; and stop-time `timepoint: 1` as defaults. It also overrides `trip_headsign` with `{vehicle_destination_text.VDT_TEXT_FRONT1}`. Platform-code extraction is disabled in that sample, so its template has no effect until enabled. The sample URL and email are placeholders, not authoritative operator information.

## Example

This is a mapping excerpt, not a complete conversion configuration:

```yaml
defaults:
  routes:
    route_desc: "Line {line.LINE_NR}"
overrides:
  trips:
    trip_short_name: "{trip.TRIP_ID}"
```

The route description is filled only when missing. Each trip's short name is replaced by its DINO trip ID.

## Mappable Entities

### `agency`

- **Fields:** `agency_name`, `agency_url`, `agency_timezone`, `agency_lang`, `agency_phone`, `agency_fare_url`, `agency_email`, `cemv_support`.
- **DINO Context:**
  - `operator`: the last operator row for the merged operator code.
  - `operator_branch_office`: the last office row matching that operator row's `VERSION` and `OP_CODE`.

### `stops`

- **Fields:** `stop_code`, `stop_name`, `tts_stop_name`, `stop_desc`, `stop_lat`, `stop_lon`, `zone_id`, `stop_url`, `location_type`, `stop_timezone`, `wheelchair_boarding`, `platform_code`, `stop_access`.
- **DINO Context:**
  - `stop`: the station row; for a boarding stop, its associated parent station row.
  - `stop_point` and `stop_place`: the same boarding-point row. Neither is available for a station.
  - `stop_area`: the last matching area for the station or boarding point.
  - `coordsys`: the last coordinate-system row for the source version.

For merged stops, the mapping context uses the last station or boarding-point source record; the boarding point's parent station follows the transformer's station selection. `platform_code` is suppressed unless `options.extract_platform_codes` is `true`, even when configured. Coordinate defaults apply after point, area and station coordinates have been considered, before the zero-coordinate fallback.

`zone_id` is populated only when both `features.fares` and `options.extract_fares_v1` are `true`, even if a default or override is configured. Its implemented value comes from `stop.FARE_ZONE1_NR`; configured defaults and overrides use the same DINO context and precedence described above.

### `routes`

- **Fields:** `route_short_name`, `route_long_name`, `route_desc`, `route_type`, `route_url`, `route_color`, `route_text_color`, `route_sort_order`, `continuous_pickup`, `continuous_drop_off`, `cemv_support`.
- **DINO Context:**
  - `line`: the line row.
  - `means_of_transport_desc`: the last row matching the line's version and `MOT_NR`.
  - `operator`: the last row matching the line's version and `OP_CODE`.

The last line in a merged route supplies its mapped values. A configured `route_type` can also affect the generated route ID.
Route inspection checks the raw `LINE_NAME`, so it reports a missing source name even when a mapping supplies one during conversion.

### `trips`

- **Fields:** `trip_headsign`, `trip_short_name`, `direction_id`, `wheelchair_accessible`, `bikes_allowed`, `cars_allowed`, `safe_duration_factor`, `safe_duration_offset`.
- **DINO Context:**
  - `trip`: the current trip row.
  - `line`: the last matching line row for the trip's version and line number.
  - `route`: the last matching route row for the trip's line variant and direction.
  - `timing_pattern`: the last matching row for the route and timing group.
  - `trip_stop_time`: the last matching row for the trip's version, line and trip number.
  - `service_constraint`, `trip_vdt`: the last matching row for the trip.
  - `vehicle_destination_text`: the destination referenced by the last matching `trip_vdt` row, using the line's branch when available and otherwise a branchless destination.

When `features.headsigns` is `false`, `trip_headsign` is suppressed even if configured.

### `areas`

- **Field:** `area_name`.
- **DINO Context:** 
    - `fare_zone`: the last eligible row for the merged fare-zone number.

### `stop_times`

- **Fields:** `timepoint` only.
- **DINO Context:** the same namespaces and trip-level selection as `trips` above. For example, `route` refers to the last matching route row for the trip, not necessarily the row for the individual stop time.

### `ticketing_deep_links`

- **Fields:** `web_url`, `android_intent_uri`, `ios_universal_link_url`.
- **DINO Context:** `line` is the current line row; `line_attribute` is the last recognized ticketing attribute row for that line's version and line number.

### `notices`

- **Fields:** `display_text`.
- **DINO Context:**
  - `notice`: the last row for the notice's version, line and notice code.
  - `trip`: the last trip row referencing the notice.
  - `notice_str`: the last notice-string row referencing the notice.
  - `route`: the last matching route row for the related notice-string trip, or the related trip when no notice-string row is available.

Line-specific notices take precedence over notices with no line number when associating related rows. Notices are generated only when `features.notices` is `true`.
