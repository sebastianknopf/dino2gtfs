"""Stop source data checks."""
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult


class StopInspector(InspectorBase):
    """Check stop references and missing coordinate pairs."""

    component = "StopInspector"

    def run(self) -> InspectionResult:
        warnings: list[InspectionFinding] = []
        errors: list[InspectionFinding] = []

        stop_columns = self.table_columns("stop")
        if not stop_columns:
            errors.append(self.error("Missing DINO source file stop.din"))
        else:
            stop_numbers: set[str] = set()
            for rowid, row in self.table_rows("stop"):
                context = f"stop.din row {rowid}"
                stop_number = row.get("STOP_NR")
                if isinstance(stop_number, str) and stop_number.strip():
                    stop_numbers.add(stop_number.strip())

                x = row.get("STOP_POS_X")
                y = row.get("STOP_POS_Y")
                if not (isinstance(x, str) and x.strip() and isinstance(y, str) and y.strip()):
                    warnings.append(self.warning(
                        f"{context}: missing coordinates; 0,0 may be used"
                    ))

            point_columns = self.table_columns("stop_point")
            if point_columns:
                for rowid, row in self.table_rows("stop_point"):
                    context = f"stop_point.din row {rowid}"
                    stop_number = row.get("STOP_NR")
                    if isinstance(stop_number, str) and stop_number.strip():
                        if stop_number.strip() not in stop_numbers:
                            errors.append(self.error(
                                f"{context}: parent station STOP_NR {stop_number!r} "
                                "is missing from stop.din"
                            ))

                    x = row.get("STOPPING_POINT_POS_X")
                    y = row.get("STOPPING_POINT_POS_Y")
                    if not (isinstance(x, str) and x.strip() and isinstance(y, str) and y.strip()):
                        warnings.append(self.warning(
                            f"{context}: missing coordinates; stop area or station coordinates may be used"
                        ))

        return self.result(warnings, errors)
