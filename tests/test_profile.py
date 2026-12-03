from dino2gtfs.profiles.dino212_default.profile import Dino212Profile

def test_profile():
    profile = Dino212Profile()
    assert profile.name == "dino212_default"
    assert callable(profile.convert)
    assert callable(profile.inspect)
