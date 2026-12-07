"""Trip source data checks."""
from dino2gtfs.domain.diagnostics import INVALID_TRIP_DIRECTION, MISSING_SOURCE, REQUIRED_FIELD
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult


class TripInspector(InspectorBase):
    """Check basic trip direction and departure fields."""

    component = "TripInspector"

    def run(self) -> InspectionResult:
        warnings: list[InspectionFinding] = []
        errors: list[InspectionFinding] = []
        columns = self.table_columns("trip")
        if not columns:
            errors.append(self.error(MISSING_SOURCE.format(table="trip")))
            return self.result(warnings, errors)

        for rowid, row in self.table_rows("trip"):
            context = f"trip.din row {rowid}"
            direction = row.get("LINE_DIR_NR")
            if not isinstance(direction, str) or not direction.strip():
                errors.append(self.error(REQUIRED_FIELD.format(context=context, field="LINE_DIR_NR")))
            elif direction not in ("1", "2"):
                errors.append(self.error(INVALID_TRIP_DIRECTION.format(context=context, direction=direction)))

            departure = row.get("DEPARTURE_TIME")
            if not isinstance(departure, str) or not departure.strip():
                errors.append(self.error(REQUIRED_FIELD.format(context=context, field="DEPARTURE_TIME")))

        return self.result(warnings, errors)
