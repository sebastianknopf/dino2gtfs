from dino2gtfs.profiles.intf_profile import Profile
from dino2gtfs.profiles.dino212_default.profile import Dino212Profile

def test_profile_protocol_shape():
    profile = Dino212Profile()
    assert hasattr(profile, "convert")
    assert hasattr(profile, "inspect")
    assert not hasattr(profile, "importer")
