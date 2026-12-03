"""Trip source data checks."""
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
            errors.append(self.error("Missing DINO source file trip.din"))
            return self.result(warnings, errors)

        for rowid, row in self.table_rows("trip"):
            context = f"trip.din row {rowid}"
            direction = row.get("LINE_DIR_NR")
            if direction not in ("1", "2"):
                errors.append(self.error(f"{context}: invalid LINE_DIR_NR: {direction!r}"))

            departure = row.get("DEPARTURE_TIME")
            if not isinstance(departure, str) or not departure.strip():
                errors.append(self.error(f"{context}: DEPARTURE_TIME is required"))

        return self.result(warnings, errors)
