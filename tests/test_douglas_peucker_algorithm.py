from dino2gtfs.domain.douglas_peucker_algorithm import douglas_peucker


def test_collinear_points_are_removed_and_ends_are_kept():
    assert douglas_peucker([(0, 0), (1, 0), (2, 0), (3, 0)], 0.1) == [(0, 0), (3, 0)]


def test_points_beyond_tolerance_are_kept():
    assert douglas_peucker([(0, 0), (1, 0.05), (2, 0), (3, 0)], 0.1) == [(0, 0), (3, 0)]
    assert douglas_peucker([(0, 0), (1, 0.5), (2, 0), (3, 0)], 0.1) == [(0, 0), (1, 0.5), (2, 0), (3, 0)]


def test_short_and_closed_lines_are_handled():
    assert douglas_peucker([(0, 0), (1, 1)], 1) == [(0, 0), (1, 1)]
    assert douglas_peucker([(0, 0), (1, 1), (0, 0)], 0.1) == [(0, 0), (1, 1), (0, 0)]
