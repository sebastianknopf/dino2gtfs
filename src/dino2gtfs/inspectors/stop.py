"""Stop source data checks."""
from dino2gtfs.domain.diagnostics import MISSING_PARENT_STATION, MISSING_SOURCE, MISSING_STOP_COORDINATES, source_name
from dino2gtfs.domain.errors import InputError
from dino2gtfs.domain.stops import StopReference, stop_reference, timetable_stop_references
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult


def _missing_coordinate(value: object) -> bool:
    if value is None or (isinstance(value, str) and not value.strip()):
        return True
    if not isinstance(value, (str, int, float, bytes, bytearray)):
        return False
    try:
        return float(value) == -1
    except ValueError:
        return False


class StopInspector(InspectorBase):
    """Check stop references and missing coordinate pairs."""

    component = "StopInspector"

    def run(self) -> InspectionResult:
        warnings: list[InspectionFinding] = []
        errors: list[InspectionFinding] = []

        stop_columns = self.table_columns("stop")
        if not stop_columns:
            errors.append(self.error(MISSING_SOURCE.format(table="stop")))
        else:
            station_names, station_names_by_number = self.station_names()
            stop_numbers: set[str] = set()
            for rowid, row in self.table_rows("stop"):
                context = f"stop.din row {rowid}"
                stop_number = row.get("STOP_NR")
                if isinstance(stop_number, str) and stop_number.strip():
                    stop_numbers.add(stop_number.strip())

                x = row.get("STOP_POS_X")
                y = row.get("STOP_POS_Y")
                if _missing_coordinate(x) or _missing_coordinate(y):
                    warnings.append(self.warning(MISSING_STOP_COORDINATES.format(
                        context=context, resolution="0,0 may be used for missing values",
                        name=source_name(row, "STOP_NAME", "STOP_NR"),
                    )))

            point_columns = self.table_columns("stop_point")
            if point_columns:
                ids = self.settings.get("ids")
                stops = ids.get("stops") if isinstance(ids, dict) else None
                global_mode = isinstance(stops, dict) and stops.get("mode") == "global"
                references: set[StopReference] | None = None
                reference_error = False
                for rowid, row in self.table_rows("stop_point"):
                    context = f"stop_point.din row {rowid}"
                    global_id = row.get("GLOBAL_ID")
                    if global_mode and (not isinstance(global_id, str) or not global_id.strip()):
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
                        
                        if references is not None and key not in references:
                            continue
                    
                    stop_number = row.get("STOP_NR")
                    if isinstance(stop_number, str) and stop_number.strip():
                        if stop_number.strip() not in stop_numbers:
                            errors.append(self.error(MISSING_PARENT_STATION.format(
                                context=context, stop_number=stop_number
                            )))

                    x = row.get("STOPPING_POINT_POS_X")
                    y = row.get("STOPPING_POINT_POS_Y")
                    if _missing_coordinate(x) or _missing_coordinate(y):
                        name = station_names.get(
                            (row.get("VERSION"), stop_number),
                            station_names_by_number.get(stop_number, source_name(row, "STOPPING_POINT_SHORTNAME", "STOP_NR")),
                        )
                        warnings.append(self.warning(MISSING_STOP_COORDINATES.format(
                            context=context, resolution="stop area or station coordinates may be used", name=name,
                        )))

        return self.result(warnings, errors)
