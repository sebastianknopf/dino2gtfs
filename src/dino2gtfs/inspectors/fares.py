"""Fare zone and ticketing source data checks."""
from collections.abc import Mapping

from dino2gtfs.domain.diagnostics import MISSING_COLUMNS, MISSING_FARE_ZONE, MISSING_TICKETING_ATTRIBUTES, source_name
from dino2gtfs.domain.errors import ConfigurationError
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult
from dino2gtfs.transformers.base_transformer import source_rows
from dino2gtfs.transformers.fares import ticketing_attribute_names


def _present(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


class FaresInspector(InspectorBase):
    """Check fare zones and configured ticketing attributes."""

    component = "FaresInspector"

    def run(self) -> InspectionResult:
        warnings: list[InspectionFinding] = []
        errors: list[InspectionFinding] = []
        features = self.settings.get("features", {})
        if not isinstance(features, Mapping):
            raise ConfigurationError("features must be a mapping")
        enabled = features.get("fares", False)
        if not isinstance(enabled, bool):
            raise ConfigurationError("features.fares must be a boolean")
        if not enabled:
            return self.result(warnings, errors)

        options = self.settings.get("options", {})
        if not isinstance(options, Mapping):
            raise ConfigurationError("options must be a mapping")
        for option in ("extract_fares_v1", "extract_fares_v2", "extract_ticketing_deep_links"):
            if not isinstance(options.get(option, False), bool):
                raise ConfigurationError(f"options.{option} must be a boolean")

        if options.get("extract_fares_v1", False) or options.get("extract_fares_v2", False):
            for rowid, row in self.table_rows("stop"):
                if not any(_present(row.get(f"FARE_ZONE{index}_NR")) for index in range(1, 7)):
                    warnings.append(self.warning(MISSING_FARE_ZONE.format(
                        context=f"stop.din row {rowid}", name=source_name(row, "STOP_NAME", "STOP_NR"),
                        version=row.get("VERSION"), stop_number=row.get("STOP_NR"),
                    )))

        if options.get("extract_ticketing_deep_links", False):
            names = tuple(dict.fromkeys(ticketing_attribute_names(options).values()))
            columns = set(self.table_columns("line_attribute"))
            if columns:
                missing = {"VERSION", "LINE_NR", "ATT_SHORT_NAME", "ATT_VALUE"} - columns
                if missing:
                    errors.append(self.error(MISSING_COLUMNS.format(
                        table="line_attribute", columns=", ".join(sorted(missing))
                    )))
                else:
                    self._check_ticketing(names, warnings)

        return self.result(warnings, errors)

    def _check_ticketing(self, names: tuple[str, ...], warnings: list[InspectionFinding]) -> None:
        attributes: dict[tuple[object, object], dict[str, object]] = {}
        for _, row in source_rows(self.database, "line_attribute"):
            name = row.get("ATT_SHORT_NAME")
            if isinstance(name, str) and name in names:
                attributes.setdefault((row.get("VERSION"), row.get("LINE_NR")), {})[name] = row.get("ATT_VALUE")

        lines: dict[tuple[object, object], tuple[int, dict[str, object]]] = {}
        if self.table_columns("line"):
            for rowid, row in source_rows(self.database, "line"):
                lines[(row.get("VERSION"), row.get("LINE_NR"))] = (rowid, row)

        if not any(
            _present(values.get(name))
            for key, values in attributes.items() if key in lines for name in names
        ):
            return

        for key, (rowid, row) in lines.items():
            values = attributes.get(key, {})
            missing = [name for name in names if not _present(values.get(name))]
            if missing:
                warnings.append(self.warning(MISSING_TICKETING_ATTRIBUTES.format(
                    context=f"line.din row {rowid}", missing=", ".join(repr(name) for name in missing),
                    name=source_name(row, "LINE_NAME", "LINE_NR"), version=key[0], line_number=key[1],
                )))
