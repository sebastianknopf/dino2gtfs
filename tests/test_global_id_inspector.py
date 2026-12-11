import sqlite3

from dino2gtfs.inspectors.global_id import GlobalIdInspector


def test_reports_every_missing_route_id() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_line (VERSION TEXT, LINE_NR TEXT, GLOBAL_ID TEXT)")
        database.executemany(
            "INSERT INTO dino_line VALUES (?, ?, ?)",
            [("1", "42", ""), ("1", "43", None), ("1", "44", "G")],
        )
        result = GlobalIdInspector().inspect(
            database, {"ids": {"routes": {"mode": "global"}}}
        )
    assert len(result.errors) == 2
    assert all("GLOBAL_ID is required" in finding.message for finding in result.errors)


def test_reports_missing_trip_ids() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_trip (TRIP_ID TEXT, GLOBAL_ID TEXT)")
        database.executemany(
            "INSERT INTO dino_trip VALUES (?, ?)",
            [("T1", ""), ("T2", "G2"), ("T3", None)],
        )
        result = GlobalIdInspector().inspect(
            database, {"ids": {"trips": {"mode": "global"}}}
        )
    assert len(result.errors) == 2
    assert all("trip.din row" in finding.message for finding in result.errors)


def test_missing_global_ids_identify_source_objects() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_line (LINE_NR TEXT, LINE_NAME TEXT, GLOBAL_ID TEXT)")
        database.executemany("INSERT INTO dino_line VALUES (?, ?, ?)", [
            ("42", "Blue", ""), ("43", "", ""),
        ])
        database.execute("CREATE TABLE dino_stop (STOP_NR TEXT, STOP_NAME TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop VALUES ('10', 'Central', '')")
        database.execute("CREATE TABLE dino_stop_point "
            "(VERSION TEXT, STOP_NR TEXT, STOP_AREA_NR TEXT, STOPPING_POINT_NR TEXT, STOPPING_POINT_SHORTNAME TEXT, GLOBAL_ID TEXT)"
        )
        database.execute("INSERT INTO dino_stop_point VALUES ('1', '10', '2', '3', 'Bay 1', '')")
        database.execute("CREATE TABLE dino_route (VERSION TEXT, STOP_NR TEXT, STOPPING_POINT_NR TEXT)")
        database.execute("INSERT INTO dino_route VALUES ('1', '10', '3')")
        result = GlobalIdInspector().inspect(
            database, {"ids": {"routes": {"mode": "global"}, "stops": {"mode": "global"}}}
        )
    messages = [finding.message for finding in result.errors]
    assert "line.din row 1: GLOBAL_ID is required (route 'Blue')" in messages
    assert "line.din row 2: GLOBAL_ID is required (route '43')" in messages
    assert "stop.din row 1: GLOBAL_ID is required (station 'Central')" in messages
    assert (
        "stop_point.din row 1: GLOBAL_ID is required "
        "(platform 'Bay 1' of station 'Central', STOP_AREA_NR '2', STOPPING_POINT_NR '3')"
    ) in messages


def test_unused_stop_points_without_global_ids_produce_warnings() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop VALUES ('1', '10', 'Central', 'S')")
        database.execute(
            "CREATE TABLE dino_stop_point "
            "(VERSION TEXT, STOP_NR TEXT, STOP_AREA_NR TEXT, STOPPING_POINT_NR TEXT, SEGMENT_ID TEXT, GLOBAL_ID TEXT)"
        )
        database.executemany("INSERT INTO dino_stop_point VALUES (?, ?, ?, ?, ?, ?)", [
            ("1", "10", "1", "1", "-1", ""), ("1", "10", "1", "2", "0", None),
            ("1", "10", "2", "3", "-1", ""), ("1", "10", "1", "4", "-1", "P"),
        ])
        database.execute("CREATE TABLE dino_route (VERSION TEXT, STOP_NR TEXT, STOPPING_POINT_NR TEXT)")
        database.execute("INSERT INTO dino_route VALUES ('1', '10', '3')")
        result = GlobalIdInspector().inspect(database, {"ids": {"stops": {"mode": "global"}}})
    assert len(result.errors) == 1
    assert "stop_point.din row 3" in result.errors[0].message
    assert len(result.warnings) == 2
    assert result.warnings[0].message == (
        "stop_point.din row 1: GLOBAL_ID is missing; stop point is not referenced in route.din and will be ignored "
        "(platform '1' of station 'Central', STOP_AREA_NR '1', STOPPING_POINT_NR '1')"
    )


def test_missing_global_id_column_checks_each_stop_point_reference() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop VALUES ('1', '10', 'S')")
        database.execute(
            "CREATE TABLE dino_stop_point (VERSION TEXT, STOP_NR TEXT, STOP_AREA_NR TEXT, STOPPING_POINT_NR TEXT)"
        )
        database.executemany("INSERT INTO dino_stop_point VALUES (?, ?, ?, ?)", [
            ("1", "10", "1", "1"), ("1", "10", "1", "2"),
        ])
        database.execute("CREATE TABLE dino_route (VERSION TEXT, STOP_NR TEXT, STOPPING_POINT_NR TEXT)")
        database.execute("INSERT INTO dino_route VALUES ('1', '10', '2')")
        result = GlobalIdInspector().inspect(database, {"ids": {"stops": {"mode": "global"}}})
    assert len(result.warnings) == 1 and "row 1" in result.warnings[0].message
    assert len(result.errors) == 1 and "row 2" in result.errors[0].message


def test_missing_route_data_does_not_make_stop_points_unused() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop VALUES ('1', '10', 'S')")
        database.execute(
            "CREATE TABLE dino_stop_point "
            "(VERSION TEXT, STOP_NR TEXT, STOP_AREA_NR TEXT, STOPPING_POINT_NR TEXT, GLOBAL_ID TEXT)"
        )
        database.execute("INSERT INTO dino_stop_point VALUES ('1', '10', '1', '1', '')")
        result = GlobalIdInspector().inspect(database, {"ids": {"stops": {"mode": "global"}}})
    assert not result.warnings
    assert [finding.message for finding in result.errors] == ["route.din: missing DINO source file"]
