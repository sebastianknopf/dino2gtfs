import sqlite3

from dino2gtfs.inspectors.unique_id import UniqueIdInspector


def test_reports_station_platform_global_id_conflict() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_stop (STOP_NR TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop VALUES ('10', 'S1')")
        database.execute("CREATE TABLE dino_stop_point (STOP_ID TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop_point VALUES ('20', 'S1')")
        result = UniqueIdInspector().inspect(
            database, {"ids": {"stops": {"mode": "global"}}}
        )
    assert len(result.errors) == 1
    assert "both a station" in result.errors[0].message


def test_reports_duplicate_trip_global_ids() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_trip (TRIP_ID TEXT, GLOBAL_ID TEXT)")
        database.executemany(
            "INSERT INTO dino_trip VALUES (?, ?)",
            [("T1", "G1"), ("T2", "G1")],
        )
        result = UniqueIdInspector().inspect(
            database, {"ids": {"trips": {"mode": "global"}}}
        )
    assert len(result.errors) == 1
    assert "trip.din row 2: global_id 'G1' is repeated" in result.errors[0].message


def test_station_platform_conflict_uses_station_name_for_blank_platform_name() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop VALUES ('1', '10', 'Central', 'S1')")
        database.execute(
            "CREATE TABLE dino_stop_point "
            "(VERSION TEXT, STOP_NR TEXT, STOPPING_POINT_SHORTNAME TEXT, GLOBAL_ID TEXT)"
        )
        database.execute("INSERT INTO dino_stop_point VALUES ('1', '10', '  ', 'S1')")
        result = UniqueIdInspector().inspect(database, {"ids": {"stops": {"mode": "global"}}})
    assert len(result.errors) == 1
    assert "station (stop.din row 1 'Central') and a platform (stop_point.din row 1 'Central')" in result.errors[0].message


def test_conflicting_routes_report_both_names_and_context() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_line (BRANCH_NR TEXT, LINE_NR TEXT, LINE_NAME TEXT, GLOBAL_ID TEXT)")
        database.executemany("INSERT INTO dino_line VALUES (?, ?, ?, ?)", [
            ("1", "1", "Blue", "G"), ("1", "2", "Red", "G"),
        ])
        result = UniqueIdInspector().inspect(database, {"ids": {"routes": {"mode": "global"}}})
    assert len(result.errors) == 1
    assert "line.din row 2: global_id 'G'" in result.errors[0].message
    assert "'Blue'" in result.errors[0].message and "'Red'" in result.errors[0].message
