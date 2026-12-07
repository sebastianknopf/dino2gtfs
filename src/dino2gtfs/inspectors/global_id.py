"""Checks required global identifiers."""
from dino2gtfs.domain.diagnostics import GLOBAL_ID_COLUMN_REQUIRED, MISSING_SOURCE, required_field
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult


class GlobalIdInspector(InspectorBase):
    """Require GLOBAL_ID values for entities configured to use global IDs."""

    component = "GlobalIdInspector"

    def run(self) -> InspectionResult:
        warnings: list[InspectionFinding] = []
        errors: list[InspectionFinding] = []
        
        ids = self.settings.get("ids")
        if not isinstance(ids, dict):
            return self.result(warnings, errors)

        checks = (
            ("stops", ("stop", "stop_point")),
            ("routes", ("line",)),
        )
        
        for entity, tables in checks:
            configuration = ids.get(entity)
            if not isinstance(configuration, dict) or configuration.get("mode") != "global":
                continue

            for table in tables:
                columns = self.table_columns(table)
                if not columns:
                    errors.append(self.error(MISSING_SOURCE.format(table=table)))
                    continue
                if "GLOBAL_ID" not in columns:
                    errors.append(self.error(GLOBAL_ID_COLUMN_REQUIRED.format(table=table)))
                    continue

                for rowid, row in self.table_rows(table):
                    value = row.get("GLOBAL_ID")
                    if not isinstance(value, str) or not value.strip():
                        errors.append(self.error(required_field(f"{table}.din row {rowid}", "GLOBAL_ID", row)))

        trips = ids.get("trips")
        if isinstance(trips, dict) and trips.get("mode") == "global":
            columns = self.table_columns("trip")
            if not columns:
                errors.append(self.error(MISSING_SOURCE.format(table="trip")))
            elif "GLOBAL_ID" not in columns:
                errors.append(self.error(GLOBAL_ID_COLUMN_REQUIRED.format(table="trip")))
            else:
                for rowid, row in self.table_rows("trip"):
                    value = row.get("GLOBAL_ID")
                    if not isinstance(value, str) or not value.strip():
                        errors.append(self.error(required_field(f"trip.din row {rowid}", "GLOBAL_ID", row)))

        return self.result(warnings, errors)
