import math

import pytest

from dino2gtfs.domain.haversine_function import EARTH_RADIUS, haversine


def test_identical_points_have_no_distance():
    assert haversine((50.0, 8.0), (50.0, 8.0)) == 0.0


def test_one_degree_of_latitude_or_equatorial_longitude():
    expected = EARTH_RADIUS * math.pi / 180

    assert haversine((0.0, 0.0), (1.0, 0.0)) == pytest.approx(expected)
    assert haversine((0.0, 0.0), (0.0, 1.0)) == pytest.approx(expected)


def test_distance_is_symmetric():
    first, second = (52.52, 13.405), (48.137, 11.575)

    assert haversine(first, second) == pytest.approx(haversine(second, first))


def test_known_city_distance():
    # Berlin to Munich is roughly 504 km as the crow flies
    assert haversine((52.52, 13.405), (48.137, 11.575)) == pytest.approx(504_000, rel=0.01)


def test_longitude_degrees_shrink_with_latitude():
    assert haversine((60.0, 0.0), (60.0, 1.0)) == pytest.approx(haversine((0.0, 0.0), (0.0, 1.0)) / 2, rel=0.001)


def test_antipodal_points_span_half_the_circumference():
    assert haversine((0.0, 0.0), (0.0, 180.0)) == pytest.approx(math.pi * EARTH_RADIUS)
