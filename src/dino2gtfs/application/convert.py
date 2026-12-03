"""Conversion use case."""
import sqlite3
from pathlib import Path
from collections.abc import Mapping
from typing import Any
from dino2gtfs.profiles.intf_profile import Profile

def convert_archive(profile: Profile, settings: Mapping[str, Any],
                    database: sqlite3.Connection, destination: Path) -> None:
    """Delegate conversion of imported data to the selected profile."""
    profile.convert(database, destination, settings)
