import sqlite3

from dino2gtfs.inspectors.link_geometry import LinkGeometryInspector


def test_reports_links_without_intermediate_points() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_link (VERSION TEXT, LINK_ID TEXT)")
        database.execute("INSERT INTO dino_link VALUES ('1', 'L1')")
        database.execute(
            "CREATE TABLE dino_link_geometry "
            "(VERSION TEXT, LINK_ID TEXT, LINK_CONSEC_PT_NR TEXT, LINK_PT_X TEXT, LINK_PT_Y TEXT)"
        )
        result = LinkGeometryInspector().inspect(database, {})

    assert len(result.warnings) == 1
    assert "no intermediate geometry" in result.warnings[0].message


def test_missing_geometry_reports_named_endpoints_even_without_geometry_file() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT)")
        database.execute("INSERT INTO dino_stop VALUES ('1', '10', 'Central')")
        database.execute(
            "CREATE TABLE dino_link (VERSION TEXT, LINK_ID TEXT, ORIG_STOP_NR TEXT, DEST_STOP_NR TEXT)"
        )
        database.execute("INSERT INTO dino_link VALUES ('1', 'L1', '10', '20')")
        result = LinkGeometryInspector().inspect(database, {})

    messages = [finding.message for finding in result.warnings]
    assert messages == [
        "link_geometry.din: missing DINO source file; a straight line may be used for links",
        "link.din row 1: no link geometry between stopping points 'Central' (10) and '20' (20); "
        "a straight line may be used (LINK_ID 'L1')",
    ]


def test_missing_link_columns_have_file_context() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute("CREATE TABLE dino_link (LINK_ID TEXT)")
        result = LinkGeometryInspector().inspect(database, {})
    assert [finding.message for finding in result.errors] == ["link.din: missing required columns: VERSION"]
