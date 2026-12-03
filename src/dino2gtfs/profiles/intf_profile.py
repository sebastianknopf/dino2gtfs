"""Interface for profiles."""
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from dino2gtfs.inspectors.intf_inspector import InspectionResult


class Profile(Protocol):
    """A named DINO conversion and inspection profile."""

    name: str

    def convert(self, database: sqlite3.Connection, destination: Path,
                settings: Mapping[str, Any]) -> None: ...

    def inspect(self, database: sqlite3.Connection, settings: Mapping[str, Any],
                level: str = "warning") -> InspectionResult: ...
