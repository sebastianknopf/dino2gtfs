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
