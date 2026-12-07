"""Notice source data checks."""
from dino2gtfs.domain.diagnostics import NOTICE_MISSING_TEXT, NOTICE_TRUNCATED
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult
from dino2gtfs.transformers.notices import MAXIMUM_TEXT_LENGTH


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
            line = row.get("LINE_NR")
            key = (row.get("VERSION"), line if isinstance(line, str) and line.strip() else None, row.get("NOTICE"))
            text = row.get("NOTICE_TEXT")
            if not isinstance(text, str) or not text.strip():
                warnings.append(self.warning(NOTICE_MISSING_TEXT.format(context=context, key=key)))
                continue
            if len(text) > MAXIMUM_TEXT_LENGTH:
                warnings.append(self.warning(NOTICE_TRUNCATED.format(
                    context=context, key=key, length=len(text), maximum=MAXIMUM_TEXT_LENGTH
                )))

        return self.result(warnings, errors)
