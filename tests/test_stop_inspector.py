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
