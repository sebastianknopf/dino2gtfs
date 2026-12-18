"""Route source data checks."""
from dino2gtfs.domain.diagnostics import MISSING_SOURCE, REQUIRED_FIELD, missing_route_agency, source_name
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult


class RouteInspector(InspectorBase):
    """Check route source names and operator references."""

    component = "RouteInspector"

    def run(self) -> InspectionResult:
        warnings: list[InspectionFinding] = []
        errors: list[InspectionFinding] = []
        columns = self.table_columns("line")
        if not columns:
            errors.append(self.error(MISSING_SOURCE.format(table="line")))
            return self.result(warnings, errors)

        for rowid, row in self.table_rows("line"):
            context = f"line.din row {rowid}"
            op_code = row.get("OP_CODE")
            if not isinstance(op_code, str) or not op_code.strip():
                warnings.append(self.warning(missing_route_agency(context, source_name(row, "LINE_NAME", "LINE_NR"))))

            line_name = row.get("LINE_NAME")
            if not isinstance(line_name, str) or not line_name.strip():
                message = REQUIRED_FIELD.format(context=context, field="LINE_NAME")
                errors.append(self.error(f"{message} (route {source_name(row, 'LINE_NR')!r})"))

        return self.result(warnings, errors)
