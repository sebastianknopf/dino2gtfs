"""Checks intermediate geometry for DINO links."""
from dino2gtfs.domain.diagnostics import (
    MISSING_COLUMNS, MISSING_LINK_COORDINATES, MISSING_LINK_GEOMETRY, MISSING_LINK_GEOMETRY_FILE,
    MISSING_SHAPE_LINK, REQUIRED_FIELD,
)
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult


class LinkGeometryInspector(InspectorBase):
    """Report links without intermediate geometry points."""

    component = "LinkGeometryInspector"

    def run(self) -> InspectionResult:
        warnings: list[InspectionFinding] = []
        errors: list[InspectionFinding] = []
        link_columns = self.table_columns("link")
        if not link_columns:
            return self.result(warnings, errors)

        required = {"VERSION", "LINK_ID"}
        missing_link_fields = required - set(link_columns)
        if missing_link_fields:
            errors.append(self.error(MISSING_COLUMNS.format(
                table="link", columns=", ".join(sorted(missing_link_fields))
            )))
            return self.result(warnings, errors)

        geometry_columns = self.table_columns("link_geometry")
        if not geometry_columns:
            warnings.append(self.warning(MISSING_LINK_GEOMETRY_FILE))
        else:
            missing_geometry_fields = {
                "VERSION", "LINK_ID", "LINK_CONSEC_PT_NR", "LINK_PT_X", "LINK_PT_Y",
            } - set(geometry_columns)
            if missing_geometry_fields:
                errors.append(self.error(MISSING_COLUMNS.format(
                    table="link_geometry", columns=", ".join(sorted(missing_geometry_fields))
                )))
                return self.result(warnings, errors)

        points: dict[tuple[str, str], list[tuple[int, str]]] = {}
        for rowid, row in self.table_rows("link_geometry"):
            version = row.get("VERSION")
            link_id = row.get("LINK_ID")
            sequence = row.get("LINK_CONSEC_PT_NR")
            
            x = row.get("LINK_PT_X")
            y = row.get("LINK_PT_Y")
            if not isinstance(version, str) or not version.strip():
                errors.append(self.error(REQUIRED_FIELD.format(
                    context=f"link_geometry.din row {rowid}", field="VERSION"
                )))
                
                continue
            if not isinstance(link_id, str) or not link_id.strip():
                errors.append(self.error(REQUIRED_FIELD.format(
                    context=f"link_geometry.din row {rowid}", field="LINK_ID"
                )))
                
                continue
            if not isinstance(sequence, str) or not sequence.strip():
                errors.append(self.error(REQUIRED_FIELD.format(
                    context=f"link_geometry.din row {rowid}", field="LINK_CONSEC_PT_NR"
                )))
            if not isinstance(x, str) or not x.strip() or not isinstance(y, str) or not y.strip():
                errors.append(self.error(MISSING_LINK_COORDINATES.format(
                    context=f"link_geometry.din row {rowid}"
                )))
            
            points.setdefault((version, link_id), []).append((rowid, str(sequence or "")))

        station_names, station_names_by_number = self.station_names()
        for rowid, row in self.table_rows("link"):
            version = row.get("VERSION")
            link_id = row.get("LINK_ID")
            if not isinstance(version, str) or not version.strip():
                errors.append(self.error(REQUIRED_FIELD.format(context=f"link.din row {rowid}", field="VERSION")))
                continue
            
            if not isinstance(link_id, str) or not link_id.strip():
                errors.append(self.error(REQUIRED_FIELD.format(context=f"link.din row {rowid}", field="LINK_ID")))
                continue
            
            if not points.get((version, link_id)):
                context = f"link.din row {rowid}"
                origin = row.get("ORIG_STOP_NR")
                destination = row.get("DEST_STOP_NR")
                if isinstance(origin, str) and origin.strip() and isinstance(destination, str) and destination.strip():
                    origin_name = station_names.get((version, origin), station_names_by_number.get(origin, origin))
                    destination_name = station_names.get(
                        (version, destination), station_names_by_number.get(destination, destination)
                    )
                    warnings.append(self.warning(MISSING_SHAPE_LINK.format(
                        context=context, link_type="geometry", origin=f"{origin_name!r} ({origin})",
                        destination=f"{destination_name!r} ({destination})",
                        resolution=f"a straight line may be used (LINK_ID {link_id!r})",
                    )))
                else:
                    warnings.append(self.warning(MISSING_LINK_GEOMETRY.format(context=context, link_id=link_id)))

        return self.result(warnings, errors)
