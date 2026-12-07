"""Human-readable labels for source-data diagnostics."""
from collections.abc import Mapping


MISSING_SOURCE = "{table}.din: missing DINO source file"
MISSING_COLUMNS = "{table}.din: missing required columns: {columns}"
REQUIRED_FIELD = "{context}: {field} is required"

REQUIRED_GLOBAL_ID = "{context}: GLOBAL_ID is required ({kind} {name!r})"
GLOBAL_ID_COLUMN_REQUIRED = "{table}.din: GLOBAL_ID is required in global ID mode"

ROUTE_NAME_REQUIRED = "{context}: LINE_NAME is required; configure defaults.routes.route_short_name (route {name!r})"
MISSING_PARENT_STATION = "{context}: parent station STOP_NR {stop_number!r} is missing from stop.din"
INVALID_TRIP_DIRECTION = "{context}: invalid LINE_DIR_NR: {direction!r}"
REPEATED_TRIP_GLOBAL_ID = "{context}: global_id {global_id!r} is repeated ({previous} and {context})"
CONFLICTING_ROUTE_GLOBAL_ID = (
    "{context}: global_id {global_id!r} has conflicting route identities "
    "({previous_context} {previous_name!r} and {context} {name!r})"
)
MISSING_LINK_COORDINATES = "{context}: LINK_PT_X and LINK_PT_Y are required"
MISSING_STOP_COORDINATES = "{context}: missing coordinates; {resolution} (stop {name!r})"
MISSING_LINK_GEOMETRY = "{context}: LINK_ID {link_id!r} has no intermediate geometry; a straight line may be used"
MISSING_LINK_GEOMETRY_FILE = "link_geometry.din: missing DINO source file; a straight line may be used for links"
MISSING_SHAPE_LINK = (
    "{context}: no link {link_type} between stopping points {origin} and {destination}; {resolution}"
)
NOTICE_MISSING_TEXT = "{context}: notice {key!r} has no text; skipped"
NOTICE_TRUNCATED = "{context}: text of notice {key!r} has {length} characters; truncated to {maximum}"
NOTICE_TEXT_MAX_LENGTH = 250


def source_name(row: Mapping[str, object], *fields: str) -> str:
    """Return the first available name, or an explicit fallback."""
    for field in fields:
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            return value
    
    return "<unnamed>"


def required_field(context: str, field: str, row: Mapping[str, object]) -> str:
    """Describe missing IDs with the source object's name or identifier."""
    if field == "GLOBAL_ID":
        for table, kind, fields in (
            ("line", "route", ("LINE_NAME", "LINE_NR")),
            ("stop", "station", ("STOP_NAME", "STOP_NR")),
            ("stop_point", "platform", ("STOPPING_POINT_SHORTNAME", "STOP_NR")),
            ("trip", "trip", ("TRIP_ID",)),
        ):
            if context.startswith(f"{table}.din row "):
                return REQUIRED_GLOBAL_ID.format(context=context, kind=kind, name=source_name(row, *fields))
    
    return REQUIRED_FIELD.format(context=context, field=field)


def missing_route_agency(context: str, name: str) -> str:
    return f"{context}: OP_CODE for route {name!r} is missing; creating route without an agency assignment"


def global_stop_conflict(
    context: str, global_id: str, station_context: str, station_name: str,
    platform_context: str, platform_name: str,
) -> str:
    return (
        f"{context}: global_id {global_id!r} identifies both a station "
        f"({station_context} {station_name!r}) and a platform ({platform_context} {platform_name!r})"
    )
