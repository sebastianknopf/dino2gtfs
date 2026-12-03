"""Notice source data checks."""
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult


MAXIMUM_TEXT_LENGTH = 250


class NoticeInspector(InspectorBase):
    """Check notice text presence and length."""

    component = "NoticeInspector"

    def run(self) -> InspectionResult:
        warnings: list[InspectionFinding] = []
        errors: list[InspectionFinding] = []
        columns = self.table_columns("notice")
        if not columns:
            return self.result(warnings, errors)

        for rowid, row in self.table_rows("notice"):
            context = f"notice.din row {rowid}"
            notice = row.get("NOTICE")
            text = row.get("NOTICE_TEXT")
            if not isinstance(text, str) or not text.strip():
                warnings.append(self.warning(
                    f"{context}: notice {notice!r} has no text; skipped"
                ))
                continue
            if len(text) > MAXIMUM_TEXT_LENGTH:
                warnings.append(self.warning(
                    f"{context}: text of notice {notice!r} has {len(text)} characters; "
                    f"truncated to {MAXIMUM_TEXT_LENGTH}"
                ))

        return self.result(warnings, errors)
