"""Data inspection use case."""
import sqlite3
from collections.abc import Mapping
from typing import Any

from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult
from dino2gtfs.profiles.intf_profile import Profile


def inspect_archive(profile: Profile, settings: Mapping[str, Any],
                    database: sqlite3.Connection, level: str = "warning") -> InspectionResult:
    """Run the profile's validation components without exporting GTFS."""
    try:
        return profile.inspect(database, settings, level)
    except Exception as exc:
        return InspectionResult(warnings=(), errors=(InspectionFinding(
            "ERROR",
            "profile",
            f"{type(exc).__name__}: {exc}",
        ),))
