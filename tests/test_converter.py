import sqlite3
from pathlib import Path
from unittest.mock import Mock

from dino2gtfs.profiles.dino212_default.profile import Dino212Profile
from dino2gtfs.profiles.base_profile import ProfileBase
from dino2gtfs.transformers.agency import AgencyTransformer
from dino2gtfs.inspectors.base_inspector import InspectorBase

def test_profile_inherits_shared_base():
    assert issubclass(Dino212Profile, ProfileBase)

def test_dino_profile_exposes_separate_inspector_types():
    from dino2gtfs.inspectors.global_id import GlobalIdInspector
    converter = Dino212Profile()
    assert issubclass(converter.inspectors[0], InspectorBase)
    assert GlobalIdInspector in converter.inspectors

def test_profile_runs_selected_transformers(tmp_path: Path):
    transform = Mock()

    class CustomAgencyTransformer(AgencyTransformer):
        def transform(self, database, settings):
            transform(database, settings)

    profile = Dino212Profile()
    profile.transformers = (CustomAgencyTransformer,)
    settings = {"agency": {"timezone": "UTC"}}
    with sqlite3.connect(":memory:") as db:
        profile.convert(db, tmp_path / "out.zip", settings)
        transform.assert_called_once_with(db, settings)
