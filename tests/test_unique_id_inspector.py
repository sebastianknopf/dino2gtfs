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
    assert not result.errors
    assert len(result.warnings) == 1
    assert "both a station" in result.warnings[0].message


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
    assert not result.errors
    assert len(result.warnings) == 1
    assert "station (stop.din row 1 'Central') and a platform (stop_point.din row 1 'Central')" in result.warnings[0].message


def test_routes_with_same_global_id_warn_only_when_names_differ() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_line (BRANCH_NR TEXT, LINE_NR TEXT, LINE_NAME TEXT, GLOBAL_ID TEXT)")
        database.executemany("INSERT INTO dino_line VALUES (?, ?, ?, ?)", [
            ("1", "1", "Blue", "G"), ("2", "2", "Blue", "G"),
            ("1", "3", "Red", "G"), ("1", "4", "Green", "G"),
            ("1", "5", "Other", " G "),
        ])
        result = UniqueIdInspector().inspect(database, {"ids": {"routes": {"mode": "global"}}})
    assert not result.errors
    assert [finding.message for finding in result.warnings] == [
        "line.din row 3: LINE_NAME 'Red' differs from 'Blue' in line.din row 2 "
        "for GLOBAL_ID 'G'; using the last line.din entry",
        "line.din row 4: LINE_NAME 'Green' differs from 'Red' in line.din row 3 "
        "for GLOBAL_ID 'G'; using the last line.din entry",
    ]


def test_segment_minus_one_stop_points_warn_about_global_id_collisions() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_stop (STOP_NR TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop VALUES ('10', 'S')")
        database.execute("CREATE TABLE dino_stop_point (STOP_NR TEXT, SEGMENT_ID TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop_point VALUES ('10', '-1', 'S')")
        result = UniqueIdInspector().inspect(database, {"ids": {"stops": {"mode": "global"}}})
    assert not result.errors
    assert len(result.warnings) == 1


def test_stop_global_id_comparison_preserves_whitespace() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_stop (STOP_NR TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop VALUES ('10', ' S ')")
        database.execute("CREATE TABLE dino_stop_point (STOP_NR TEXT, GLOBAL_ID TEXT)")
        database.execute("INSERT INTO dino_stop_point VALUES ('10', 'S')")
        result = UniqueIdInspector().inspect(database, {"ids": {"stops": {"mode": "global"}}})
    assert not result.warnings
