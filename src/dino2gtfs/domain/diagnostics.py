"""Human-readable labels for source-data diagnostics.

All message definitions are plain format strings, grouped into warnings and errors.
"""
from collections.abc import Mapping
from typing import Final


# warnings
MISSING_STOP_COORDINATES: Final[str] = "{context}: missing coordinates; {resolution} (stop {name!r})"
UNUSED_PLATFORM_GLOBAL_ID: Final[str] = (
    "{context}: GLOBAL_ID is missing; stop point is not referenced in route.din and will be ignored "
    "(platform {name!r} of station {station!r}, STOP_AREA_NR {area!r}, STOPPING_POINT_NR {point!r})"
)
MISSING_LINK_GEOMETRY: Final[str] = "{context}: LINK_ID {link_id!r} has no intermediate geometry; a straight line may be used"
MISSING_SHAPE_LINK: Final[str] = "{context}: no link {link_type} between stopping points {origin} and {destination}; {resolution}"
NOTICE_MISSING_TEXT: Final[str] = "{context}: notice {key!r} has no text; skipped"
NOTICE_TRUNCATED: Final[str] = "{context}: text of notice {key!r} has {length} characters; truncated to {maximum}"
GLOBAL_STOP_CONFLICT: Final[str] = (
    "{context}: global_id {global_id!r} identifies both a station "
    "({station_context} {station_name!r}) and a platform ({platform_context} {platform_name!r}); "
    "mapping the platform to its parent station"
)
ROUTE_GLOBAL_ID_MISSING: Final[str] = "{context}: GLOBAL_ID is missing"
ROUTE_GLOBAL_ID_COLLISION: Final[str] = (
    "{context}: global ID collision in gtfs_routes: {global_id!r} "
    "({previous_context} {previous_name!r} and {context} {name!r})"
)
ROUTE_GLOBAL_NAME_DIFFERS: Final[str] = (
    "{context}: LINE_NAME {name!r} differs from {previous_name!r} in {previous_context} "
    "for GLOBAL_ID {global_id!r}; using the last line.din entry"
)
MISSING_FARE_ZONE: Final[str] = (
    "{context}: no fare zone assigned in FARE_ZONE1_NR through FARE_ZONE6_NR "
    "(stop {name!r}, VERSION {version!r}, STOP_NR {stop_number!r})"
)
MISSING_TICKETING_ATTRIBUTES: Final[str] = (
    "{context}: missing ticketing attributes {missing} "
    "(line {name!r}, VERSION {version!r}, LINE_NR {line_number!r})"
)

# errors
MISSING_SOURCE: Final[str] = "{table}.din: missing DINO source file"
MISSING_COLUMNS: Final[str] = "{table}.din: missing required columns: {columns}"
REQUIRED_FIELD: Final[str] = "{context}: {field} is required"
REQUIRED_GLOBAL_ID: Final[str] = "{context}: GLOBAL_ID is required ({kind} {name!r})"
REQUIRED_PLATFORM_GLOBAL_ID: Final[str] = (
    "{context}: GLOBAL_ID is required (platform {name!r} of station {station!r}, "
    "STOP_AREA_NR {area!r}, STOPPING_POINT_NR {point!r})"
)
ROUTE_NAME_REQUIRED: Final[str] = (
    "{context}: LINE_NAME is required; configure defaults.routes.route_short_name (route {name!r})"
)
MISSING_PARENT_STATION: Final[str] = "{context}: parent station STOP_NR {stop_number!r} is missing from stop.din"
INVALID_TRIP_DIRECTION: Final[str] = "{context}: invalid LINE_DIR_NR: {direction!r}"
REPEATED_TRIP_GLOBAL_ID: Final[str] = "{context}: global_id {global_id!r} is repeated ({previous} and {context})"
MISSING_LINK_COORDINATES: Final[str] = "{context}: LINK_PT_X and LINK_PT_Y are required"

def source_name(row: Mapping[str, object], *fields: str) -> str:
    """Return the first available name, or an explicit fallback."""
    for field in fields:
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            return value
    
    return "<unnamed>"


def required_field(context: str, field: str, row: Mapping[str, object], station: str | None = None) -> str:
    """Describe missing IDs with the source object's name or identifier; station names the parent of a platform."""
    if field == "GLOBAL_ID":
        if context.startswith("stop_point.din row "):
            return REQUIRED_PLATFORM_GLOBAL_ID.format(
                context=context, name=source_name(row, "STOPPING_POINT_SHORTNAME", "STOPPING_POINT_NR"),
                station=station or source_name(row, "STOP_NR"), area=row.get("STOP_AREA_NR"),
                point=row.get("STOPPING_POINT_NR"),
            )

        for table, kind, fields in (
            ("line", "route", ("LINE_NAME", "LINE_NR")),
            ("stop", "station", ("STOP_NAME", "STOP_NR")),
            ("trip", "trip", ("TRIP_ID",)),
        ):
            if context.startswith(f"{table}.din row "):
                return REQUIRED_GLOBAL_ID.format(context=context, kind=kind, name=source_name(row, *fields))
    
    return REQUIRED_FIELD.format(context=context, field=field)


def missing_route_agency(context: str, name: str) -> str:
    return f"{context}: OP_CODE for route {name!r} is missing; creating route without an agency assignment"


def unused_platform_global_id(context: str, row: Mapping[str, object], station: str | None = None) -> str:
    return UNUSED_PLATFORM_GLOBAL_ID.format(
        context=context, name=source_name(row, "STOPPING_POINT_SHORTNAME", "STOPPING_POINT_NR"),
        station=station or source_name(row, "STOP_NR"), area=row.get("STOP_AREA_NR"),
        point=row.get("STOPPING_POINT_NR"),
    )


def global_stop_conflict(
    context: str, global_id: str, station_context: str, station_name: str,
    platform_context: str, platform_name: str,
) -> str:
    return GLOBAL_STOP_CONFLICT.format(
        context=context, global_id=global_id, station_context=station_context, station_name=station_name,
        platform_context=platform_context, platform_name=platform_name,
    )
