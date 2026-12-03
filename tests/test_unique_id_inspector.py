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
    assert "GLOBAL_ID 'G1' is repeated" in result.errors[0].message
