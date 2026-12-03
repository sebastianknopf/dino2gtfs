import sqlite3

from dino2gtfs.inspectors.notice import NoticeInspector


def test_reports_missing_and_overlong_notice_text() -> None:
    with sqlite3.connect(":memory:") as database:
        database.execute(
            "CREATE TABLE dino_notice (VERSION TEXT, NOTICE TEXT, NOTICE_TEXT TEXT)"
        )
        database.executemany(
            "INSERT INTO dino_notice VALUES (?, ?, ?)",
            [("1", "N1", ""), ("1", "N2", "x" * 251)],
        )
        result = NoticeInspector().inspect(database, {})

    assert len(result.warnings) == 2
    assert any("has no text" in finding.message for finding in result.warnings)
    assert any("truncated to 250" in finding.message for finding in result.warnings)
