"""Reusable implementation for profiles."""
import logging
import sqlite3
from pathlib import Path
from collections.abc import Mapping
from typing import Any, ClassVar

from dino2gtfs.inspectors.intf_inspector import (
    InspectionFinding,
    InspectionResult,
    Inspector,
)
from dino2gtfs.domain.errors import ConverterError
from dino2gtfs.transformers.base_transformer import TransformerBase


class ProfileBase:
    """Provide common conversion and inspection behavior for profiles."""

    profile_name: ClassVar[str]
    transformers: tuple[type[TransformerBase], ...] = ()
    inspectors: tuple[type[Inspector], ...] = ()

    def transform_start(self) -> None:
        logging.getLogger(__name__).info("starting transformations with %s", self.profile_name)

    def inspect_start(self) -> None:
        logging.getLogger(__name__).info("starting %s data inspection", self.profile_name)

    def inspect_complete(self, warning_count: int, error_count: int) -> None:
        logging.getLogger(__name__).info(
            "completed %s data inspection: %d warning(s), %d error(s)",
            self.profile_name, warning_count, error_count,
        )

    def convert(self, database: sqlite3.Connection, destination: Path,
                settings: Mapping[str, Any]) -> None:
        self.transform_start()
        for transformer in self.transformers:
            instance = transformer()
            instance.initialize(database, settings)
            instance.transform(database, settings)

    def inspect(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> InspectionResult:
        self.inspect_start()
        warnings: list[InspectionFinding] = []
        errors: list[InspectionFinding] = []
        findings: list[InspectionFinding] = []

        for index, inspector_type in enumerate(self.inspectors):
            name = inspector_type.__name__
            savepoint = f"dino_inspection_{index}"
            database.execute(f'SAVEPOINT "{savepoint}"')
            try:
                result = inspector_type().inspect(database, settings)
                warnings.extend(result.warnings)
                errors.extend(result.errors)
                findings.extend(result.findings)
            except ConverterError as exc:
                database.execute(f'ROLLBACK TO "{savepoint}"')
                errors.append(InspectionFinding("ERROR", name, str(exc)))
                findings.append(errors[-1])
            except Exception as exc:
                database.execute(f'ROLLBACK TO "{savepoint}"')
                errors.append(InspectionFinding("ERROR", name, f"{type(exc).__name__}: {exc}"))
                findings.append(errors[-1])
            finally:
                database.execute(f'RELEASE "{savepoint}"')

        self.inspect_complete(len(warnings), len(errors))
        
        return InspectionResult(warnings=tuple(warnings), errors=tuple(errors), findings=tuple(findings))
