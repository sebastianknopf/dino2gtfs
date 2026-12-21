import logging

import pytest

from dino2gtfs.domain.errors import ConfigurationError, InputError
from dino2gtfs.infrastructure.sqlite import temporary_database
from dino2gtfs.transformers.transfers import TransfersTransformer


def transform(db, settings=None):
    settings = settings or {}
    transformer = TransfersTransformer()
    transformer.initialize(db, settings)
    transformer.transform(db, settings)


def create_tables(db):
    db.execute(
        "CREATE TABLE dino_stop_footpath (VERSION TEXT, ORIG_STOP_NR TEXT, ORIG_STOP_AREA_NR TEXT, "
        "DEST_STOP_NR TEXT, DEST_STOP_AREA_NR TEXT, TRANSFER_TIME TEXT, PROPERTY TEXT)"
    )
    db.execute(
        "CREATE TABLE dino_connection (VERSION TEXT, ORIG_DAY_ATTRIBUTE_NR TEXT, ORIG_LINE_NR TEXT, "
        "ORIG_LINE_DIR_NR TEXT, ORIG_STOP_NR TEXT, ORIG_STOP_AREA_NR TEXT, ORIG_TIME_INTERVAL_BEGIN TEXT, "
        "ORIG_TIME_INTERVAL_END TEXT, DEST_DAY_ATTRIBUTE_NR TEXT, DEST_LINE_NR TEXT, DEST_LINE_DIR_NR TEXT, "
        "DEST_STOP_NR TEXT, DEST_STOP_AREA_NR TEXT, DEST_TIME_INTERVAL_BEGIN TEXT, DEST_TIME_INTERVAL_END TEXT, "
        "TRANSFER_TIME TEXT, TRANSFER_DISTANCE TEXT, CONNECTION_TYPE TEXT)"
    )
    db.execute(
        "CREATE TABLE map_stop_point_2_stops "
        "(VERSION TEXT, STOP_ID TEXT, STOP_AREA_ID TEXT, STOPPING_POINT_NR TEXT, gtfs_id TEXT)"
    )
    db.execute("CREATE TABLE map_stop_2_stops (VERSION TEXT, STOP_ID TEXT, gtfs_id TEXT)")
    db.execute(
        "CREATE TABLE map_trip_2_trips (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, "
        "TRIP_ID TEXT, DAY_ATTRIBUTE_NR TEXT, RESTRICTION TEXT, gtfs_id TEXT)"
    )


def create_interchange_tables(db):
    db.execute(
        "CREATE TABLE dino_interchange_definition (VERSION TEXT, CONNECTION_NR TEXT, FEEDER_LINE_NR TEXT, "
        "FEEDER_DIR_NR TEXT, FEEDER_STOP_NR TEXT, FETCHER_LINE_NR TEXT, FETCHER_DIR_NR TEXT, FETCHER_STOP_NR TEXT, "
        "SECURED_INTERCHANGE TEXT, PROTECTION_TYPE TEXT)"
    )
    db.execute(
        "CREATE TABLE dino_interchange_validity (VERSION TEXT, CONNECTION_NR TEXT, DAY_ATTRIBUTE_NR TEXT, "
        "VALIDITY_START_TIME TEXT, VALIDITY_END_TIME TEXT, INTERCHANGE_MAXIMUM_DURATION TEXT)"
    )
    for stop in ("A", "B"):
        db.execute("INSERT INTO map_stop_2_stops VALUES ('1', ?, ?)", (stop, f"station:{stop}"))


def add_interchange(db, number="1", secured="1", kind="1", feeder_line="L1", fetcher_line="L2"):
    db.execute(
        "INSERT INTO dino_interchange_definition VALUES ('1', ?, ?, '1', 'A', ?, '1', 'B', ?, ?)",
        (number, feeder_line, fetcher_line, secured, kind),
    )


def add_validity(db, number="1", attribute=None, start=None, end=None, duration=None):
    db.execute(
        "INSERT INTO dino_interchange_validity VALUES ('1', ?, ?, ?, ?, ?)", (number, attribute, start, end, duration)
    )


def add_point(db, stop, area, point, final, version="1"):
    db.execute("INSERT INTO map_stop_point_2_stops VALUES (?, ?, ?, ?, ?)", (version, stop, area, point, final))


def add_footpath(db, origin, destination, time="60", prop=None, version="1"):
    db.execute(
        "INSERT INTO dino_stop_footpath VALUES (?, ?, '1', ?, '1', ?, ?)", (version, origin, destination, time, prop)
    )


def add_trip(db, gtfs_id, line, direction="1", attribute="1", version="1", service="S"):
    db.execute(
        "INSERT INTO map_trip_2_trips VALUES (?, ?, 'V', ?, ?, ?, '0', ?)",
        (version, line, direction, gtfs_id, attribute, gtfs_id),
    )
    db.execute("INSERT INTO gtfs_trips (route_id, service_id, trip_id) VALUES ('R', ?, ?)", (service, gtfs_id))


def add_service(db, service, days=(1, 1, 1, 1, 1, 1, 1), start="20260105", end="20260111", removed=()):
    db.execute("INSERT INTO gtfs_calendar VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", (service, *days, start, end))
    db.executemany(
        "INSERT INTO gtfs_calendar_dates VALUES (?, ?, 2)", [(service, day) for day in removed]
    )


def add_time(db, trip, stop, arrival, departure, sequence=1):
    db.execute(
        "INSERT INTO gtfs_stop_times (trip_id, stop_id, stop_sequence, arrival_time, departure_time) "
        "VALUES (?, ?, ?, ?, ?)", (trip, stop, sequence, arrival, departure),
    )


def add_connection(db, kind, begin="0", end="86400", time="120", orig_line="L1", dest_line="L2"):
    db.execute(
        "INSERT INTO dino_connection VALUES ('1', '1', ?, '1', 'A', '1', ?, ?, '1', ?, '1', 'B', '1', ?, ?, ?, '0', ?)",
        (orig_line, begin, end, dest_line, begin, end, time, kind),
    )


def transfers(db):
    return db.execute(
        "SELECT from_stop_id, to_stop_id, from_trip_id, to_trip_id, transfer_type, min_transfer_time "
        "FROM gtfs_transfers ORDER BY from_stop_id, to_stop_id, from_trip_id"
    ).fetchall()


def test_footpath_expands_to_every_platform_pair():
    with temporary_database() as db:
        create_tables(db)
        add_point(db, "A", "1", "1", "A1")
        add_point(db, "A", "1", "2", "A2")
        add_point(db, "B", "1", "1", "B1")
        add_footpath(db, "A", "B", time="90")

        transform(db)

        assert transfers(db) == [("A1", "B1", None, None, 2, 90), ("A2", "B1", None, None, 2, 90)]


def test_missing_footpath_stops_warning_includes_station_names(caplog):
    with temporary_database() as db:
        create_tables(db)
        db.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT)")
        db.executemany("INSERT INTO dino_stop VALUES ('1', ?, ?)", [("A", "Town"), ("B", "Harbor")])
        add_footpath(db, "A", "B")
        with caplog.at_level(logging.WARNING):
            transform(db)
        assert "stop_footpath.din row 1" in caplog.text
        assert "'Town'" in caplog.text and "'Harbor'" in caplog.text


def test_footpath_without_known_time_is_recommended_and_blocked_is_skipped():
    with temporary_database() as db:
        create_tables(db)
        add_point(db, "A", "1", "1", "A1")
        add_point(db, "B", "1", "1", "B1")
        add_point(db, "C", "1", "1", "C1")
        add_footpath(db, "A", "B", time="-1")
        add_footpath(db, "A", "C", time="30", prop="7")

        transform(db)

        assert transfers(db) == [("A1", "B1", None, None, 0, None)]


def test_footpath_with_unmapped_area_warns_and_is_skipped(caplog):
    with temporary_database() as db:
        create_tables(db)
        add_point(db, "A", "1", "1", "A1")
        add_footpath(db, "A", "X")

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert transfers(db) == []
        assert "stop_footpath.din row 1" in caplog.text


def test_footpath_with_invalid_time_raises():
    with temporary_database() as db:
        create_tables(db)
        add_point(db, "A", "1", "1", "A1")
        add_point(db, "B", "1", "1", "B1")
        add_footpath(db, "A", "B", time="abc")

        with pytest.raises(InputError, match="TRANSFER_TIME"):
            transform(db)


def test_connection_requires_a_common_service_day_of_both_trips():
    with temporary_database() as db:
        create_tables(db)
        add_point(db, "A", "1", "1", "A1")
        add_point(db, "B", "1", "1", "B1")
        add_service(db, "S", days=(1, 0, 0, 0, 0, 0, 0))  # Mondays
        add_service(db, "RESTRICTED", days=(1, 0, 0, 0, 0, 0, 0), removed=("20260105", "20260112"))
        add_service(db, "OTHER", days=(0, 1, 0, 0, 0, 0, 0))  # Tuesdays
        add_trip(db, "T1", "L1")
        add_trip(db, "T2", "L2", service="OTHER")  # earlier, but never on the same day
        add_trip(db, "T3", "L2", service="RESTRICTED")  # same weekday, but the only Monday is removed
        add_trip(db, "T4", "L2")
        add_time(db, "T1", "A1", "08:00:00", "08:00:00")
        add_time(db, "T2", "B1", "08:01:00", "08:01:00")
        add_time(db, "T3", "B1", "08:02:00", "08:02:00")
        add_time(db, "T4", "B1", "08:03:00", "08:03:00")
        add_connection(db, "1")

        transform(db)

        assert transfers(db) == [("A1", "B1", "T1", "T4", 4, None)]


def test_in_seat_connection_requires_the_same_service_id():
    with temporary_database() as db:
        create_tables(db)
        add_point(db, "A", "1", "1", "A1")
        add_point(db, "B", "1", "1", "B1")
        add_service(db, "S")
        add_service(db, "OTHER")
        add_trip(db, "T1", "L1", service="S")
        add_trip(db, "T2", "L2", service="OTHER")
        add_trip(db, "T3", "L2", service="S")
        add_time(db, "T1", "A1", "08:00:00", "08:00:00")
        add_time(db, "T2", "B1", "08:01:00", "08:01:00")
        add_time(db, "T3", "B1", "08:02:00", "08:02:00")
        add_connection(db, "4")

        transform(db)

        assert transfers(db) == [("A1", "B1", "T1", "T3", 4, None)]

        db.execute("DELETE FROM gtfs_transfers")
        db.execute("UPDATE gtfs_trips SET service_id = 'OTHER' WHERE trip_id = 'T3'")
        transform(db)

        assert transfers(db) == []


def test_in_seat_connection_only_uses_last_and_first_stop_of_the_trips():
    with temporary_database() as db:
        create_tables(db)
        add_point(db, "A", "1", "1", "A1")
        add_point(db, "B", "1", "1", "B1")
        add_service(db, "S")
        add_trip(db, "T1", "L1")  # ends at A1
        add_trip(db, "T2", "L1")  # only passes A1
        add_trip(db, "T3", "L2")  # starts at B1
        add_trip(db, "T4", "L2")  # only passes B1
        add_time(db, "T1", "X", "07:50:00", "07:50:00", sequence=1)
        add_time(db, "T1", "A1", "08:00:00", "08:00:00", sequence=2)
        add_time(db, "T2", "A1", "08:01:00", "08:01:00", sequence=1)
        add_time(db, "T2", "Y", "08:02:00", "08:02:00", sequence=2)
        add_time(db, "T3", "B1", "08:03:00", "08:03:00", sequence=1)
        add_time(db, "T3", "Z", "08:10:00", "08:10:00", sequence=2)
        add_time(db, "T4", "Y", "07:55:00", "07:55:00", sequence=1)
        add_time(db, "T4", "B1", "08:04:00", "08:04:00", sequence=2)
        add_connection(db, "1")

        transform(db)
        assert transfers(db) == [("A1", "B1", "T1", "T3", 4, None)]

        db.execute("DELETE FROM gtfs_transfers")
        db.execute("UPDATE dino_connection SET CONNECTION_TYPE = '4'")
        transform(db)
        assert transfers(db) == [("A1", "B1", "T1", "T3", 4, None)]


def test_in_seat_connection_pairs_first_departure_within_waiting_time():
    with temporary_database() as db:
        create_tables(db)
        add_service(db, "S")
        add_point(db, "A", "1", "1", "A1")
        add_point(db, "B", "1", "1", "B1")
        add_trip(db, "T1", "L1")
        add_trip(db, "T2", "L2")
        add_trip(db, "T3", "L2")
        add_time(db, "T1", "A1", "08:00:00", "08:00:00")
        add_time(db, "T2", "B1", "07:59:00", "07:59:00")  # departs before the arrival
        add_time(db, "T3", "B1", "08:10:00", "08:10:00")  # exactly the maximum waiting time
        add_connection(db, "2", time="9999")

        transform(db)

        assert transfers(db) == [("A1", "B1", "T1", "T3", 4, None)]


def test_in_seat_connection_exceeding_waiting_time_is_dropped_silently(caplog):
    with temporary_database() as db:
        create_tables(db)
        add_point(db, "A", "1", "1", "A1")
        add_point(db, "B", "1", "1", "B1")
        add_service(db, "S")
        add_trip(db, "T1", "L1")
        add_trip(db, "T2", "L2")
        add_time(db, "T1", "A1", "08:00:00", "08:00:00")
        add_time(db, "T2", "B1", "08:10:01", "08:10:01")
        add_connection(db, "1")

        with caplog.at_level(logging.WARNING):
            transform(db)
        assert transfers(db) == []
        assert caplog.text == ""

        db.execute("DELETE FROM gtfs_transfers")
        transform(db, {"options": {"max_connection_waiting_time_minutes": 11}})
        assert transfers(db) == [("A1", "B1", "T1", "T2", 4, None)]


def test_invalid_waiting_time_option_raises():
    with temporary_database() as db:
        create_tables(db)
        add_footpath(db, "A", "B")

        with pytest.raises(ConfigurationError, match="max_connection_waiting_time_minutes"):
            transform(db, {"options": {"max_connection_waiting_time_minutes": -1}})


def test_every_connection_type_is_an_in_seat_transfer_within_interval_and_day_attribute():
    with temporary_database() as db:
        create_tables(db)
        add_point(db, "A", "1", "1", "A1")
        add_point(db, "B", "1", "1", "B1")
        add_service(db, "S")
        add_trip(db, "T1", "L1")
        add_trip(db, "T2", "L1")  # arrives outside the interval
        add_trip(db, "T3", "L2")
        add_trip(db, "T4", "L2", attribute="2")  # other day attribute
        add_time(db, "T1", "A1", "08:00:00", "08:00:00")
        add_time(db, "T2", "A1", "20:00:00", "20:00:00")
        add_time(db, "T3", "B1", "08:10:00", "08:10:00")
        add_time(db, "T4", "B1", "08:05:00", "08:05:00")
        add_connection(db, "4", begin="25200", end="32400")

        transform(db)

        assert transfers(db) == [("A1", "B1", "T1", "T3", 4, None)]


def test_connection_without_match_warns(caplog):
    with temporary_database() as db:
        create_tables(db)
        add_point(db, "A", "1", "1", "A1")
        add_point(db, "B", "1", "1", "B1")
        add_connection(db, "1")

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert transfers(db) == []
        assert "no trips found" in caplog.text


def test_disabled_feature_does_nothing_even_without_sources():
    with temporary_database() as db:
        transform(db, {"features": {"transfers": False}})

        assert transfers(db) == []


def test_missing_sources_generate_nothing_and_no_mapping_table_is_created():
    with temporary_database() as db:
        transform(db)

        assert transfers(db) == []
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'map_transfer%'").fetchone()


def interchange_trips(db):
    create_tables(db)
    create_interchange_tables(db)
    # The stops of an interchange are stations; the trips call at their child stops, also on other platforms
    for stop, parent in (("A1", "station:A"), ("A2", "station:A"), ("B1", "station:B"), ("B2", "station:B")):
        db.execute("INSERT INTO gtfs_stops (stop_id, location_type, parent_station) VALUES (?, 0, ?)", (stop, parent))
    add_service(db, "S")
    add_trip(db, "T1", "L1")  # feeder passing through A
    add_trip(db, "T2", "L2")  # fetcher passing through B
    add_time(db, "T1", "A1", "08:00:00", "08:00:00", sequence=1)
    add_time(db, "T1", "X", "08:30:00", "08:30:00", sequence=2)
    add_time(db, "T2", "Y", "07:00:00", "07:00:00", sequence=1)
    add_time(db, "T2", "B1", "08:05:00", "08:05:00", sequence=2)
    add_time(db, "T2", "Z", "08:30:00", "08:30:00", sequence=3)


def test_interchange_stations_resolve_to_all_child_stops_independent_of_the_stop_point_mapping():
    with temporary_database() as db:
        interchange_trips(db)
        db.execute("UPDATE gtfs_stop_times SET stop_id = 'A2' WHERE stop_id = 'A1'")
        db.execute("UPDATE gtfs_stop_times SET stop_id = 'B2' WHERE stop_id = 'B1'")
        add_interchange(db)

        transform(db)

        assert transfers(db) == [("station:A", "station:B", "T1", "T2", 1, None)]


def test_secured_interchange_is_a_timed_transfer_between_stations_at_any_stop_of_the_trips():
    with temporary_database() as db:
        interchange_trips(db)
        add_interchange(db)

        transform(db)

        assert transfers(db) == [("station:A", "station:B", "T1", "T2", 1, None)]


def test_final_log_states_the_number_of_transfers_by_type(caplog):
    with temporary_database() as db:
        interchange_trips(db)
        add_interchange(db)

        with caplog.at_level(logging.INFO):
            transform(db)

        assert "into 1 GTFS transfers: 1 interchanges, 0 stop transfers and 0 in-seat transfers" in caplog.text


def test_interchange_that_is_not_secured_is_a_recommended_transfer():
    with temporary_database() as db:
        interchange_trips(db)
        add_interchange(db, secured="0")

        transform(db)

        assert transfers(db) == [("station:A", "station:B", "T1", "T2", 0, None)]


def test_secured_interchange_takes_precedence_over_the_same_unsecured_interchange():
    with temporary_database() as db:
        interchange_trips(db)
        add_interchange(db, number="1", secured="0")
        add_interchange(db, number="2", secured="1")

        transform(db)

        assert transfers(db) == [("station:A", "station:B", "T1", "T2", 1, None)]


def test_option_is_the_fallback_for_the_maximum_duration_of_an_interchange():
    with temporary_database() as db:
        interchange_trips(db)
        add_interchange(db, number="1", kind="2")
        add_validity(db, number="1", duration="")

        transform(db, {"options": {"max_connection_waiting_time_minutes": 4}})
        assert transfers(db) == []

        transform(db, {"options": {"max_connection_waiting_time_minutes": 5}})
        assert transfers(db) == [("station:A", "station:B", "T1", "T2", 1, None)]


def test_validity_day_attribute_matches_trips_running_on_any_of_its_days():
    with temporary_database() as db:
        interchange_trips(db)
        db.execute("CREATE TABLE dino_day_type_calendar (VERSION TEXT, DAY TEXT, DAY_TYPE_NR TEXT)")
        db.execute("CREATE TABLE dino_day_type_2_day_attribute (VERSION TEXT, DAY_TYPE_NR TEXT, DAY_ATTRIBUTE_NR TEXT)")
        # Attribute 4 ("daily") covers the Monday of attribute 1 ("Monday to Friday") and a Saturday
        db.executemany("INSERT INTO dino_day_type_calendar VALUES ('1', ?, ?)", [("20260105", "10"), ("20260110", "11")])
        db.executemany(
            "INSERT INTO dino_day_type_2_day_attribute VALUES ('1', ?, ?)",
            [("10", "1"), ("10", "4"), ("11", "4"), ("11", "2")],
        )
        add_interchange(db)
        add_validity(db, attribute="4")

        transform(db)
        assert transfers(db) == [("station:A", "station:B", "T1", "T2", 1, None)]

        # Attribute 3 has days, but none on which the trips run
        db.execute("DELETE FROM gtfs_transfers")
        db.execute("INSERT INTO dino_day_type_calendar VALUES ('1', '20260301', '12')")
        db.execute("INSERT INTO dino_day_type_2_day_attribute VALUES ('1', '12', '3')")
        db.execute("UPDATE dino_interchange_validity SET DAY_ATTRIBUTE_NR = '3'")
        transform(db)
        assert transfers(db) == []


def test_interchange_validity_restricts_day_attribute_time_window_and_duration():
    with temporary_database() as db:
        interchange_trips(db)
        add_interchange(db)
        add_validity(db, attribute="2")  # no trips with this day attribute
        add_validity(db, attribute="1", start="28800", end="29100", duration="299")  # fetcher departs after 300 s

        transform(db)
        assert transfers(db) == []

        db.execute("UPDATE dino_interchange_validity SET INTERCHANGE_MAXIMUM_DURATION = '300'")
        transform(db)
        assert transfers(db) == [("station:A", "station:B", "T1", "T2", 1, None)]

        db.execute("DELETE FROM gtfs_transfers")
        db.execute("UPDATE dino_interchange_validity SET VALIDITY_END_TIME = '29099'")
        transform(db)
        assert transfers(db) == []


def test_interchange_requires_a_common_service_day_and_warns_without_trips(caplog):
    with temporary_database() as db:
        interchange_trips(db)
        add_service(db, "OTHER", days=(0, 1, 0, 0, 0, 0, 0))
        db.execute("UPDATE gtfs_trips SET service_id = 'OTHER' WHERE trip_id = 'T2'")
        add_service(db, "MONDAY", days=(1, 0, 0, 0, 0, 0, 0))
        db.execute("UPDATE gtfs_trips SET service_id = 'MONDAY' WHERE trip_id = 'T1'")
        add_interchange(db)
        add_interchange(db, number="2", feeder_line="L9")

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert transfers(db) == []
        assert "interchange_definition.din row 2: no trips found" in caplog.text
        assert "interchange_definition.din row 1" not in caplog.text
