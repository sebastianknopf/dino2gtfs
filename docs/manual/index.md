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

The sample configuration enables `features.fares` and both fare extraction options. Set either option to `false` to disable that version, or set `features.fares: false` to disable both.

- `options.extract_fares_v1` populates `stops.zone_id` from `stop.FARE_ZONE1_NR`. Defaults and overrides can customize the field; an absent or blank source stays `null` without a configured fallback.
- `options.extract_fares_v2` generates areas and station memberships. Set the required `ids.areas` template to configure area IDs; `defaults` and `overrides` cannot configure `area_id`.

The exporter may include empty GTFS files even when extraction is disabled. See [GTFS Field Mapping](mapping.md#areas) for area context, ID examples and membership rules.
