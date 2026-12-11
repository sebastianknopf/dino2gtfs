"""Checks required global identifiers."""
from dino2gtfs.domain.diagnostics import MISSING_COLUMNS, MISSING_SOURCE, required_field, unused_platform_global_id
from dino2gtfs.domain.errors import InputError
from dino2gtfs.domain.stops import StopReference, stop_reference, timetable_stop_references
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
                
                if "GLOBAL_ID" not in columns and table != "stop_point":
                    errors.append(self.error(MISSING_COLUMNS.format(table=table, columns="GLOBAL_ID")))
                    continue

                names, names_by_number = self.station_names() if table == "stop_point" else ({}, {})
                references: set[StopReference] | None = None
                reference_error = False
                for rowid, row in self.table_rows(table):
                    value = row.get("GLOBAL_ID")
                    if not isinstance(value, str) or not value.strip():
                        number = row.get("STOP_NR")
                        station = names.get((row.get("VERSION"), number), names_by_number.get(number))
                        context = f"{table}.din row {rowid}"
                        if table == "stop_point":
                            try:
                                key = stop_reference(row, context)
                            except InputError as exc:
                                errors.append(self.error(str(exc)))
                                continue
                            
                            if references is None and not reference_error:
                                try:
                                    references = timetable_stop_references(self.database)
                                except InputError as exc:
                                    errors.append(self.error(str(exc)))
                                    reference_error = True
                            
                            if references is None:
                                continue
                            
                            if key not in references:
                                warnings.append(self.warning(unused_platform_global_id(context, row, station)))
                                continue
                        
                        errors.append(self.error(
                            required_field(context, "GLOBAL_ID", row, station)
                        ))

        trips = ids.get("trips")
        if isinstance(trips, dict) and trips.get("mode") == "global":
            columns = self.table_columns("trip")
            if not columns:
                errors.append(self.error(MISSING_SOURCE.format(table="trip")))
            elif "GLOBAL_ID" not in columns:
                errors.append(self.error(MISSING_COLUMNS.format(table="trip", columns="GLOBAL_ID")))
            else:
                for rowid, row in self.table_rows("trip"):
                    value = row.get("GLOBAL_ID")
                    if not isinstance(value, str) or not value.strip():
                        errors.append(self.error(required_field(f"trip.din row {rowid}", "GLOBAL_ID", row)))

        return self.result(warnings, errors)
