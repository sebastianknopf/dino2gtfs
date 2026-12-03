"""Checks required global identifiers."""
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
                    errors.append(self.error(f"Missing DINO source file {table}.din"))
                    continue
                if "GLOBAL_ID" not in columns:
                    errors.append(self.error(f"{table}.din: GLOBAL_ID is required in global ID mode"))
                    continue

                for rowid, row in self.table_rows(table):
                    value = row.get("GLOBAL_ID")
                    if not isinstance(value, str) or not value.strip():
                        errors.append(self.error(
                            f"{table}.din row {rowid}: GLOBAL_ID is required"
                        ))

        trips = ids.get("trips")
        if isinstance(trips, dict) and trips.get("mode") == "global":
            columns = self.table_columns("trip")
            if not columns:
                errors.append(self.error("Missing DINO source file trip.din"))
            elif "GLOBAL_ID" not in columns:
                errors.append(self.error("trip.din: GLOBAL_ID is required in global ID mode"))
            else:
                for rowid, row in self.table_rows("trip"):
                    value = row.get("GLOBAL_ID")
                    if not isinstance(value, str) or not value.strip():
                        errors.append(self.error(
                            f"trip.din row {rowid}: GLOBAL_ID is required"
                        ))

        return self.result(warnings, errors)
