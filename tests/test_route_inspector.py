import sqlite3

import pytest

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


@pytest.mark.parametrize("section", ["defaults", "overrides"])
@pytest.mark.parametrize("line_name", [None, "", "   "])
def test_missing_source_name_is_reported_despite_configured_mapping(section, line_name):
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_line (LINE_NR TEXT, OP_CODE TEXT, LINE_NAME TEXT)")
        database.execute("INSERT INTO dino_line VALUES ('42', 'A', ?)", (line_name,))
        settings = {section: {"routes": {"route_short_name": "{operator.OP_LONG_NAME}"}}}
        result = RouteInspector().inspect(database, settings)

    assert [finding.message for finding in result.errors] == ["line.din row 1: LINE_NAME is required (route '42')"]


def test_present_source_name_is_not_affected_by_override():
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_line (LINE_NR TEXT, OP_CODE TEXT, LINE_NAME TEXT)")
        database.execute("INSERT INTO dino_line VALUES ('42', 'A', 'Source name')")
        result = RouteInspector().inspect(database, {"overrides": {"routes": {"route_short_name": None}}})

    assert result.errors == ()
