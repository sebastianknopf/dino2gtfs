import logging

import pytest

from dino2gtfs.domain.errors import CollisionError, ConfigurationError, InputError
from dino2gtfs.infrastructure.sqlite import temporary_database
from dino2gtfs.inspectors.notice import NoticeInspector
from dino2gtfs.transformers.notices import NoticesTransformer

SETTINGS = {
    "features": {"notices": True},
    "ids": {
        "notices": {"mode": "template", "template": "notice:{gtfs.canonical}"},
        "trip_segments": {"mode": "template", "template": "segment:{gtfs.canonical}"},
    },
}


def transform(db, settings=SETTINGS):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'map_trip_2_trips'").fetchone():
        create_trip_mapping(db)

    transformer = NoticesTransformer()
    transformer.initialize(db, settings)
    transformer.transform(db, settings)


def create_notices(db, *rows):
    db.execute("CREATE TABLE dino_notice (VERSION TEXT, LINE_NR TEXT, NOTICE TEXT, NOTICE_TEXT TEXT)")
    db.executemany("INSERT INTO dino_notice VALUES (?, ?, ?, ?)", rows)


def create_trip_mapping(db, *rows):
    # (VERSION, LINE_NR, STR_LINE_VAR, LINE_DIR_NR, TRIP_ID, DAY_ATTRIBUTE_NR, RESTRICTION, gtfs_id)
    db.execute(
        "CREATE TABLE map_trip_2_trips (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, "
        "TRIP_ID TEXT, DAY_ATTRIBUTE_NR TEXT, RESTRICTION TEXT, gtfs_id TEXT)"
    )
    db.executemany("INSERT INTO map_trip_2_trips VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)


def create_trips(db, *rows):
    # (TRIP_ID, DAY_ATTRIBUTE_NR, NOTICE, NOTICE_2)
    db.execute(
        "CREATE TABLE dino_trip (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, TRIP_ID TEXT, "
        "DAY_ATTRIBUTE_NR TEXT, RESTRICTION TEXT, NOTICE TEXT, NOTICE_2 TEXT)"
    )
    db.executemany("INSERT INTO dino_trip VALUES ('57', '1', '1', '1', ?, ?, NULL, ?, ?)", rows)


def create_route(db, *types):
    db.execute(
        "CREATE TABLE dino_route (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, "
        "LINE_CONSEC_NR TEXT, STOPPING_POINT_TYPE TEXT)"
    )
    db.executemany(
        "INSERT INTO dino_route VALUES ('57', '1', '1', '1', ?, ?)",
        [(str(number), stop_type) for number, stop_type in enumerate(types, 1)],
    )


def create_notice_strings(db, *rows):
    # (TRIP_ID, LINE_CONSEC_NR, HINW_STR_CODE)
    db.execute(
        "CREATE TABLE dino_notice_str (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, "
        "TRIP_ID TEXT, LINE_CONSEC_NR TEXT, HINW_STR_CODE TEXT)"
    )
    db.executemany("INSERT INTO dino_notice_str VALUES ('57', '1', '1', '1', ?, ?, ?)", rows)


def notices(db):
    return db.execute("SELECT notice_id, display_text FROM gtfs_notices ORDER BY notice_id").fetchall()


def assignments(db):
    return sorted(db.execute("SELECT notice_id, table_name, record_id FROM gtfs_notice_assignments").fetchall())


def test_notice_is_identified_by_version_line_and_notice_and_mapped():
    with temporary_database() as db:
        create_notices(db, ("57", None, "AR", "Anruf"), ("58", "123", "AR", "Anruf 2"))

        transform(db)

        assert notices(db) == [("notice:57::AR", "Anruf"), ("notice:58:123:AR", "Anruf 2")]
        assert db.execute(
            "SELECT VERSION, LINE_NR, NOTICE, gtfs_id FROM map_notices_2_notices ORDER BY VERSION"
        ).fetchall() == [("57", "", "AR", "notice:57::AR"), ("58", "123", "AR", "notice:58:123:AR")]


@pytest.mark.parametrize("features", [{"notices": False}, {}, None])
def test_nothing_is_done_unless_the_feature_is_enabled(features):
    with temporary_database() as db:
        transform(db, {**SETTINGS, "features": features})

        assert notices(db) == []
        assert db.execute("SELECT count(*) FROM map_notices_2_notices").fetchone() == (0,)


def test_display_text_is_truncated_to_250_characters(caplog):
    with temporary_database() as db:
        create_notices(db, ("57", None, "A", "ä" * 300))

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert notices(db) == [("notice:57::A", "ä" * 250)]
        assert "notice.din row 1" in caplog.text


def test_exact_duplicate_notice_is_written_once_and_a_different_text_warns(caplog):
    with temporary_database() as db:
        create_notices(db, ("57", "1", "G3", "First"), ("57", "1", "G3", "Other"), ("57", "1", "G3", "First"))

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert notices(db) == [("notice:57:1:G3", "First")]
        assert "notice.din row 2" in caplog.text
        assert "notice.din row 3" not in caplog.text


def test_notice_without_text_is_skipped_with_a_warning(caplog):
    with temporary_database() as db:
        create_notices(db, ("57", None, "A", " "), ("57", None, "B", "Text"))

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert notices(db) == [("notice:57::B", "Text")]
        assert "notice.din row 1" in caplog.text


def test_notice_default_uses_last_related_trip_when_source_text_missing():
    with temporary_database() as db:
        create_notices(db, ("57", "1", "A", ""))
        create_trips(db, ("T1", "D1", "A", None), ("T2", "D1", "A", None))
        settings = {**SETTINGS, "defaults": {"notices": {"display_text": "Trip {trip.TRIP_ID}"}}}
        transform(db, settings)
        assert notices(db) == [("notice:57:1:A", "Trip T2")]


def test_notice_override_cannot_clear_required_text():
    with temporary_database() as db:
        create_notices(db, ("57", "1", "A", "Text"))
        with pytest.raises(InputError, match="blank required value"):
            transform(db, {**SETTINGS, "overrides": {"notices": {"display_text": None}}})


def test_notice_warnings_match_inspection(caplog: pytest.LogCaptureFixture) -> None:
    with temporary_database() as db:
        create_notices(db, ("57", None, "A", ""), ("57", "12", "B", "x" * 251))
        findings = NoticeInspector().inspect(db, {}).warnings
        with caplog.at_level(logging.WARNING):
            transform(db)

        assert [finding.message for finding in findings] == [
            record.getMessage() for record in caplog.records if record.name == "dino2gtfs.transformers.notices"
        ]


def test_existing_notice_id_collides():
    with temporary_database() as db:
        create_notices(db, ("57", None, "A", "Text"))
        db.execute("INSERT INTO gtfs_notices VALUES ('notice:57::A', 'Existing')")

        with pytest.raises(CollisionError):
            transform(db)


def test_template_mode_is_required():
    with temporary_database() as db:
        create_notices(db, ("57", None, "A", "Text"))
        settings = {**SETTINGS, "ids": {**SETTINGS["ids"], "notices": {"mode": "global"}}}

        with pytest.raises(ConfigurationError, match="ids.notices.mode"):
            transform(db, settings)


def test_trip_notices_are_assigned_to_every_gtfs_trip_of_the_dino_trip():
    with temporary_database() as db:
        create_notices(db, ("57", "1", "A", "Line"), ("57", None, "B", "All"), ("57", None, "C", "Other"))
        create_trips(db, ("10", "1", "A", "B"), ("10", "2", None, "C"), ("11", "1", "X", None))
        create_trip_mapping(
            db, ("57", "1", "1", "1", "10", "1", None, "t10a"), ("57", "1", "1", "1", "10", "2", None, "t10b"),
            ("57", "1", "1", "1", "11", "1", None, "t11"),
        )

        transform(db)

        assert assignments(db) == [
            ("notice:57:1:A", "trips", "t10a"), ("notice:57::B", "trips", "t10a"), ("notice:57::C", "trips", "t10b"),
        ]


def test_unknown_trip_notice_is_skipped_with_a_warning(caplog):
    with temporary_database() as db:
        create_notices(db, ("57", None, "B", "All"))
        create_trips(db, ("10", "1", "UNKNOWN", None))
        create_trip_mapping(db, ("57", "1", "1", "1", "10", "1", None, "t10"))

        with caplog.at_level(logging.WARNING):
            transform(db)

        assert assignments(db) == []
        assert "UNKNOWN" in caplog.text


def test_notice_strings_become_trip_segments_per_run_of_consecutive_stops():
    with temporary_database() as db:
        # Stop 3 is omitted in GTFS, so the stops 4 to 7 are the sequences 3 to 6; omitted stops are ignored
        create_notices(db, ("57", "1", "A", "Line"), ("57", None, "B", "All"))
        create_route(db, "0", "0", "-1", "0", "0", "0", "0")
        create_notice_strings(
            db, ("10", "2", "A"), ("10", "1", "A"), ("10", "5", "A"), ("10", "6", "A"), ("10", "7", "B"),
            ("10", "3", "B"),
        )
        create_trip_mapping(
            db, ("57", "1", "1", "1", "10", "1", None, "t1"), ("57", "1", "1", "1", "10", "2", None, "t2"),
        )

        transform(db)

        assert db.execute(
            "SELECT trip_segment_id, trip_id, from_stop_sequence, to_stop_sequence FROM gtfs_trip_segments "
            "ORDER BY 1"
        ).fetchall() == [
            ("segment:t1:1:2", "t1", 1, 2), ("segment:t1:4:5", "t1", 4, 5), ("segment:t1:6:6", "t1", 6, 6),
            ("segment:t2:1:2", "t2", 1, 2), ("segment:t2:4:5", "t2", 4, 5), ("segment:t2:6:6", "t2", 6, 6),
        ]
        assert assignments(db) == [
            ("notice:57:1:A", "trip_segments", "segment:t1:1:2"),
            ("notice:57:1:A", "trip_segments", "segment:t1:4:5"),
            ("notice:57:1:A", "trip_segments", "segment:t2:1:2"),
            ("notice:57:1:A", "trip_segments", "segment:t2:4:5"),
            ("notice:57::B", "trip_segments", "segment:t1:6:6"),
            ("notice:57::B", "trip_segments", "segment:t2:6:6"),
        ]
