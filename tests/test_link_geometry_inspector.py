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
