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
            "(STOP_NR TEXT, STOP_AREA_NR TEXT, STOPPING_POINT_NR TEXT, STOPPING_POINT_SHORTNAME TEXT, GLOBAL_ID TEXT)"
        )
        database.execute("INSERT INTO dino_stop_point VALUES ('10', '2', '3', 'Bay 1', '')")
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
