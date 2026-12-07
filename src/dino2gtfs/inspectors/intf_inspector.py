"""Inspector contracts."""
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class InspectionFinding:
    """One warning or error found while inspecting source data."""

    level: str
    component: str
    message: str


@dataclass(frozen=True)
class InspectionResult:
    """Collected findings from an inspection."""

    warnings: tuple[InspectionFinding, ...]
    errors: tuple[InspectionFinding, ...]
    # All findings in the order of the checks; defaults to the warnings followed by the errors
    findings: tuple[InspectionFinding, ...] = ()

    def __post_init__(self) -> None:
        if not self.findings:
            object.__setattr__(self, "findings", self.warnings + self.errors)


class Inspector(Protocol):
    """Inspect imported DINO data without transforming or exporting it."""

    def initialize(self, database: sqlite3.Connection,
                   settings: Mapping[str, Any]) -> None: ...

    def inspect(self, database: sqlite3.Connection,
                settings: Mapping[str, Any]) -> InspectionResult: ...
