# User Manual

dino2gtfs imports a DINO ZIP, converts it using a selected profile and writes a GTFS ZIP. Start with the [sample configuration](../../config/default.yaml) and run:

```bash
dino2gtfs convert --profile dino212_default --config config/default.yaml --input input/dino.zip --output output/gtfs.zip
```

Use `dino2gtfs profiles` to list profiles. Add `--database output/database.db3` to keep the staging database for inspection; an existing file at that path is replaced.

The default profile converts agencies, stops, routes, calendars, trips and stop times. It can also generate shapes, transfers, notices and fare data when enabled.

## Configuration

- Set `defaults.<entity>.<column>` for fallback values, using the exact GTFS table and column names. Defaults apply only when the transformed value is absent, `null`, empty or whitespace-only. Numeric zero and `false` are valid values and are preserved.
- Set `overrides.<entity>.<column>` to force a value, including `null` for optional fields. Precedence is **overrides > source/mapped values > defaults**. Move existing defaults to `overrides` if they must continue replacing source values. Required-field and structural validation still applies.
- Both sections use the same schema validation: unknown or unsupported entities and fields are errors. ID columns and `parent_station` cannot be configured, except `stops.zone_id`; `direction_id` is an allowed non-ID field.Values may be strings, numbers, booleans or `null`, subject to entity-specific validation.
- The sample agency name and URL are examples; replace them with authoritative values before producing a feed.
- [GTFS ID Templates](ids.md): configure identifiers and use the fingerprint placeholder.
- [GTFS Field Mapping](mapping.md): configure defaults and overrides using DINO context.

For example:

```yaml
defaults:
  routes:
    route_type: 3
    route_short_name: "Unnamed"
overrides:
  routes:
    route_color: "123456"
```

Mapped route modes and nonblank DINO line names are preserved by these defaults, while every route receives the configured color. An `overrides.routes.route_type` value also determines the route's identity and ID placeholders. For stops, coordinate defaults are used only after point, area and station coordinates are exhausted, before falling back to zero.

Platform codes are disabled by default. To populate them from the boarding-stop short name, use:

```yaml
defaults:
  stops:
    platform_code: "{stop_place.STOPPING_POINT_SHORTNAME}"
options:
  extract_platform_codes: true
```

The placeholder reads `STOPPING_POINT_SHORTNAME` from `stop_point.din` for boarding stops; blank values and stations remain empty. Templates can include literal text and other `{stop_place.COLUMN}` placeholders, in defaults or overrides. Enable this only when the chosen fields are suitable platform codes. When the option is false or omitted, platform codes are suppressed even if configured in defaults or overrides. When enabled, other values remain literal defaults or overrides.

Shapes are created only when every link in the route has geometry. Routes with a missing link or geometry are mapped to a null shape ID, so their trips have no shape or shape distances. Set `options.extract_incomplete_shapes: true` to use straight lines between stop positions for missing links or geometries instead.

## Fares

The sample configuration enables `features.fares` but disables fares v1 and v2 extraction. Set `features.fares: false` to disable all fare and ticketing extraction.

- `options.extract_fares_v1` populates `stops.zone_id` from `stop.FARE_ZONE1_NR`. Defaults and overrides can customize the field; an absent or blank source stays `null` without a configured fallback.
- `options.extract_fares_v2` generates areas and station memberships. Set the required `ids.areas` template to configure area IDs; `defaults` and `overrides` cannot configure `area_id`.
- `options.extract_ticketing_deep_links` generates ticketing links from DINO line attributes, assigns them to routes and applies stop exclusions. It is enabled in the sample configuration. URL defaults and overrides are described in [GTFS Field Mapping](mapping.md#ticketing_deep_links).

When `features.fares` and `options.extract_ticketing_deep_links` are both `true`, lines with at least one recognized attribute are eligible. Attribute names are case-sensitive and configurable:

| Option | Default attribute name | Field |
|---|---|---|
| `options.ticketing_deep_link_web_attribute_name` | `GtfsWebTicketingLinkUrl` | `web_url` |
| `options.ticketing_deep_link_android_attribute_name` | `GtfsAndroidTicketingIntentUri` | `android_intent_uri` |
| `options.ticketing_deep_link_ios_attribute_name` | `GtfsIosTicketingUniversalLinkUrl` | `ios_universal_link_url` |

Each name must be a non-empty string. The same source attribute can be used for multiple fields. The last row for each attribute wins. Defaults and overrides apply before URL combinations are deduplicated; a combination with only blank or null URLs is skipped with a warning. A missing `line_attribute.din` produces no links.

When fares are enabled, inspection warns about stops with no nonblank `FARE_ZONE1_NR` through `FARE_ZONE6_NR` if fares v1 or v2 extraction is enabled. With ticketing extraction enabled, inspection warns about incomplete configured ticketing attributes on a line and, if at least one line has a nonblank ticketing attribute, lines with none. These checks inspect raw DINO values before defaults or overrides; repeated line attributes use the last row.

IDs are generated as `link:1`, `link:2`, and so on in line import order; they cannot be configured. If several lines map to the same route with different combinations, the last attributed line wins and a warning is logged. Lines without recognized attributes do not receive links, even when URL defaults are configured.

For ticketing stop exclusions, `options.ticketing_deep_link_exclude_stop_attribute_name` defaults to `GtfsExcludeStopFromTicketing`. When a matching `stop_attribute.din` row has `ATT_VALUE` equal to `1`, all stop times at the mapped GTFS station and its direct children receive `ticketing_type: 1` (unavailable). Other stop times remain empty. A missing `stop_attribute.din` produces no exclusions.

The exporter may include empty GTFS files even when extraction is disabled. See [GTFS Field Mapping](mapping.md#areas) for area context, ID examples and membership rules.
