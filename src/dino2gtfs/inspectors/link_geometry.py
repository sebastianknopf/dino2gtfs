"""Checks intermediate geometry for DINO links."""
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
        if not required.issubset(link_columns):
            errors.append(self.error("link.din requires VERSION and LINK_ID"))
            return self.result(warnings, errors)

        geometry_columns = self.table_columns("link_geometry")
        if not geometry_columns:
            warnings.append(self.warning(
                "link_geometry.din is missing; links will use fallback shape geometry"
            ))
            
            return self.result(warnings, errors)

        missing_geometry_fields = {
            "LINK_CONSEC_PT_NR", "LINK_PT_X", "LINK_PT_Y",
        } - set(geometry_columns)
        if missing_geometry_fields:
            errors.append(self.error(
                "link_geometry.din is missing required columns: "
                + ", ".join(sorted(missing_geometry_fields))
            ))
            
            return self.result(warnings, errors)

        points: dict[tuple[str, str], list[tuple[int, str]]] = {}
        for rowid, row in self.table_rows("link_geometry"):
            version = row.get("VERSION")
            link_id = row.get("LINK_ID")
            sequence = row.get("LINK_CONSEC_PT_NR")
            
            x = row.get("LINK_PT_X")
            y = row.get("LINK_PT_Y")
            if not isinstance(version, str) or not version.strip():
                errors.append(self.error(
                    f"link_geometry.din row {rowid}: VERSION is required"
                ))
                
                continue
            if not isinstance(link_id, str) or not link_id.strip():
                errors.append(self.error(
                    f"link_geometry.din row {rowid}: LINK_ID is required"
                ))
                
                continue
            if not isinstance(sequence, str) or not sequence.strip():
                errors.append(self.error(
                    f"link_geometry.din row {rowid}: LINK_CONSEC_PT_NR is required"
                ))
            if not isinstance(x, str) or not x.strip() or not isinstance(y, str) or not y.strip():
                errors.append(self.error(
                    f"link_geometry.din row {rowid}: LINK_PT_X and LINK_PT_Y are required"
                ))
            
            points.setdefault((version, link_id), []).append((rowid, str(sequence or "")))

        for rowid, row in self.table_rows("link"):
            version = row.get("VERSION")
            link_id = row.get("LINK_ID")
            if not isinstance(version, str) or not version.strip():
                errors.append(self.error(f"link.din row {rowid}: VERSION is required"))
                continue
            
            if not isinstance(link_id, str) or not link_id.strip():
                errors.append(self.error(f"link.din row {rowid}: LINK_ID is required"))
                continue
            
            if not points.get((version, link_id)):
                warnings.append(self.warning(
                    f"link.din row {rowid}: LINK_ID {link_id!r} has no intermediate geometry"
                ))

        return self.result(warnings, errors)
