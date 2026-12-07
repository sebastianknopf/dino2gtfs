"""Reusable functionality for source data inspectors."""
import sqlite3
from collections.abc import Iterator, Mapping
from typing import Any

from dino2gtfs.domain.diagnostics import source_name
from dino2gtfs.inspectors.intf_inspector import (
    InspectionFinding,
    InspectionResult,
)


Row = dict[str, object]


class InspectorBase:
    """Provide source table access and finding construction."""

    component = "Inspector"

    def initialize(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        self.database = database
        self.settings = settings

    def inspect(self, database: sqlite3.Connection,
                settings: Mapping[str, Any]) -> InspectionResult:
        self.initialize(database, settings)
        return self.run()

    def run(self) -> InspectionResult:
        raise NotImplementedError

    def table_columns(self, table: str) -> tuple[str, ...]:
        rows = self.database.execute(
            "SELECT name FROM pragma_table_info(?) ORDER BY cid", ("dino_" + table,)
        ).fetchall()
        
        return tuple(row[0].upper() for row in rows)

    def table_rows(self, table: str) -> Iterator[tuple[int, Row]]:
        columns = self.table_columns(table)
        if not columns:
            return
        cursor = self.database.execute(f'SELECT rowid, * FROM "dino_{table}"')
        names = [column[0].upper() for column in cursor.description[1:]]
        for rowid, *values in cursor:
            yield rowid, dict(zip(names, values))

    def station_names(self) -> tuple[dict[tuple[object, object], str], dict[object, str]]:
        names: dict[tuple[object, object], str] = {}
        names_by_number: dict[object, str] = {}
        for _, row in self.table_rows("stop"):
            number = row.get("STOP_NR")
            name = source_name(row, "STOP_NAME", "STOP_NR")
            names[(row.get("VERSION"), number)] = name
            names_by_number.setdefault(number, name)
        return names, names_by_number

    def warning(self, message: str) -> InspectionFinding:
        return InspectionFinding("WARNING", self.component, message)

    def error(self, message: str) -> InspectionFinding:
        return InspectionFinding("ERROR", self.component, message)

    @staticmethod
    def result(warnings: list[InspectionFinding],
               errors: list[InspectionFinding]) -> InspectionResult:
        return InspectionResult(tuple(warnings), tuple(errors))
