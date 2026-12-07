"""Route source data checks."""
from collections.abc import Mapping
from typing import Any

from dino2gtfs.domain.diagnostics import MISSING_SOURCE, ROUTE_NAME_REQUIRED, missing_route_agency, source_name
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

        defaults = self.settings.get("defaults")
        default_name: object = None
        if isinstance(defaults, Mapping):
            routes = defaults.get("routes")
            if isinstance(routes, Mapping):
                default_name = routes.get("route_short_name")
        has_default_name = isinstance(default_name, str) and bool(default_name.strip())

        for rowid, row in self.table_rows("line"):
            context = f"line.din row {rowid}"
            op_code = row.get("OP_CODE")
            if not isinstance(op_code, str) or not op_code.strip():
                warnings.append(self.warning(missing_route_agency(context, source_name(row, "LINE_NAME", "LINE_NR"))))

            line_name = row.get("LINE_NAME")
            if (not isinstance(line_name, str) or not line_name.strip()) and not has_default_name:
                errors.append(self.error(ROUTE_NAME_REQUIRED.format(context=context, name=source_name(row, "LINE_NR"))))

        return self.result(warnings, errors)
