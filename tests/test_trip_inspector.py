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


def test_missing_direction_uses_required_field_message() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_trip (LINE_DIR_NR TEXT, DEPARTURE_TIME TEXT)")
        database.execute("INSERT INTO dino_trip VALUES ('', '100')")
        result = TripInspector().inspect(database, {})

    assert [finding.message for finding in result.errors] == ["trip.din row 1: LINE_DIR_NR is required"]
