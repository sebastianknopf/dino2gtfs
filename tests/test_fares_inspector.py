import sqlite3

import pytest

from dino2gtfs.domain.errors import ConfigurationError
from dino2gtfs.inspectors.fares import FaresInspector
from dino2gtfs.inspectors.trip import TripInspector
from dino2gtfs.profiles.dino212_default.profile import Dino212Profile


FARES = {"features": {"fares": True}, "options": {"extract_fares_v1": True}}
TICKETING = {"features": {"fares": True}, "options": {"extract_ticketing_deep_links": True}}
WEB = "GtfsWebTicketingLinkUrl"
ANDROID = "GtfsAndroidTicketingIntentUri"
IOS = "GtfsIosTicketingUniversalLinkUrl"


def create_ticketing_sources(db):
    db.execute("CREATE TABLE dino_line (VERSION TEXT, LINE_NR TEXT, LINE_NAME TEXT, STR_LINE_VAR TEXT)")
    db.executemany("INSERT INTO dino_line VALUES (?, ?, ?, ?)", [
        ("1", "1", "Complete", "a"), ("1", "2", "Partial", "a"),
        ("1", "3", "Missing", "a"), ("2", "1", "Other version", "a"),
        ("1", "2", "Partial variant", "b"),
    ])
    db.execute("CREATE TABLE dino_line_attribute (VERSION TEXT, LINE_NR TEXT, ATT_SHORT_NAME TEXT, ATT_VALUE TEXT)")


def test_fares_inspector_follows_trip_inspector():
    inspectors = Dino212Profile.inspectors
    assert inspectors[inspectors.index(TripInspector) + 1] is FaresInspector


@pytest.mark.parametrize("option", ["extract_fares_v1", "extract_fares_v2"])
def test_warns_only_stops_without_any_fare_zone(option):
    with sqlite3.connect(":memory:") as db:
        db.execute(
            "CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT, FARE_ZONE1_NR TEXT, "
            "FARE_ZONE2_NR TEXT, FARE_ZONE3_NR TEXT, FARE_ZONE4_NR TEXT, FARE_ZONE5_NR TEXT, FARE_ZONE6_NR TEXT)"
        )
        db.executemany("INSERT INTO dino_stop VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            ("1", "1", "Empty", None, "  ", "", None, None, None),
            ("1", "2", "First", "10", None, None, None, None, None),
            ("2", "3", "Sixth", None, None, None, None, None, "20"),
            ("2", "4", "", None, None, None, None, None, None),
        ])
        result = FaresInspector().inspect(db, {"features": {"fares": True}, "options": {option: True}})
    assert [finding.message for finding in result.warnings] == [
        "stop.din row 1: no fare zone assigned in FARE_ZONE1_NR through FARE_ZONE6_NR "
        "(stop 'Empty', VERSION '1', STOP_NR '1')",
        "stop.din row 4: no fare zone assigned in FARE_ZONE1_NR through FARE_ZONE6_NR "
        "(stop '4', VERSION '2', STOP_NR '4')",
    ]
    assert all(finding.level == "WARNING" and finding.component == "FaresInspector" for finding in result.warnings)
    assert not result.errors


@pytest.mark.parametrize("index", range(1, 7))
def test_each_fare_zone_column_counts(index):
    with sqlite3.connect(":memory:") as db:
        db.execute(f"CREATE TABLE dino_stop (STOP_NR TEXT, FARE_ZONE{index}_NR TEXT)")
        db.execute("INSERT INTO dino_stop VALUES ('1', '0')")
        assert not FaresInspector().inspect(db, FARES).warnings


def test_ticketing_partial_and_missing_are_reported_by_version_and_line():
    with sqlite3.connect(":memory:") as db:
        create_ticketing_sources(db)
        db.executemany("INSERT INTO dino_line_attribute VALUES (?, ?, ?, ?)", [
            ("1", "1", WEB, "web"), ("1", "1", ANDROID, "android"), ("1", "1", IOS, "ios"),
            ("1", "2", WEB, "old"), ("1", "2", WEB, "  "), ("1", "2", ANDROID, "android"),
            ("9", "9", IOS, "orphan"),
        ])
        result = FaresInspector().inspect(db, TICKETING)
    assert [finding.message for finding in result.warnings] == [
        f"line.din row 5: missing ticketing attributes '{WEB}', '{IOS}' "
        "(line 'Partial variant', VERSION '1', LINE_NR '2')",
        f"line.din row 3: missing ticketing attributes '{WEB}', '{ANDROID}', '{IOS}' "
        "(line 'Missing', VERSION '1', LINE_NR '3')",
        f"line.din row 4: missing ticketing attributes '{WEB}', '{ANDROID}', '{IOS}' "
        "(line 'Other version', VERSION '2', LINE_NR '1')",
    ]
    assert not result.errors


@pytest.mark.parametrize("rows", [
    [],
    [("1", "1", WEB, ""), ("1", "2", ANDROID, None)],
    [("9", "9", WEB, "orphan")],
])
def test_no_missing_ticketing_warnings_when_no_line_has_nonblank_attribute(rows):
    with sqlite3.connect(":memory:") as db:
        create_ticketing_sources(db)
        db.executemany("INSERT INTO dino_line_attribute VALUES (?, ?, ?, ?)", rows)
        assert not FaresInspector().inspect(db, TICKETING).warnings


def test_ticketing_configured_names_and_duplicate_names():
    settings = {**TICKETING, "options": {
        **TICKETING["options"],
        "ticketing_deep_link_web_attribute_name": "WEB",
        "ticketing_deep_link_android_attribute_name": "WEB",
        "ticketing_deep_link_ios_attribute_name": "IOS",
    }}
    with sqlite3.connect(":memory:") as db:
        create_ticketing_sources(db)
        db.executemany("INSERT INTO dino_line_attribute VALUES (?, ?, ?, ?)", [
            ("1", "1", "WEB", "url"), ("1", "1", "IOS", "url"),
            ("1", "2", "WEB", "url"), ("1", "3", WEB, "ignored"),
        ])
        messages = [finding.message for finding in FaresInspector().inspect(db, settings).warnings]
    assert len(messages) == 3
    assert "missing ticketing attributes 'IOS'" in messages[0]
    assert "missing ticketing attributes 'WEB', 'IOS'" in messages[1]


@pytest.mark.parametrize("settings", [
    {}, {"features": {"fares": False}, "options": {"extract_fares_v1": True, "extract_ticketing_deep_links": True}},
    {"features": {"fares": True}, "options": {}},
    {"features": {"fares": True}, "options": {"extract_fares_v1": False, "extract_ticketing_deep_links": False}},
])
def test_disabled_features_produce_no_fare_warnings(settings):
    with sqlite3.connect(":memory:") as db:
        create_ticketing_sources(db)
        db.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT)")
        db.execute("INSERT INTO dino_stop VALUES ('1', '1')")
        db.execute("INSERT INTO dino_line_attribute VALUES ('1', '1', ?, 'url')", (WEB,))
        result = FaresInspector().inspect(db, settings)
        assert not result.warnings


def test_invalid_ticketing_attribute_name_is_reported():
    settings = {**TICKETING, "options": {**TICKETING["options"], "ticketing_deep_link_web_attribute_name": ""}}
    with sqlite3.connect(":memory:") as db, pytest.raises(ConfigurationError, match="ticketing_deep_link_web_attribute_name"):
        FaresInspector().inspect(db, settings)


def test_absent_line_attribute_table_has_no_ticketing_warnings():
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE dino_line (VERSION TEXT, LINE_NR TEXT)")
        db.execute("INSERT INTO dino_line VALUES ('1', '1')")
        assert not FaresInspector().inspect(db, TICKETING).warnings


def test_fare_checks_are_gated_independently():
    with sqlite3.connect(":memory:") as db:
        create_ticketing_sources(db)
        db.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT)")
        db.execute("INSERT INTO dino_stop VALUES ('1', '1')")
        db.execute("INSERT INTO dino_line_attribute VALUES ('1', '1', ?, 'url')", (WEB,))
        fare_messages = [finding.message for finding in FaresInspector().inspect(db, FARES).warnings]
        ticket_messages = [finding.message for finding in FaresInspector().inspect(db, TICKETING).warnings]
        assert len(fare_messages) == 1 and fare_messages[0].startswith("stop.din")
        assert ticket_messages and all(message.startswith("line.din") for message in ticket_messages)


def test_malformed_line_attribute_reports_error():
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE dino_line_attribute (VERSION TEXT)")
        result = FaresInspector().inspect(db, TICKETING)
        assert result.errors[0].component == "FaresInspector"
        assert "line_attribute.din: missing required columns" in result.errors[0].message
