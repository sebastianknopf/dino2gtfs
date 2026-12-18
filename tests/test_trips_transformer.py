import logging

import pytest

from dino2gtfs.domain.errors import CollisionError, ConfigurationError, InputError
from dino2gtfs.infrastructure.sqlite import temporary_database
from dino2gtfs.domain.haversine_function import haversine
from dino2gtfs.inspectors.trip import TripInspector
from dino2gtfs.inspectors.unique_id import UniqueIdInspector
from dino2gtfs.transformers.trips import TripsTransformer


SETTINGS = {"ids": {"trips": {"mode": "template", "template": "trip:{gtfs.canonical}"}}}


def transform(db, settings=SETTINGS):
    transformer = TripsTransformer()
    transformer.initialize(db, settings)
    transformer.transform(db, settings)


def create_tables(db):
    db.execute(
        "CREATE TABLE dino_trip (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, TRIP_ID TEXT, "
        "TRAIN_NR TEXT, TIMING_GROUP_NR TEXT, DEPARTURE_TIME TEXT, DAY_ATTRIBUTE_NR TEXT, RESTRICTION TEXT, "
        "GLOBAL_ID TEXT, BIKE_ALLOWED TEXT)"
    )
    db.execute(
        "CREATE TABLE dino_route (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, "
        "LINE_CONSEC_NR TEXT, STOP_NR TEXT, STOPPING_POINT_NR TEXT, STOPPING_POINT_TYPE TEXT, LENGTH TEXT)"
    )
    db.execute(
        "CREATE TABLE dino_timing_pattern (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, "
        "LINE_CONSEC_NR TEXT, TIMING_GROUP_NR TEXT, TT_REL TEXT, STOPPING_TIME TEXT)"
    )
    db.execute(
        "CREATE TABLE dino_trip_stop_time (VERSION TEXT, LINE_NR TEXT, TRIP_ID TEXT, LINE_CONSEC_NR TEXT, "
        "STOPPING_TIME TEXT)"
    )
    db.execute("CREATE TABLE dino_line (VERSION TEXT, LINE_NR TEXT, BRANCH_NR TEXT)")
    db.execute(
        "CREATE TABLE dino_vehicle_destination_text "
        "(VERSION TEXT, BRANCH_NR TEXT, VDT_NR TEXT, VDT_TEXT_FRONT1 TEXT, VDT_TEXT_INTERIOR1 TEXT)"
    )
    db.execute(
        "CREATE TABLE dino_trip_vdt (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, TRIP_ID TEXT, "
        "LINE_CONSEC_NR TEXT, VDT_NR TEXT)"
    )
    db.execute(
        "CREATE TABLE map_line_2_routes (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, gtfs_id TEXT)"
    )
    db.execute(
        "CREATE TABLE map_route_2_shapes "
        "(VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, gtfs_id TEXT)"
    )
    db.execute(
        "CREATE TABLE map_calendar_2_calendar (VERSION TEXT, DAY_ATTRIBUTE_NR TEXT, RESTRICTION TEXT, gtfs_id TEXT)"
    )
    db.execute("CREATE TABLE map_stop_2_stops (VERSION TEXT, STOP_ID TEXT, gtfs_id TEXT)")
    db.execute(
        "CREATE TABLE map_stop_point_2_stops "
        "(VERSION TEXT, STOP_ID TEXT, STOP_AREA_ID TEXT, STOPPING_POINT_NR TEXT, gtfs_id TEXT)"
    )


def add_line(db, shape=True, start="86100", restriction=None, bikes=None):
    """Add line L with the stops A (0), B (5), C (2) and D (3), one trip and all mapping rows.

    Arrivals follow from the pattern: B after 60s, C after 120s, D after 180s; dwell times are 0, 30, 60 and 0s.
    The segments to B, C and D are 100m, 200m and 300m long.
    """
    db.executemany("INSERT INTO dino_route VALUES ('1', 'L', 'V', '1', ?, ?, '1', ?, ?)", [
        ("1", "A", "0", "0"), ("2", "B", "5", "100"), ("3", "C", "2", "200"), ("4", "D", "3", "300"),
    ])
    db.executemany("INSERT INTO dino_timing_pattern VALUES ('1', 'L', 'V', '1', ?, 'G', ?, ?)", [
        ("1", "0", "0"), ("2", "60", "30"), ("3", "120", "60"), ("4", "180", "0"),
    ])
    db.execute("INSERT INTO dino_trip VALUES ('1', 'L', 'V', '1', 'T1', '4711', 'G', ?, 'D1', ?, NULL, ?)",
               (start, restriction, bikes))
    db.execute("INSERT INTO map_line_2_routes VALUES ('1', 'L', 'V', '1', 'route:L')")
    db.execute("INSERT INTO map_calendar_2_calendar VALUES ('1', 'D1', ?, 'service:1:D1')", (restriction,))
    db.executemany("INSERT INTO map_stop_point_2_stops VALUES ('1', ?, '1', '1', ?)", [
        (stop, f"S{stop}") for stop in "ABCD"
    ])
    if shape:
        db.execute("INSERT INTO map_route_2_shapes VALUES ('1', 'L', 'V', '1', 'shape:1:L:V:1')")
        add_shape(db, "shape:1:L:V:1", [(0.0, 0.0), (0.0, 0.001), (0.0, 0.002), (0.0, 0.003)])
        add_stop_positions(db, {f"S{stop}": (0.0, 0.001 * index) for index, stop in enumerate("ABCD")})


def add_service_constraint(db, trip_id, consecutive, stop, point, code):
    db.execute(
        "CREATE TABLE IF NOT EXISTS dino_service_constraint "
        "(VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, TRIP_ID TEXT, "
        "LINE_CONSEC_NR TEXT, STOP_NR TEXT, STOPPING_POINT_NR TEXT, SERVICE_INTERDICTION_CODE TEXT)"
    )
    db.execute(
        "INSERT INTO dino_service_constraint VALUES ('1', 'L', 'V', '1', ?, ?, ?, ?, ?)",
        (trip_id, consecutive, stop, point, code),
    )


def add_shape(db, shape_id, points):
    db.executemany("INSERT INTO gtfs_shapes (shape_id, shape_pt_lat, shape_pt_lon, shape_pt_sequence) VALUES (?, ?, ?, ?)", [
        (shape_id, lat, lon, index) for index, (lat, lon) in enumerate(points)
    ])


def add_stop_positions(db, positions):
    db.executemany("INSERT INTO gtfs_stops (stop_id, stop_lat, stop_lon) VALUES (?, ?, ?)", [
        (stop_id, lat, lon) for stop_id, (lat, lon) in positions.items()
    ])


def stop_times(db):
    return db.execute(
        "SELECT stop_id, stop_sequence, arrival_time, departure_time, pickup_type, drop_off_type, stop_headsign "
        "FROM gtfs_stop_times ORDER BY stop_sequence"
    ).fetchall()


def test_trip_and_stop_times_use_mapped_ids_and_timing_pattern():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)

        transform(db)

        assert db.execute(
            "SELECT trip_id, route_id, service_id, trip_short_name, direction_id, shape_id FROM gtfs_trips"
        ).fetchall() == [("trip:1:L:V:1:T1:D1", "route:L", "service:1:D1", "4711", 0, "shape:1:L:V:1")]
        # B is omitted, the sequence is renumbered, and the trip runs over midnight
        assert stop_times(db) == [
            ("SA", 1, "23:55:00", "23:55:00", 0, 0, None),
            ("SC", 2, "23:58:30", "23:59:30", 1, 0, None),
            ("SD", 3, "24:02:30", "24:02:30", 0, 1, None),
        ]
        assert db.execute("SELECT * FROM map_trip_2_trips").fetchall() == [
            ("1", "L", "V", "1", "T1", "D1", None, "trip:1:L:V:1:T1:D1")
        ]


def test_shape_dist_traveled_matches_stops_onto_the_shape_in_shape_units():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)

        transform(db)

        step = round(haversine((0.0, 0.0), (0.0, 0.001)), 3)
        assert db.execute(
            "SELECT stop_id, shape_dist_traveled FROM gtfs_stop_times ORDER BY stop_sequence"
        ).fetchall() == [("SA", 0.0), ("SC", pytest.approx(2 * step, abs=0.002)), ("SD", pytest.approx(3 * step, abs=0.002))]
        # The distances equal the shape point distances as written by the shapes transformer
        assert db.execute("SELECT shape_dist_traveled FROM gtfs_stop_times WHERE stop_id = 'SA'").fetchone() == (0.0,)


def test_loop_trip_gets_increasing_distances_and_distances_are_cached_per_shape():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("DELETE FROM gtfs_shapes")
        db.execute("DELETE FROM gtfs_stops")
        add_shape(db, "shape:1:L:V:1", [(0.0, 0.0), (0.0, 0.001), (0.001, 0.001), (0.0, 0.0)])
        add_stop_positions(db, {"SA": (0.0, 0.0), "SB": (0.0, 0.001), "SC": (0.001, 0.001), "SD": (0.0, 0.0)})
        db.execute("UPDATE dino_route SET STOPPING_POINT_TYPE = '0'")
        db.execute("INSERT INTO dino_trip VALUES ('1', 'L', 'V', '1', 'T2', '4712', 'G', '3600', 'D1', NULL, NULL, NULL)")

        transform(db)

        distances = db.execute(
            "SELECT trip_id, stop_id, shape_dist_traveled FROM gtfs_stop_times ORDER BY trip_id, stop_sequence"
        ).fetchall()
        assert [row[1] for row in distances[:4]] == ["SA", "SB", "SC", "SD"]
        values = [row[2] for row in distances[:4]]
        assert values[0] == 0.0 and values == sorted(values) and len(set(values)) == 4
        assert [row[2] for row in distances[4:]] == values


def test_stops_are_projected_onto_the_segments_and_stay_strictly_increasing():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("DELETE FROM gtfs_shapes")
        db.execute("DELETE FROM gtfs_stops")
        db.execute("UPDATE dino_route SET STOPPING_POINT_TYPE = '0'")
        add_shape(db, "shape:1:L:V:1", [(0.0, 0.0), (0.0, 0.002), (0.002, 0.002)])
        # B and C lie beyond the corner and project onto the same point; D is off the line between two vertices
        add_stop_positions(db, {
            "SA": (0.0, 0.0), "SB": (-0.0005, 0.0021), "SC": (-0.0003, 0.0022), "SD": (0.001, 0.0021),
        })

        transform(db)

        values = [row[0] for row in db.execute(
            "SELECT shape_dist_traveled FROM gtfs_stop_times ORDER BY stop_sequence"
        )]
        corner = round(haversine((0.0, 0.0), (0.0, 0.002)), 3)
        assert values[0] == 0.0 and values == sorted(set(values))
        assert values[1] == pytest.approx(corner, abs=0.01) and values[2] == pytest.approx(corner, abs=0.01)
        assert values[3] == pytest.approx(corner + round(haversine((0.0, 0.002), (0.001, 0.002)), 3), abs=0.01)


def test_trip_without_shape_has_no_distances():
    with temporary_database() as db:
        create_tables(db)
        add_line(db, shape=False)

        transform(db)

        assert db.execute("SELECT DISTINCT shape_dist_traveled FROM gtfs_stop_times").fetchall() == [(None,)]


def test_trip_with_null_shape_mapping_has_no_shape_or_distances(caplog):
    with temporary_database() as db:
        create_tables(db)
        add_line(db, shape=False)
        db.execute("INSERT INTO map_route_2_shapes VALUES ('1', 'L', 'V', '1', NULL)")

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert db.execute("SELECT shape_id FROM gtfs_trips").fetchall() == [(None,)]
        assert db.execute("SELECT DISTINCT shape_dist_traveled FROM gtfs_stop_times").fetchall() == [(None,)]
        assert "has no shape" in caplog.text


def test_stop_without_coordinates_fails():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("DELETE FROM gtfs_stops WHERE stop_id = 'SC'")

        with pytest.raises(InputError, match="SC"):
            transform(db)


@pytest.mark.parametrize(("value", "expected"), [("0", 2), ("1", 1), ("2", 0), (None, 0), ("", 0)])
def test_bikes_allowed(value, expected):
    with temporary_database() as db:
        create_tables(db)
        add_line(db, bikes=value)

        transform(db)

        assert db.execute("SELECT bikes_allowed FROM gtfs_trips").fetchone() == (expected,)


def test_only_types_minus_one_and_five_are_omitted():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("UPDATE dino_route SET STOPPING_POINT_TYPE = '-1' WHERE STOP_NR = 'B'")
        db.execute("UPDATE dino_route SET STOPPING_POINT_TYPE = '9' WHERE STOP_NR = 'C'")
        db.execute("UPDATE dino_route SET STOPPING_POINT_TYPE = '' WHERE STOP_NR = 'D'")

        transform(db)

        assert [(row[0], row[4], row[5]) for row in stop_times(db)] == [("SA", 0, 0), ("SC", 0, 0), ("SD", 0, 0)]


@pytest.mark.parametrize(
    ("code", "stop_type", "expected", "unconstrained"),
    [
        ("A", "0", (1, 0), (0, 0)),
        ("E", "0", (0, 1), (0, 0)),
        ("A", "1", (1, 3), (3, 3)),
        ("E", "1", (3, 1), (3, 3)),
    ],
)
def test_service_constraint_overrides_only_its_restricted_side(code, stop_type, expected, unconstrained):
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("UPDATE dino_route SET STOPPING_POINT_TYPE = ? WHERE STOP_NR = 'C'", (stop_type,))
        db.execute(
            "INSERT INTO dino_trip SELECT VERSION, LINE_NR, STR_LINE_VAR, LINE_DIR_NR, 'T2', TRAIN_NR, "
            "TIMING_GROUP_NR, DEPARTURE_TIME, DAY_ATTRIBUTE_NR, RESTRICTION, NULL, BIKE_ALLOWED "
            "FROM dino_trip WHERE TRIP_ID = 'T1'"
        )
        add_service_constraint(db, "T1", "3", "C", "1", code)

        transform(db)

        assert db.execute(
            "SELECT trip_id, pickup_type, drop_off_type FROM gtfs_stop_times "
            "WHERE stop_id = 'SC' ORDER BY trip_id"
        ).fetchall() == [
            ("trip:1:L:V:1:T1:D1", *expected),
            ("trip:1:L:V:1:T2:D1", *unconstrained),
        ]


@pytest.mark.parametrize("code", ["I", "1"])
def test_local_origin_destination_constraints_do_not_change_stop_flags(code):
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("UPDATE dino_route SET STOPPING_POINT_TYPE = '0' WHERE STOP_NR = 'C'")
        add_service_constraint(db, "T1", "3", "C", "1", code)

        transform(db)

        assert db.execute(
            "SELECT pickup_type, drop_off_type FROM gtfs_stop_times WHERE stop_id = 'SC'"
        ).fetchone() == (0, 0)


def test_trip_id_and_headsign_are_free_of_whitespace_and_control_characters():
    for settings, global_id in ((SETTINGS, None), ({"ids": {"trips": {"mode": "global"}}}, " A\tB\r\nC \n")):
        with temporary_database() as db:
            create_tables(db)
            add_line(db)
            add_branchless_destination(db)
            db.execute("UPDATE dino_vehicle_destination_text SET VDT_TEXT_FRONT1 = 'Alpha\tCity\r\n'")
            db.execute("UPDATE dino_trip SET GLOBAL_ID = ?, TRIP_ID = 'T\t1\n'", (global_id,))
            db.execute("UPDATE dino_trip_vdt SET TRIP_ID = 'T\t1\n'")

            transform(db, settings)

            expected = "A_B_C" if global_id else "trip:1:L:V:1:T_1_:D1"
            assert db.execute("SELECT trip_id, trip_headsign FROM gtfs_trips").fetchone() == (expected, "Alpha City")
            assert {row[0] for row in db.execute("SELECT trip_id FROM gtfs_stop_times")} == {expected}


def test_normalized_global_id_collision_matches_inspection() -> None:
    settings = {"ids": {"trips": {"mode": "global"}}}
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("UPDATE dino_trip SET GLOBAL_ID = ' A B '")
        db.execute(
            "INSERT INTO dino_trip SELECT VERSION, LINE_NR, STR_LINE_VAR, LINE_DIR_NR, 'T2', "
            "TRAIN_NR, TIMING_GROUP_NR, DEPARTURE_TIME, DAY_ATTRIBUTE_NR, RESTRICTION, 'A_B', BIKE_ALLOWED "
            "FROM dino_trip"
        )
        findings = UniqueIdInspector().inspect(db, settings).errors
        with pytest.raises(CollisionError) as error:
            transform(db, settings)

        assert len(findings) == 1
        assert findings[0].message == str(error.value)
        assert "'A_B'" in findings[0].message


def test_missing_direction_message_matches_inspection() -> None:
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("UPDATE dino_trip SET LINE_DIR_NR = ''")
        findings = TripInspector().inspect(db, SETTINGS).errors
        with pytest.raises(InputError) as error:
            transform(db)
        assert [finding.message for finding in findings] == [str(error.value)]


def test_stop_headsign_is_free_of_whitespace_and_control_characters():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("INSERT INTO dino_line VALUES ('1', 'L', NULL)")
        db.executemany("INSERT INTO dino_vehicle_destination_text VALUES ('1', NULL, ?, ?, NULL)", [
            ("1", "Alpha"), ("2", "Be\tta\r\n"),
        ])
        db.executemany("INSERT INTO dino_trip_vdt VALUES ('1', 'L', 'V', '1', 'T1', ?, ?)", [("1", "1"), ("3", "2")])

        transform(db)

        assert [row[6] for row in stop_times(db)] == [None, "Be ta", "Be ta"]


def test_disabled_features_suppress_shape_distance_and_headsigns(caplog):
    settings = {**SETTINGS, "features": {"shapes": False, "headsigns": False}}
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        add_branchless_destination(db)

        with caplog.at_level(logging.WARNING):
            transform(db, settings)

        assert db.execute("SELECT trip_headsign FROM gtfs_trips").fetchall() == [(None,)]
        assert {row[6] for row in stop_times(db)} == {None}
        assert db.execute("SELECT DISTINCT shape_dist_traveled FROM gtfs_stop_times").fetchall() == [(None,)]
        assert "no headsign found" not in caplog.text
        assert "has no shape" not in caplog.text
        assert db.execute("SELECT shape_id FROM gtfs_trips").fetchall() == [(None,)]


def test_trip_stop_time_overrides_pattern_dwell():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("INSERT INTO dino_trip_stop_time VALUES ('1', 'L', 'T1', '3', '0')")

        transform(db)

        assert [row[2:4] for row in stop_times(db)] == [
            ("23:55:00", "23:55:00"), ("23:58:30", "23:58:30"), ("24:01:30", "24:01:30"),
        ]


def test_service_is_resolved_by_day_attribute_and_restriction():
    with temporary_database() as db:
        create_tables(db)
        add_line(db, restriction="R")

        transform(db)

        assert db.execute("SELECT service_id FROM gtfs_trips").fetchall() == [("service:1:D1",)]
        # The restriction is part of the canonical trip ID
        assert db.execute("SELECT trip_id FROM gtfs_trips").fetchall() == [("trip:1:L:V:1:T1:D1:R",)]


def test_trip_headsign_and_stop_headsign_override():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("INSERT INTO dino_line VALUES ('1', 'L', '7')")
        db.executemany("INSERT INTO dino_vehicle_destination_text VALUES ('1', '7', ?, ?, NULL)", [
            ("1", "Alpha"), ("2", "Beta"),
        ])
        db.executemany("INSERT INTO dino_trip_vdt VALUES ('1', 'L', 'V', '1', 'T1', ?, ?)", [("1", "1"), ("3", "2")])

        transform(db)

        assert db.execute("SELECT trip_headsign FROM gtfs_trips").fetchall() == [("Alpha",)]
        assert [row[6] for row in stop_times(db)] == [None, "Beta", "Beta"]


def add_branchless_destination(db):
    db.execute("INSERT INTO dino_line VALUES ('1', 'L', NULL)")
    db.execute("INSERT INTO dino_vehicle_destination_text VALUES ('1', NULL, '1', 'Alpha', 'Inside')")
    db.execute("INSERT INTO dino_trip_vdt VALUES ('1', 'L', 'V', '1', 'T1', '1', '1')")


def test_destination_text_without_branch_is_accepted():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        add_branchless_destination(db)

        transform(db)

        assert db.execute("SELECT trip_headsign FROM gtfs_trips").fetchall() == [("Alpha",)]


def test_headsign_default_applies_only_without_destination_text(caplog):
    settings = {**SETTINGS, "defaults": {"trips": {"trip_headsign": "Unknown"}}}
    with temporary_database() as db:
        create_tables(db)
        add_line(db)

        with caplog.at_level(logging.WARNING):
            transform(db, settings)

        assert db.execute("SELECT trip_headsign FROM gtfs_trips").fetchall() == [("Unknown",)]
        assert "no headsign found" not in caplog.text

    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        add_branchless_destination(db)

        transform(db, settings)

        assert db.execute("SELECT trip_headsign FROM gtfs_trips").fetchall() == [("Alpha",)]


def test_headsign_override_uses_destination_text_column():
    settings = {
        **SETTINGS,
        "overrides": {"trips": {"trip_headsign": "{vehicle_destination_text.VDT_TEXT_INTERIOR1}"}},
    }
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        add_branchless_destination(db)

        transform(db, settings)

        assert db.execute("SELECT trip_headsign FROM gtfs_trips").fetchall() == [("Inside",)]


def test_headsign_override_with_unknown_placeholder_or_column_fails():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        settings = {**SETTINGS, "overrides": {"trips": {"trip_headsign": "{unknown.TRIP_ID}"}}}
        with pytest.raises(ConfigurationError, match="unsupported placeholder"):
            transform(db, settings)

    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        settings = {**SETTINGS, "overrides": {"trips": {"trip_headsign": "{vehicle_destination_text.NOPE}"}}}
        with pytest.raises(ConfigurationError, match="NOPE"):
            transform(db, settings)


def test_trip_mappings_use_related_last_rows_and_allow_clearing_headsign():
    settings = {
        **SETTINGS, "overrides": {"trips": {
            "trip_headsign": None, "direction_id": "{trip.LINE_DIR_NR}",
            "trip_short_name": "{route.STOP_NR}",
        }, "stop_times": {"timepoint": 1}},
    }
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        add_branchless_destination(db)
        transform(db, settings)
        assert db.execute("SELECT trip_headsign, direction_id, trip_short_name FROM gtfs_trips").fetchone() == (
            None, 1, "D",
        )
        assert db.execute("SELECT DISTINCT timepoint FROM gtfs_stop_times").fetchall() == [(1,)]


def test_trip_destination_mapping_uses_last_matching_source_row():
    settings = {**SETTINGS, "overrides": {"trips": {
        "trip_short_name": "{vehicle_destination_text.VDT_TEXT_FRONT1}",
    }}}
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("INSERT INTO dino_line VALUES ('1', 'L', '7')")
        db.executemany("INSERT INTO dino_vehicle_destination_text VALUES ('1', '7', ?, ?, NULL)", [
            ("1", "First"), ("2", "Last"),
        ])
        db.executemany("INSERT INTO dino_trip_vdt VALUES ('1', 'L', 'V', '1', 'T1', ?, ?)", [
            ("1", "1"), ("3", "2"),
        ])
        transform(db, settings)
        assert db.execute("SELECT trip_headsign, trip_short_name FROM gtfs_trips").fetchone() == ("First", "Last")

def test_missing_shape_warns_and_headsign_falls_back_to_last_stop_name(caplog):
    with temporary_database() as db:
        create_tables(db)
        add_line(db, shape=False)
        db.execute("INSERT INTO gtfs_stops (stop_id, stop_name) VALUES ('SD', 'Last Stop')")

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert "trip.din row 1: trip 'trip:1:L:V:1:T1:D1' has no shape" in caplog.text
        assert "no headsign found" not in caplog.text
        assert db.execute("SELECT shape_id, trip_headsign FROM gtfs_trips").fetchall() == [(None, "Last Stop")]


def test_unmapped_route_fails():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("DELETE FROM map_line_2_routes")

        with pytest.raises(InputError, match=r"trip\.din row 1: no GTFS route"):
            transform(db)


def test_unmapped_service_fails():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("DELETE FROM map_calendar_2_calendar")

        with pytest.raises(InputError, match=r"trip\.din row 1: no GTFS service for DAY_ATTRIBUTE_NR 'D1'"):
            transform(db)


def test_duplicate_trip_id_fails():
    with temporary_database() as db:
        create_tables(db)
        add_line(db)
        db.execute("INSERT INTO dino_trip VALUES ('1', 'L', 'V', '1', 'T2', '4712', 'G', '3600', 'D1', NULL, NULL, NULL)")
        settings = {"ids": {"trips": {"mode": "template", "template": "trip:{trip.VERSION}"}}}

        with pytest.raises(CollisionError, match="identity collision in gtfs_trips: 'trip:1'"):
            transform(db, settings)


def test_invalid_mode_fails():
    with temporary_database() as db:
        create_tables(db)

        with pytest.raises(ConfigurationError, match="ids.trips.mode must be global or template"):
            transform(db, {"ids": {"trips": {"mode": "other"}}})
