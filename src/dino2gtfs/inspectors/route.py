"""Route source data checks."""
from collections.abc import Mapping
from typing import Any

from dino2gtfs.domain.diagnostics import MISSING_SOURCE, ROUTE_NAME_REQUIRED, missing_route_agency, source_name
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult
from dino2gtfs.transformers.field_mapping import FieldMapper, SourceLookup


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

        configured_names: list[dict[str, object]] = []
        for section in ("defaults", "overrides"):
            configured = self.settings.get(section, {})
            routes = configured.get("routes", {}) if isinstance(configured, Mapping) else {}
            configured_names.append({
                field: routes[field] for field in ("route_short_name", "route_long_name")
                if isinstance(routes, Mapping) and field in routes
            })
        
        mapper = FieldMapper(self.database, "routes", *configured_names, {
            "line": "line", "means_of_transport_desc": "means_of_transport_desc", "operator": "operator",
        })
        
        lookup = SourceLookup(self.database)

        for rowid, row in self.table_rows("line"):
            context = f"line.din row {rowid}"
            op_code = row.get("OP_CODE")
            if not isinstance(op_code, str) or not op_code.strip():
                warnings.append(self.warning(missing_route_agency(context, source_name(row, "LINE_NAME", "LINE_NR"))))

            line_name = row.get("LINE_NAME")
            sources = {
                "line": row,
                "means_of_transport_desc": lookup.last(
                    "means_of_transport_desc", {"VERSION": row.get("VERSION"), "MOT_NR": row.get("MOT_NR")}
                ) if "means_of_transport_desc" in mapper.required_sources else None,
                "operator": lookup.last(
                    "operator", {"VERSION": row.get("VERSION"), "OP_CODE": row.get("OP_CODE")}
                ) if "operator" in mapper.required_sources else None,
            }
            
            values = mapper.apply({"route_short_name": line_name, "route_long_name": None}, sources, context)
            if not any(
                isinstance(value, str) and value.strip()
                for value in (values.get("route_short_name"), values.get("route_long_name"))
            ):
                errors.append(self.error(ROUTE_NAME_REQUIRED.format(context=context, name=source_name(row, "LINE_NR"))))

        return self.result(warnings, errors)
