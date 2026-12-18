import logging

import pytest

from dino2gtfs.domain.errors import ConfigurationError, InputError
from dino2gtfs.infrastructure.sqlite import temporary_database
from dino2gtfs.transformers.shapes import ShapesTransformer


SETTINGS = {
    "input": {"crs": "EPSG:4326"},
    "ids": {"shapes": {"mode": "template", "template": "shape:{gtfs.canonical}"}},
    "options": {"extract_incomplete_shapes": True},
}
STRICT_SETTINGS = {key: value for key, value in SETTINGS.items() if key != "options"}


def transform(db, settings=SETTINGS):
    transformer = ShapesTransformer()
    transformer.initialize(db, settings)
    transformer.transform(db, settings)


def create_tables(db):
    db.execute("CREATE TABLE dino_version (VERSION TEXT, PERIOD_PRIORITY TEXT)")
    db.execute(
        "CREATE TABLE dino_route (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, "
        "LINE_CONSEC_NR TEXT, STOP_NR TEXT, STOPPING_POINT_NR TEXT)"
    )
    db.execute(
        "CREATE TABLE dino_link (VERSION TEXT, LINK_ID TEXT, ORIG_STOP_NR TEXT, ORIG_STOP_AREA_NR TEXT, "
        "STOPPING_POINT_NR TEXT, DEST_STOP_NR TEXT, DEST_STOP_AREA_NR TEXT, DEST_STOPPING_POINT_NR TEXT)"
    )
    db.execute(
        "CREATE TABLE dino_link_geometry (VERSION TEXT, LINK_ID TEXT, LINK_CONSEC_PT_NR TEXT, "
        "LINK_PT_X TEXT, LINK_PT_Y TEXT)"
    )
    db.execute(
        "CREATE TABLE dino_stop_point (VERSION TEXT, STOP_NR TEXT, STOP_AREA_NR TEXT, STOPPING_POINT_NR TEXT)"
    )
    db.execute(
        "CREATE TABLE dino_stop_area (VERSION TEXT, STOP_NR TEXT, STOP_AREA_NR TEXT, "
        "STOP_AREA_POS_X TEXT, STOP_AREA_POS_Y TEXT)"
    )
    db.execute(
        "CREATE TABLE map_stop_point_2_stops "
        "(VERSION TEXT, STOP_ID TEXT, STOP_AREA_ID TEXT, STOPPING_POINT_NR TEXT, gtfs_id TEXT)"
    )


def add_stop(db, version, stop, lat, lon, final=None, mapped=True):
    """Add a source stopping point 1 in area 1 and map it to a final stop; shapes must not read gtfs_stops."""
    db.execute("INSERT INTO dino_stop_point VALUES (?, ?, '1', '1')", (version, stop))
    db.execute("INSERT INTO dino_stop_area VALUES (?, ?, '1', ?, ?)", (version, stop, lon, lat))
    if mapped:
        db.execute("INSERT INTO map_stop_point_2_stops VALUES (?, ?, '1', '1', ?)", (version, stop, final or f"S{stop}"))


def add_route(db, version, line, stops, direction="1", links=True):
    db.executemany("INSERT INTO dino_route VALUES (?, ?, 'V', ?, ?, ?, '1')", [
        (version, line, direction, str(index), stop) for index, stop in enumerate(stops, 1)
    ])
    if links:
        db.executemany("INSERT INTO dino_link VALUES (?, ?, ?, '1', '1', ?, '1', '1')", [
            (version, f"{origin}{destination}", origin, destination) for origin, destination in zip(stops, stops[1:])
        ])


def shape(db, shape_id):
    return db.execute(
        "SELECT shape_pt_lat, shape_pt_lon, shape_pt_sequence, shape_dist_traveled FROM gtfs_shapes "
        "WHERE shape_id = ? ORDER BY shape_pt_sequence", (shape_id,)
    ).fetchall()


def test_shape_follows_link_geometry_between_final_stops():
    with temporary_database() as db:
        create_tables(db)
        add_stop(db, "1", "A", 50.0, 8.0)
        add_stop(db, "1", "B", 50.0, 8.2)
        add_route(db, "1", "L", ["A", "B"], links=False)
        db.execute("INSERT INTO dino_link VALUES ('1', 'K1', 'A', '1', '1', 'B', '1', '1')")
        db.executemany("INSERT INTO dino_link_geometry VALUES ('1', 'K1', ?, ?, ?)", [
            ("2", "8.1", "50.1"), ("1", "8.0", "50.0"), ("3", "8.2", "50.0"),
        ])

        transform(db)

        points = shape(db, "shape:1:L:V:1")
        assert [point[:2] for point in points] == [(50.0, 8.0), (50.1, 8.1), (50.0, 8.2)]
        assert [point[2] for point in points] == [0, 1, 2]
        assert points[0][3] == 0 and 0 < points[1][3] < points[2][3]
        assert db.execute("SELECT * FROM map_route_2_shapes").fetchall() == [("1", "L", "V", "1", "shape:1:L:V:1")]


def test_collinear_geometry_points_are_simplified_once():
    with temporary_database() as db:
        create_tables(db)
        add_stop(db, "1", "A", 50.0, 8.0)
        add_stop(db, "1", "B", 50.0, 8.3)
        add_route(db, "1", "L", ["A", "B"], links=False)
        db.execute("INSERT INTO dino_link VALUES ('1', 'K1', 'A', '1', '1', 'B', '1', '1')")
        db.executemany("INSERT INTO dino_link_geometry VALUES ('1', 'K1', ?, ?, ?)", [
            ("1", "8.0", "50.0"), ("2", "8.1", "50.0"), ("3", "8.2", "50.0"), ("4", "8.3", "50.0"),
        ])

        transform(db)

        assert [point[:3] for point in shape(db, "shape:1:L:V:1")] == [(50.0, 8.0, 0), (50.0, 8.3, 1)]


def test_disabled_shapes_feature_generates_nothing():
    with temporary_database() as db:
        create_tables(db)
        add_stop(db, "1", "A", 50.0, 8.0)
        add_stop(db, "1", "B", 50.0, 8.2)
        add_route(db, "1", "L", ["A", "B"])

        transform(db, {**SETTINGS, "features": {"shapes": False}})

        assert db.execute("SELECT COUNT(*) FROM gtfs_shapes").fetchone() == (0,)
        assert db.execute("SELECT COUNT(*) FROM map_route_2_shapes").fetchone() == (0,)


def test_shape_starts_and_ends_at_first_and_last_stop():
    with temporary_database() as db:
        create_tables(db)
        add_stop(db, "1", "A", 50.0, 8.0)
        add_stop(db, "1", "B", 50.0, 8.2)
        add_route(db, "1", "L", ["A", "B"], links=False)
        db.execute("INSERT INTO dino_link VALUES ('1', 'K1', 'A', '1', '1', 'B', '1', '1')")
        db.executemany("INSERT INTO dino_link_geometry VALUES ('1', 'K1', ?, ?, ?)", [
            ("1", "8.001", "50.001"), ("2", "8.1", "50.1"), ("3", "8.199", "50.001"),
        ])

        transform(db)

        points = shape(db, "shape:1:L:V:1")
        assert [point[:2] for point in points] == [(50.0, 8.0), (50.1, 8.1), (50.0, 8.2)]


def test_missing_geometry_falls_back_to_stops_with_warning(caplog):
    with temporary_database() as db:
        create_tables(db)
        add_stop(db, "1", "A", 50.0, 8.0)
        add_stop(db, "1", "B", 50.0, 8.2)
        add_route(db, "1", "L", ["A", "B"])

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert [point[:2] for point in shape(db, "shape:1:L:V:1")] == [(50.0, 8.0), (50.0, 8.2)]
        assert (
            "no link geometry between stopping points 'A' and 'B'"
        ) in caplog.text


@pytest.mark.parametrize("missing", ["link", "geometry"])
@pytest.mark.parametrize("explicit_false", [False, True])
def test_incomplete_route_is_mapped_to_null_by_default(missing, explicit_false, caplog):
    settings = {**STRICT_SETTINGS, "options": {"extract_incomplete_shapes": False}} if explicit_false else STRICT_SETTINGS
    with temporary_database() as db:
        create_tables(db)
        for stop, lon in (("A", 8.0), ("B", 8.2), ("C", 8.4)):
            add_stop(db, "1", stop, 50.0, lon)
        add_route(db, "1", "L", ["A", "B", "C"])
        db.executemany("INSERT INTO dino_link_geometry VALUES ('1', 'AB', ?, ?, ?)", [
            ("1", "8.0", "50.0"), ("2", "8.2", "50.0"),
        ])
        if missing == "link":
            db.execute("DELETE FROM dino_link WHERE LINK_ID = 'BC'")
        db.execute("DELETE FROM dino_stop_area")

        with caplog.at_level(logging.WARNING):
            transform(db, settings)

        assert db.execute("SELECT * FROM gtfs_shapes").fetchall() == []
        assert db.execute("SELECT * FROM map_route_2_shapes").fetchall() == [("1", "L", "V", "1", None)]
        assert "no shape created" in caplog.text


@pytest.mark.parametrize("missing_version", ["1", "2"])
def test_incomplete_routes_do_not_share_complete_shapes(missing_version):
    with temporary_database() as db:
        create_tables(db)
        for version in ("1", "2"):
            add_stop(db, version, "A", 50.0, 8.0)
            add_stop(db, version, "B", 50.0, 8.2)
            add_route(db, version, "L", ["A", "B"])
        complete_version = "2" if missing_version == "1" else "1"
        db.executemany("INSERT INTO dino_link_geometry VALUES (?, 'AB', ?, ?, ?)", [
            (complete_version, "1", "8.0", "50.0"), (complete_version, "2", "8.2", "50.0"),
        ])
        transform(db, STRICT_SETTINGS)
        expected = f"shape:{complete_version}:L:V:1"
        assert db.execute("SELECT DISTINCT shape_id FROM gtfs_shapes").fetchall() == [(expected,)]
        assert dict(db.execute("SELECT VERSION, gtfs_id FROM map_route_2_shapes")) == {
            missing_version: None, complete_version: expected,
        }


def test_routes_with_same_incomplete_sequence_each_have_null_mapping():
    with temporary_database() as db:
        create_tables(db)
        add_stop(db, "1", "A", 50.0, 8.0)
        add_stop(db, "1", "B", 50.0, 8.2)
        add_route(db, "1", "L1", ["A", "B"], links=False)
        add_route(db, "1", "L2", ["A", "B"], links=False)
        transform(db, STRICT_SETTINGS)
        assert db.execute("SELECT LINE_NR, gtfs_id FROM map_route_2_shapes ORDER BY LINE_NR").fetchall() == [
            ("L1", None), ("L2", None),
        ]


@pytest.mark.parametrize("value", [None, "false", 1])
def test_extract_incomplete_shapes_requires_boolean(value):
    with temporary_database() as db:
        create_tables(db)
        with pytest.raises(ConfigurationError, match="options.extract_incomplete_shapes"):
            transform(db, {**STRICT_SETTINGS, "options": {"extract_incomplete_shapes": value}})


def test_routes_with_same_final_stops_share_the_shape_of_the_highest_ranked_version():
    with temporary_database() as db:
        create_tables(db)
        db.executemany("INSERT INTO dino_version VALUES (?, ?)", [("1", "5"), ("2", "5"), ("3", "1")])
        for version in ("1", "2", "3"):
            add_stop(db, version, "A", 50.0, 8.0)
            add_stop(db, version, "B", 50.0, 8.2)
            add_route(db, version, "L", ["A", "B"])

        transform(db)

        assert db.execute("SELECT DISTINCT shape_id FROM gtfs_shapes").fetchall() == [("shape:2:L:V:1",)]
        assert db.execute("SELECT VERSION, gtfs_id FROM map_route_2_shapes ORDER BY VERSION").fetchall() == [
            ("1", "shape:2:L:V:1"), ("2", "shape:2:L:V:1"), ("3", "shape:2:L:V:1"),
        ]


def test_equal_priority_prefers_last_version_and_different_sequences_stay_separate():
    with temporary_database() as db:
        create_tables(db)
        for stop, lon in (("A", 8.0), ("B", 8.2), ("C", 8.4)):
            add_stop(db, "1", stop, 50.0, lon)
            add_stop(db, "2", stop, 50.0, lon)
        add_route(db, "1", "L", ["A", "B"])
        add_route(db, "2", "L", ["A", "B"])
        add_route(db, "2", "L", ["A", "B", "C"], direction="2")

        transform(db)

        assert {row[0] for row in db.execute("SELECT shape_id FROM gtfs_shapes")} == {
            "shape:2:L:V:1", "shape:2:L:V:2",
        }


def test_missing_link_falls_back_to_stops_with_warning(caplog):
    with temporary_database() as db:
        create_tables(db)
        add_stop(db, "1", "A", 50.0, 8.0)
        add_stop(db, "1", "B", 50.0, 8.2)
        add_route(db, "1", "L", ["A", "B"], links=False)

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert [point[:2] for point in shape(db, "shape:1:L:V:1")] == [(50.0, 8.0), (50.0, 8.2)]
        assert (
            "no link in link.din between stopping points 'A' and 'B'; using a straight line"
        ) in caplog.text


def test_diagnostics_use_the_route_row_of_the_stopping_point(caplog):
    with temporary_database() as db:
        create_tables(db)
        for stop, lon in (("A", 8.0), ("B", 8.2), ("C", 8.4)):
            add_stop(db, "1", stop, 50.0, lon)
        add_route(db, "1", "L", ["A", "B", "C"], links=False)
        db.execute("INSERT INTO dino_link VALUES ('1', 'AB', 'A', '1', '1', 'B', '1', '1')")

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert "route.din row 1: no link geometry between stopping points 'A' and 'B'" in caplog.text
        assert "route.din row 2: no link in link.din between stopping points 'B' and 'C'" in caplog.text


def test_missing_link_warning_includes_source_station_names(caplog):
    with temporary_database() as db:
        create_tables(db)
        db.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT)")
        db.executemany("INSERT INTO dino_stop VALUES ('1', ?, ?)", [("A", "Town"), ("B", "Harbor")])
        add_stop(db, "1", "A", 50.0, 8.0)
        add_stop(db, "1", "B", 50.0, 8.2)
        add_route(db, "1", "L", ["A", "B"], links=False)
        with caplog.at_level(logging.WARNING):
            transform(db)
        assert "'Town' and 'Harbor'" in caplog.text


def test_versions_with_different_stop_numbers_are_deduplicated_by_final_stops():
    with temporary_database() as db:
        create_tables(db)
        add_stop(db, "1", "A", 50.0, 8.0, final="SA")
        add_stop(db, "1", "B", 50.0, 8.2, final="SB")
        add_stop(db, "2", "X", 50.0, 8.0, final="SA")
        add_stop(db, "2", "Y", 50.0, 8.2, final="SB")
        add_route(db, "1", "L", ["A", "B"])
        add_route(db, "2", "L", ["X", "Y"])

        transform(db)

        assert db.execute("SELECT DISTINCT shape_id FROM gtfs_shapes").fetchall() == [("shape:2:L:V:1",)]
        assert db.execute("SELECT VERSION, gtfs_id FROM map_route_2_shapes ORDER BY VERSION").fetchall() == [
            ("1", "shape:2:L:V:1"), ("2", "shape:2:L:V:1"),
        ]


def test_unmapped_stopping_point_fails():
    with temporary_database() as db:
        create_tables(db)
        add_stop(db, "1", "A", 50.0, 8.0)
        add_stop(db, "1", "B", 50.0, 8.2, mapped=False)
        add_route(db, "1", "L", ["A", "B"])

        with pytest.raises(InputError, match=r"route\.din row 2: stopping point .* = \(1, B, 1, 1\) has no final stop"):
            transform(db)


def test_unknown_stopping_point_fails():
    with temporary_database() as db:
        create_tables(db)
        add_stop(db, "1", "A", 50.0, 8.0)
        add_route(db, "1", "L", ["A", "X"])

        with pytest.raises(InputError, match=r"route\.din row 2: stopping point X:1 of VERSION '1' is missing"):
            transform(db)


def test_template_mode_is_required():
    with temporary_database() as db:
        create_tables(db)

        with pytest.raises(ConfigurationError, match="ids.shapes.mode must be template"):
            transform(db, {"ids": {"shapes": {"mode": "global"}}})
