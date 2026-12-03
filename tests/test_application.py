from unittest.mock import Mock

import pytest

from dino2gtfs.application.convert import convert_archive
from dino2gtfs.application.inspect import inspect_archive
from dino2gtfs.inspectors.intf_inspector import InspectionResult
from dino2gtfs.infrastructure.sqlite import temporary_database


def test_conversion_delegates_imported_database(tmp_path):
    profile = Mock()
    profile.convert.side_effect = RuntimeError("stub")
    destination = tmp_path / "out.zip"
    settings = {}
    with temporary_database() as database:
        with pytest.raises(RuntimeError, match="stub"):
            convert_archive(profile, settings, database, destination)
        profile.convert.assert_called_once_with(database, destination, settings)

def test_inspection_delegates_to_profile_converter():
    profile = Mock()
    expected = InspectionResult(warnings=(), errors=())
    profile.inspect.return_value = expected
    with temporary_database() as database:
        actual = inspect_archive(profile, {}, database, "error")
    assert actual is expected
    profile.inspect.assert_called_once_with(database, {}, "error")
