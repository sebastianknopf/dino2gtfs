import sqlite3

from dino2gtfs.inspectors.stop import StopInspector


def test_reports_missing_parent_station() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute(
            "CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, "
            "STOP_POS_X TEXT, STOP_POS_Y TEXT)"
        )
        database.execute("INSERT INTO dino_stop VALUES ('1', '10', '1', '2')")
        database.execute(
            "CREATE TABLE dino_stop_point (VERSION TEXT, STOP_NR TEXT, "
            "STOPPING_POINT_POS_X TEXT, STOPPING_POINT_POS_Y TEXT)"
        )
        database.execute("INSERT INTO dino_stop_point VALUES ('1', '99', '1', '2')")
        result = StopInspector().inspect(database, {})

    assert any("parent station" in finding.message for finding in result.errors)


def test_reports_missing_coordinates() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute(
            "CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, "
            "STOP_POS_X TEXT, STOP_POS_Y TEXT)"
        )
        database.execute("INSERT INTO dino_stop VALUES ('1', '10', '', '')")
        result = StopInspector().inspect(database, {})

    assert any("missing coordinates" in finding.message for finding in result.warnings)


def test_missing_coordinates_report_station_names_and_unknown_values() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute(
            "CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT, STOP_POS_X TEXT, STOP_POS_Y TEXT)"
        )
        database.executemany("INSERT INTO dino_stop VALUES (?, ?, ?, ?, ?)", [
            ("1", "10", "Central", "-1.0", "52"),
            ("1", "20", "", "", ""),
        ])
        database.execute(
            "CREATE TABLE dino_stop_point (VERSION TEXT, STOP_NR TEXT, STOPPING_POINT_POS_X TEXT, "
            "STOPPING_POINT_POS_Y TEXT)"
        )
        database.execute("INSERT INTO dino_stop_point VALUES ('1', '10', '', '')")
        result = StopInspector().inspect(database, {})

    messages = [finding.message for finding in result.warnings]
    assert "stop.din row 1: missing coordinates; 0,0 may be used for missing values (stop 'Central')" in messages
    assert "stop.din row 2: missing coordinates; 0,0 may be used for missing values (stop '20')" in messages
    assert ("stop_point.din row 1: missing coordinates; stop area or station coordinates may be used "
            "(stop 'Central')") in messages


def test_unused_stop_point_without_global_id_has_no_reference_or_coordinate_findings() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_stop (STOP_NR TEXT, STOP_POS_X TEXT, STOP_POS_Y TEXT)")
        database.execute("INSERT INTO dino_stop VALUES ('10', '1', '2')")
        database.execute("CREATE TABLE dino_stop_point (VERSION TEXT, STOP_NR TEXT, STOPPING_POINT_NR TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop_point VALUES ('1', '99', '1', '')")
        database.execute("CREATE TABLE dino_route (VERSION TEXT, STOP_NR TEXT, STOPPING_POINT_NR TEXT)")
        result = StopInspector().inspect(database, {"ids": {"stops": {"mode": "global"}}})
    assert not result.errors
    assert not result.warnings
