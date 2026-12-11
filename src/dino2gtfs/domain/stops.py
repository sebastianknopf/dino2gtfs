"""Shared stop source rules."""
import sqlite3
from collections.abc import Mapping

from dino2gtfs.domain.diagnostics import MISSING_COLUMNS, MISSING_SOURCE, required_field
from dino2gtfs.domain.errors import InputError


REFERENCE_FIELDS = ("VERSION", "STOP_NR", "STOPPING_POINT_NR")
StopReference = tuple[str, str, str]


def stop_reference(row: Mapping[str, object], context: str) -> StopReference:
    values: list[str] = []
    for field in REFERENCE_FIELDS:
        value = row.get(field)
        if not isinstance(value, str) or not value.strip():
            raise InputError(required_field(context, field, row))
        values.append(value)
    
    return values[0], values[1], values[2]


def timetable_stop_references(database: sqlite3.Connection) -> set[StopReference]:
    """Read every route reference; incomplete data cannot prove a point is unused."""
    columns = {row[1].upper() for row in database.execute("SELECT * FROM pragma_table_info(?)", ("dino_route",))}
    if not columns:
        raise InputError(MISSING_SOURCE.format(table="route"))
    
    missing = set(REFERENCE_FIELDS) - columns
    if missing:
        raise InputError(MISSING_COLUMNS.format(table="route", columns=", ".join(sorted(missing))))

    cursor = database.execute('SELECT rowid, VERSION, STOP_NR, STOPPING_POINT_NR FROM "dino_route"')
    return {
        stop_reference(dict(zip(REFERENCE_FIELDS, values)), f"route.din row {rowid}")
        for rowid, *values in cursor
    }
