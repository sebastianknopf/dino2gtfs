import sqlite3

from dino2gtfs.inspectors.trip import TripInspector


def test_reports_invalid_direction_and_departure() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute(
            "CREATE TABLE dino_trip "
            "(TRIP_ID TEXT, LINE_DIR_NR TEXT, DEPARTURE_TIME TEXT)"
        )
        database.execute("INSERT INTO dino_trip VALUES ('T1', '3', '')")
        result = TripInspector().inspect(database, {})

    assert len(result.errors) == 2
    assert any("invalid LINE_DIR_NR" in finding.message for finding in result.errors)
    assert any("DEPARTURE_TIME is required" in finding.message for finding in result.errors)
