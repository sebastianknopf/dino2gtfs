import sqlite3

from dino2gtfs.inspectors.route import RouteInspector


def test_reports_missing_operator_and_route_name() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute(
            "CREATE TABLE dino_line (VERSION TEXT, LINE_NR TEXT, OP_CODE TEXT, LINE_NAME TEXT)"
        )
        database.execute("INSERT INTO dino_line VALUES ('1', '42', '', '')")
        result = RouteInspector().inspect(database, {})

    assert len(result.warnings) == 1
    assert "OP_CODE for route '42' is missing" in result.warnings[0].message
    assert len(result.errors) == 1
    assert "LINE_NAME is required" in result.errors[0].message
