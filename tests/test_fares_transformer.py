import pytest

from dino2gtfs.domain.errors import CollisionError, ConfigurationError, InputError
from dino2gtfs.infrastructure.sqlite import temporary_database
from dino2gtfs.profiles.dino212_default.profile import Dino212Profile
from dino2gtfs.transformers.fares import FaresTransformer
from dino2gtfs.transformers.stops import StopsTransformer
from dino2gtfs.transformers.trips import TripsTransformer


SETTINGS = {
    "ids": {"stops": {"mode": "global"}},
    "features": {"fares": True},
    "options": {"extract_fares_v1": True},
}


def create_stops(db):
    db.execute(
        "CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT, GLOBAL_ID TEXT, "
        "IS_RESPONSIBLE_STOP TEXT, FARE_ZONE1_NR TEXT, OTHER_ZONE TEXT)"
    )
    db.executemany("INSERT INTO dino_stop VALUES (?, ?, ?, ?, ?, ?, ?)", [
        ("1", "1", "Responsible", "S", "1", "10", "A"),
        ("2", "1", "Later", "S", "0", "20", "B"),
        ("1", "2", "Blank", "T", "1", "  ", "C"),
        ("1", "3", "Null", "U", "1", None, "D"),
    ])
    db.execute(
        "CREATE TABLE dino_stop_point (VERSION TEXT, STOP_NR TEXT, STOP_AREA_NR TEXT, "
        "STOPPING_POINT_NR TEXT, GLOBAL_ID TEXT, STOPPING_POINT_SHORTNAME TEXT)"
    )
    db.execute("INSERT INTO dino_stop_point VALUES ('2', '1', '1', '1', 'P', 'Point')")


def transform(db, settings):
    stops = StopsTransformer()
    stops.initialize(db, settings)
    stops.transform(db, settings)
    fares = FaresTransformer()
    fares.initialize(db, settings)
    fares.transform(db, settings)


def zones(db):
    return dict(db.execute("SELECT stop_id, zone_id FROM gtfs_stops"))


def test_fares_transformer_follows_trips():
    transformers = Dino212Profile.transformers
    assert transformers[transformers.index(TripsTransformer) + 1] is FaresTransformer


def test_v1_uses_stop_source_and_leaves_blank_zones_null():
    with temporary_database() as db:
        create_stops(db)
        transform(db, SETTINGS)
        # Merged station mapping uses the last station; the point uses its selected parent.
        assert zones(db) == {"S": "20", "P": "10", "T": None, "U": None}


@pytest.mark.parametrize("section, value, expected", [
    ("defaults", "fallback", {"S": "20", "P": "10", "T": "fallback", "U": "fallback"}),
    ("overrides", "{stop.OTHER_ZONE}", {"S": "B", "P": "A", "T": "C", "U": "D"}),
    ("overrides", "{stop_place.STOPPING_POINT_SHORTNAME}", {"S": None, "P": "Point", "T": None, "U": None}),
    ("overrides", None, {"S": None, "P": None, "T": None, "U": None}),
])
def test_zone_mapping_precedence_and_context(section, value, expected):
    with temporary_database() as db:
        create_stops(db)
        transform(db, {**SETTINGS, section: {"stops": {"zone_id": value}}})
        assert zones(db) == expected


def test_zone_override_wins_even_when_default_and_source_are_present():
    settings = {
        **SETTINGS,
        "defaults": {"stops": {"zone_id": "fallback-{stop.OTHER_ZONE}"}},
        "overrides": {"stops": {"zone_id": "{stop_place.STOPPING_POINT_SHORTNAME}"}},
    }
    with temporary_database() as db:
        create_stops(db)
        transform(db, settings)
        assert zones(db) == {"S": None, "P": "Point", "T": None, "U": None}


def test_zone_default_template_uses_source_context():
    settings = {**SETTINGS, "defaults": {"stops": {"zone_id": "fallback-{stop.OTHER_ZONE}"}}}
    with temporary_database() as db:
        create_stops(db)
        transform(db, settings)
        assert zones(db) == {"S": "20", "P": "10", "T": "fallback-C", "U": "fallback-D"}


@pytest.mark.parametrize("features, options", [
    ({}, {"extract_fares_v1": True}),
    ({"fares": False}, {"extract_fares_v1": True}),
    ({"fares": True}, {}),
])
@pytest.mark.parametrize("section", ["defaults", "overrides"])
def test_disabled_fares_or_v1_suppress_zone_configuration(features, options, section):
    settings = {**SETTINGS, "features": features, "options": options,
                section: {"stops": {"zone_id": "forced"}}}
    with temporary_database() as db:
        create_stops(db)
        transform(db, settings)
        assert all(zone is None for zone in zones(db).values())
        assert db.execute("SELECT name FROM sqlite_temp_master WHERE name = 'map_stop_field_sources'").fetchone() is None


@pytest.mark.parametrize("option", ["extract_fares_v1", "extract_fares_v2", "extract_ticketing_deep_links"])
def test_fare_options_require_booleans(option):
    with temporary_database() as db, pytest.raises(ConfigurationError, match=option):
        FaresTransformer().transform(db, {"features": {"fares": True}, "options": {option: "false"}})


def test_missing_zone_column_remains_null():
    with temporary_database() as db:
        db.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT, GLOBAL_ID TEXT)")
        db.execute("INSERT INTO dino_stop VALUES ('1', '1', 'Station', 'S')")
        transform(db, SETTINGS)
        assert zones(db) == {"S": None}


V2 = {
    **SETTINGS,
    "ids": {**SETTINGS["ids"], "areas": {"mode": "template", "template": "area:{gtfs.canonical}"}},
    "options": {"extract_fares_v2": True},
}


def create_v2_sources(db):
    db.execute(
        "CREATE TABLE dino_fare_zone (VERSION TEXT, FARE_ZONE_NR TEXT, FARE_ZONE_TYPE TEXT, "
        "FARE_ZONE_LONG_NAME TEXT)"
    )
    db.executemany("INSERT INTO dino_fare_zone VALUES (?, ?, ?, ?)", [
        ("1", "10", "0", "Old"), ("2", "10", "0", "New"),
        ("1", "20", "0", None), ("1", "30", "1", "Excluded"),
        ("1", "40", None, "Excluded too"),
    ])
    db.execute(
        "CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT, GLOBAL_ID TEXT, "
        "FARE_ZONE1_NR TEXT, FARE_ZONE2_NR TEXT, FARE_ZONE3_NR TEXT, "
        "FARE_ZONE4_NR TEXT, FARE_ZONE5_NR TEXT, FARE_ZONE6_NR TEXT)"
    )
    db.executemany("INSERT INTO dino_stop VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
        ("1", "1", "Old", "S", "10", "20", "10", "30", "", "99"),
        ("2", "1", "New", "S", "10", None, None, None, None, None),
        ("1", "2", "Another", "T", None, None, None, None, None, "20"),
    ])
    db.execute(
        "CREATE TABLE dino_stop_point (VERSION TEXT, STOP_NR TEXT, STOP_AREA_NR TEXT, "
        "STOPPING_POINT_NR TEXT, GLOBAL_ID TEXT)"
    )
    db.execute("INSERT INTO dino_stop_point VALUES ('1', '1', '1', '1', 'P')")


def test_v2_merges_areas_and_assigns_only_stations(caplog):
    with temporary_database() as db:
        create_v2_sources(db)
        transform(db, V2)
        assert db.execute("SELECT area_id, area_name FROM gtfs_areas ORDER BY area_id").fetchall() == [
            ("area:1:20", None), ("area:2:10", "New"),
        ]
        assert db.execute("SELECT * FROM map_fare_zone_2_areas ORDER BY VERSION, FARE_ZONE_NR").fetchall() == [
            ("1", "10", "area:2:10"), ("1", "20", "area:1:20"), ("2", "10", "area:2:10"),
        ]
        assert db.execute("SELECT * FROM gtfs_stop_areas ORDER BY area_id, stop_id").fetchall() == [
            ("area:1:20", "S"), ("area:1:20", "T"), ("area:2:10", "S"),
        ]
        assert db.execute("SELECT * FROM map_stop_2_stop_areas ORDER BY VERSION, STOP_ID, FARE_ZONE_NR").fetchall() == [
            ("1", "1", "10", "area:2:10", "S"), ("1", "1", "20", "area:1:20", "S"),
            ("1", "2", "20", "area:1:20", "T"), ("2", "1", "10", "area:2:10", "S"),
        ]
        assert "FARE_ZONE_NR '99'" in caplog.text
        assert zones(db) == {"S": None, "T": None, "P": None}


def test_v2_area_id_template_and_defaults_propagate_to_memberships():
    settings = {
        **V2,
        "defaults": {"areas": {"area_name": "Fallback {fare_zone.FARE_ZONE_NR}"}},
        "ids": {**V2["ids"], "areas": {"mode": "template", "template": "custom:{fare_zone.FARE_ZONE_NR}"}},
        "options": {"extract_fares_v1": True, "extract_fares_v2": True},
    }
    with temporary_database() as db:
        create_v2_sources(db)
        transform(db, settings)
        assert db.execute("SELECT * FROM gtfs_areas ORDER BY area_id").fetchall() == [
            ("custom:10", "New"), ("custom:20", "Fallback 20"),
        ]
        assert db.execute("SELECT * FROM gtfs_stop_areas ORDER BY area_id, stop_id").fetchall() == [
            ("custom:10", "S"), ("custom:20", "S"), ("custom:20", "T"),
        ]
        assert db.execute("SELECT DISTINCT gtfs_id FROM map_fare_zone_2_areas ORDER BY gtfs_id").fetchall() == [
            ("custom:10",), ("custom:20",),
        ]
        assert zones(db)["S"] == "10"


def test_v2_custom_id_template_and_area_name_override():
    settings = {
        **V2,
        "ids": {**V2["ids"], "areas": {"mode": "template", "template": "X-{fare_zone.FARE_ZONE_NR}"}},
        "overrides": {"areas": {"area_name": "zone {fare_zone.VERSION}"}},
    }
    with temporary_database() as db:
        create_v2_sources(db)
        transform(db, settings)
        assert db.execute("SELECT * FROM gtfs_areas ORDER BY area_id").fetchall() == [
            ("X-10", "zone 2"), ("X-20", "zone 1"),
        ]


@pytest.mark.parametrize("configured", [
    {"mode": "global"},
    {"mode": "template", "template": "{fare_zone.UNKNOWN}"},
])
def test_v2_invalid_id_configuration_fails(configured):
    with temporary_database() as db:
        create_v2_sources(db)
        with pytest.raises((ConfigurationError, InputError)):
            transform(db, {**V2, "ids": {**V2["ids"], "areas": configured}})


@pytest.mark.parametrize("section", ["defaults", "overrides"])
@pytest.mark.parametrize("identifier", ["custom", None])
def test_v2_rejects_area_id_field_mappings(section, identifier):
    settings = {**V2, section: {"areas": {"area_id": identifier}}}
    with temporary_database() as db:
        create_v2_sources(db)
        with pytest.raises(ConfigurationError, match=rf"id field {section}\.areas\.area_id"):
            transform(db, settings)


def test_v2_rejects_colliding_id_templates():
    settings = {**V2, "ids": {**V2["ids"], "areas": {"mode": "template", "template": "same"}}}
    with temporary_database() as db:
        create_v2_sources(db)
        with pytest.raises(CollisionError, match="identity collision"):
            transform(db, settings)


def test_v2_requires_matching_fare_zone_version(caplog):
    with temporary_database() as db:
        create_v2_sources(db)
        db.execute("UPDATE dino_fare_zone SET FARE_ZONE_TYPE = '1' WHERE VERSION = '2' AND FARE_ZONE_NR = '10'")
        transform(db, V2)
        assert db.execute("SELECT * FROM gtfs_stop_areas WHERE area_id = 'area:1:10'").fetchall() == [
            ("area:1:10", "S"),
        ]
        assert "VERSION '2', FARE_ZONE_NR '10'" in caplog.text


def test_v2_disabled_does_not_read_fare_sources_or_create_areas():
    settings = {**V2, "features": {"fares": False}, "overrides": {"areas": {"area_name": "forced"}}}
    with temporary_database() as db:
        create_stops(db)
        transform(db, settings)
        assert db.execute("SELECT * FROM gtfs_areas").fetchall() == []
        assert db.execute(
            "SELECT name FROM sqlite_master WHERE name = 'map_fare_zone_2_areas'"
        ).fetchone() is None


@pytest.mark.parametrize("features, options", [
    ({}, {"extract_fares_v2": True}),
    ({"fares": False}, {"extract_fares_v2": True}),
    ({"fares": True}, {"extract_fares_v1": True, "extract_fares_v2": False}),
])
def test_v2_areas_and_memberships_are_gated(features, options):
    with temporary_database() as db:
        create_v2_sources(db)
        transform(db, {**V2, "features": features, "options": options})
        assert db.execute("SELECT * FROM gtfs_areas").fetchall() == []
        assert db.execute("SELECT * FROM gtfs_stop_areas").fetchall() == []


def test_v2_missing_area_name_column_uses_configured_default():
    with temporary_database() as db:
        db.execute(
            "CREATE TABLE dino_fare_zone (VERSION TEXT, FARE_ZONE_NR TEXT, FARE_ZONE_TYPE TEXT)"
        )
        db.execute("INSERT INTO dino_fare_zone VALUES ('1', '10', '0')")
        db.execute("CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT, GLOBAL_ID TEXT)")
        db.execute("INSERT INTO dino_stop VALUES ('1', '1', 'Station', 'S')")
        transform(db, {**V2, "defaults": {"areas": {"area_name": "Unnamed"}}})
        assert db.execute("SELECT * FROM gtfs_areas").fetchall() == [("area:1:10", "Unnamed")]


@pytest.mark.parametrize("index", range(1, 7))
def test_v2_reads_each_fare_zone_membership_column(index):
    with temporary_database() as db:
        db.execute("CREATE TABLE dino_fare_zone (VERSION TEXT, FARE_ZONE_NR TEXT, FARE_ZONE_TYPE TEXT)")
        db.execute("INSERT INTO dino_fare_zone VALUES ('1', '10', '0')")
        db.execute(
            f"CREATE TABLE dino_stop (VERSION TEXT, STOP_NR TEXT, STOP_NAME TEXT, GLOBAL_ID TEXT, "
            f"FARE_ZONE{index}_NR TEXT)"
        )
        db.execute("INSERT INTO dino_stop VALUES ('1', '1', 'Station', 'S', '10')")
        transform(db, V2)
        assert db.execute("SELECT * FROM gtfs_stop_areas").fetchall() == [("area:1:10", "S")]


TICKETING = {"features": {"fares": True}, "options": {"extract_ticketing_deep_links": True}}


def create_ticketing_sources(db):
    db.execute(
        "CREATE TABLE dino_line (VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, LINE_NAME TEXT)"
    )
    db.executemany("INSERT INTO dino_line VALUES (?, ?, 'a', '1', ?)", [
        ("1", "1", "First"), ("1", "2", "Second"), ("2", "3", "Third"),
        ("1", "4", "Unattributed"), ("1", "5", "Merged"),
    ])
    db.execute("CREATE TABLE dino_line_attribute (VERSION TEXT, LINE_NR TEXT, ATT_SHORT_NAME TEXT, ATT_VALUE TEXT)")
    db.executemany("INSERT INTO dino_line_attribute VALUES (?, ?, ?, ?)", [
        ("1", "1", "GtfsWebTicketingLinkUrl", "https://old.example"),
        ("1", "1", "GtfsWebTicketingLinkUrl", "https://shared.example"),
        ("1", "1", "GtfsAndroidTicketingIntentUri", "android://shared"),
        ("1", "2", "GtfsWebTicketingLinkUrl", "https://shared.example"),
        ("1", "2", "GtfsAndroidTicketingIntentUri", "android://shared"),
        ("2", "3", "GtfsIosTicketingUniversalLinkUrl", "https://ios.example"),
        ("1", "4", "OtherAttribute", "ignored"),
        ("1", "5", "GtfsWebTicketingLinkUrl", "https://last.example"),
    ])
    db.execute(
        "CREATE TABLE map_line_2_routes "
        "(VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, gtfs_id TEXT)"
    )
    db.executemany("INSERT INTO map_line_2_routes VALUES (?, ?, 'a', '1', ?)", [
        ("1", "1", "R1"), ("1", "2", "R2"), ("2", "3", "R3"),
        ("1", "4", "R4"), ("1", "5", "R1"),
    ])
    db.executemany("INSERT INTO gtfs_routes (route_id, route_type) VALUES (?, 3)",
                   [("R1",), ("R2",), ("R3",), ("R4",)])


def test_ticketing_links_deduplicate_and_resolve_merged_routes(caplog):
    with temporary_database() as db:
        create_ticketing_sources(db)
        FaresTransformer().transform(db, TICKETING)
        assert db.execute("SELECT * FROM gtfs_ticketing_deep_links ORDER BY ticketing_deep_link_id").fetchall() == [
            ("link:1", "https://shared.example", "android://shared", None),
            ("link:2", None, None, "https://ios.example"),
            ("link:3", "https://last.example", None, None),
        ]
        assert db.execute("SELECT route_id, ticketing_deep_link_id FROM gtfs_routes ORDER BY route_id").fetchall() == [
            ("R1", "link:3"), ("R2", "link:1"), ("R3", "link:2"), ("R4", None),
        ]
        assert "conflicting ticketing links for merged route 'R1'" in caplog.text


def test_ticketing_configured_attribute_names_and_omitted_defaults():
    settings = {**TICKETING, "options": {
        **TICKETING["options"],
        "ticketing_deep_link_web_attribute_name": "WebCustom",
        "ticketing_deep_link_ios_attribute_name": "IosCustom",
    }}
    with temporary_database() as db:
        create_ticketing_sources(db)
        db.execute(
            "INSERT INTO dino_line_attribute VALUES ('1', '1', 'WebCustom', 'https://custom.example')"
        )
        db.execute(
            "INSERT INTO dino_line_attribute VALUES ('1', '1', 'IosCustom', 'https://ios-custom.example')"
        )
        FaresTransformer().transform(db, settings)
        assert db.execute(
            "SELECT web_url, android_intent_uri, ios_universal_link_url FROM gtfs_ticketing_deep_links "
            "WHERE ticketing_deep_link_id = 'link:1'"
        ).fetchone() == ("https://custom.example", "android://shared", "https://ios-custom.example")
        assert db.execute("SELECT ticketing_deep_link_id FROM gtfs_routes WHERE route_id = 'R3'").fetchone() == (None,)


def test_ticketing_same_attribute_can_supply_multiple_fields():
    settings = {**TICKETING, "options": {
        **TICKETING["options"],
        "ticketing_deep_link_android_attribute_name": "GtfsWebTicketingLinkUrl",
        "ticketing_deep_link_ios_attribute_name": "GtfsWebTicketingLinkUrl",
    }}
    with temporary_database() as db:
        create_ticketing_sources(db)
        FaresTransformer().transform(db, settings)
        assert db.execute(
            "SELECT web_url, android_intent_uri, ios_universal_link_url FROM gtfs_ticketing_deep_links "
            "WHERE ticketing_deep_link_id = 'link:1'"
        ).fetchone() == ("https://shared.example", "https://shared.example", "https://shared.example")


@pytest.mark.parametrize("option", [
    "ticketing_deep_link_web_attribute_name",
    "ticketing_deep_link_android_attribute_name",
    "ticketing_deep_link_ios_attribute_name",
])
@pytest.mark.parametrize("value", [None, "", "  ", 42, False])
def test_ticketing_attribute_names_must_be_nonempty_strings(option, value):
    settings = {**TICKETING, "options": {**TICKETING["options"], option: value}}
    with temporary_database() as db, pytest.raises(ConfigurationError, match=rf"options\.{option}"):
        FaresTransformer().transform(db, settings)


def test_ticketing_mappings_apply_before_deduplication():
    settings = {
        **TICKETING,
        "defaults": {"ticketing_deep_links": {
            "web_url": "fallback-{line.LINE_NR}", "android_intent_uri": "android://default",
        }},
        "overrides": {"ticketing_deep_links": {
            "web_url": "web-{line_attribute.VERSION}", "ios_universal_link_url": None,
        }},
    }
    with temporary_database() as db:
        create_ticketing_sources(db)
        FaresTransformer().transform(db, settings)
        assert db.execute("SELECT * FROM gtfs_ticketing_deep_links ORDER BY ticketing_deep_link_id").fetchall() == [
            ("link:1", "web-1", "android://shared", None),
            ("link:2", "web-2", "android://default", None),
            ("link:3", "web-1", "android://default", None),
        ]
        assert db.execute("SELECT ticketing_deep_link_id FROM gtfs_routes WHERE route_id = 'R4'").fetchone() == (None,)


def test_ticketing_defaults_fill_missing_urls_and_preserve_sources():
    settings = {**TICKETING, "defaults": {"ticketing_deep_links": {
        "web_url": "fallback-{line.LINE_NR}", "ios_universal_link_url": "https://ios-default",
    }}}
    with temporary_database() as db:
        create_ticketing_sources(db)
        FaresTransformer().transform(db, settings)
        assert db.execute(
            "SELECT web_url, android_intent_uri, ios_universal_link_url FROM gtfs_ticketing_deep_links "
            "WHERE ticketing_deep_link_id = 'link:2'"
        ).fetchone() == ("fallback-3", None, "https://ios.example")


@pytest.mark.parametrize("features, options", [
    ({}, {"extract_ticketing_deep_links": True}),
    ({"fares": False}, {"extract_ticketing_deep_links": True}),
    ({"fares": True}, {}),
    ({"fares": True}, {"extract_ticketing_deep_links": False}),
])
def test_ticketing_disabled_leaves_routes_untouched(features, options):
    with temporary_database() as db:
        create_ticketing_sources(db)
        FaresTransformer().transform(db, {"features": features, "options": options})
        assert db.execute("SELECT * FROM gtfs_ticketing_deep_links").fetchall() == []
        assert db.execute("SELECT ticketing_deep_link_id FROM gtfs_routes WHERE ticketing_deep_link_id IS NOT NULL").fetchall() == []


def test_ticketing_missing_attributes_is_optional():
    with temporary_database() as db:
        FaresTransformer().transform(db, TICKETING)
        assert db.execute("SELECT * FROM gtfs_ticketing_deep_links").fetchall() == []


def test_ticketing_blank_source_and_blank_override_do_not_create_empty_link(caplog):
    with temporary_database() as db:
        create_ticketing_sources(db)
        db.execute("DELETE FROM dino_line_attribute WHERE LINE_NR != '1'")
        db.execute("UPDATE dino_line_attribute SET ATT_VALUE = ''")
        FaresTransformer().transform(db, TICKETING)
        assert db.execute("SELECT * FROM gtfs_ticketing_deep_links").fetchall() == []
        assert "ticketing attributes resolve to blank URLs" in caplog.text


def test_ticketing_defaults_can_fill_blank_recognized_attribute():
    settings = {**TICKETING, "defaults": {"ticketing_deep_links": {"web_url": "https://fallback.example"}}}
    with temporary_database() as db:
        create_ticketing_sources(db)
        db.execute("DELETE FROM dino_line_attribute WHERE LINE_NR != '1'")
        db.execute("UPDATE dino_line_attribute SET ATT_VALUE = ''")
        FaresTransformer().transform(db, settings)
        assert db.execute("SELECT * FROM gtfs_ticketing_deep_links").fetchall() == [
            ("link:1", "https://fallback.example", None, None),
        ]
        assert db.execute("SELECT ticketing_deep_link_id FROM gtfs_routes WHERE route_id = 'R1'").fetchone() == ("link:1",)


def test_ticketing_present_attribute_table_requires_columns():
    with temporary_database() as db:
        db.execute("CREATE TABLE dino_line_attribute (VERSION TEXT)")
        with pytest.raises(InputError, match="missing required columns"):
            FaresTransformer().transform(db, TICKETING)


@pytest.mark.parametrize("section", ["defaults", "overrides"])
def test_ticketing_id_cannot_be_configured(section):
    with temporary_database() as db, pytest.raises(ConfigurationError, match="ticketing_deep_link_id"):
        FaresTransformer().transform(
            db, {**TICKETING, section: {"ticketing_deep_links": {"ticketing_deep_link_id": "custom"}}}
        )


def test_ticketing_existing_id_collision_fails():
    with temporary_database() as db:
        create_ticketing_sources(db)
        db.execute("INSERT INTO gtfs_ticketing_deep_links (ticketing_deep_link_id) VALUES ('link:1')")
        with pytest.raises(CollisionError, match="link:1"):
            FaresTransformer().transform(db, TICKETING)


def create_ticketing_stop_sources(db):
    db.execute(
        "CREATE TABLE dino_stop_attribute (VERSION TEXT, STOP_NR TEXT, ATT_SHORT_NAME TEXT, ATT_VALUE TEXT)"
    )
    db.executemany("INSERT INTO dino_stop_attribute VALUES (?, ?, ?, ?)", [
        ("1", "1", "GtfsExcludeStopFromTicketing", "1"),
        ("2", "1", "GtfsExcludeStopFromTicketing", "0"),
        ("1", "2", "GtfsExcludeStopFromTicketing", "0"),
        ("1", "3", "OtherAttribute", "1"),
        ("1", "4", "GtfsExcludeStopFromTicketing", None),
        ("3", "2", "GtfsExcludeStopFromTicketing", "1"),
    ])
    db.execute("CREATE TABLE map_stop_2_stops (VERSION TEXT, STOP_ID TEXT, gtfs_id TEXT)")
    db.executemany("INSERT INTO map_stop_2_stops VALUES (?, ?, ?)", [
        ("1", "1", "S1"), ("2", "1", "S1"), ("1", "2", "S2"),
        ("1", "3", "S3"), ("1", "4", "S4"),
    ])
    db.executemany(
        "INSERT INTO gtfs_stops (stop_id, parent_station, location_type) VALUES (?, ?, ?)",
        [("S1", None, 1), ("P1", "S1", 0), ("P2", "S1", 0),
         ("S2", None, 1), ("P3", "S2", 0), ("S3", None, 1), ("S4", None, 1)],
    )
    db.executemany(
        "INSERT INTO gtfs_stop_times (trip_id, stop_sequence, stop_id) VALUES (?, ?, ?)",
        [("T1", 1, "S1"), ("T1", 2, "P1"), ("T1", 3, "P2"),
         ("T1", 4, "P3"), ("T1", 5, "S2"), ("T1", 6, "S3"),
         ("T1", 7, "S4"), ("T2", 1, "P1")],
    )


def test_ticketing_excludes_all_station_and_child_stop_times():
    with temporary_database() as db:
        create_ticketing_stop_sources(db)
        FaresTransformer().transform(db, TICKETING)
        assert db.execute(
            "SELECT trip_id, stop_id, ticketing_type FROM gtfs_stop_times ORDER BY trip_id, stop_sequence"
        ).fetchall() == [
            ("T1", "S1", 1), ("T1", "P1", 1), ("T1", "P2", 1),
            ("T1", "P3", None), ("T1", "S2", None), ("T1", "S3", None),
            ("T1", "S4", None), ("T2", "P1", 1),
        ]


def test_ticketing_stop_exclusion_uses_configured_attribute():
    settings = {**TICKETING, "options": {
        **TICKETING["options"], "ticketing_deep_link_exclude_stop_attribute_name": "OtherAttribute",
    }}
    with temporary_database() as db:
        create_ticketing_stop_sources(db)
        FaresTransformer().transform(db, settings)
        assert db.execute(
            "SELECT stop_id FROM gtfs_stop_times WHERE ticketing_type = 1"
        ).fetchall() == [("S3",)]


@pytest.mark.parametrize("features, options", [
    ({}, {"extract_ticketing_deep_links": True}),
    ({"fares": False}, {"extract_ticketing_deep_links": True}),
    ({"fares": True}, {}),
    ({"fares": True}, {"extract_ticketing_deep_links": False}),
])
def test_ticketing_stop_exclusions_respect_feature_gates(features, options):
    with temporary_database() as db:
        create_ticketing_stop_sources(db)
        FaresTransformer().transform(db, {"features": features, "options": options})
        assert db.execute("SELECT COUNT(*) FROM gtfs_stop_times WHERE ticketing_type IS NOT NULL").fetchone() == (0,)


@pytest.mark.parametrize("value", [None, "", " ", 1, False])
def test_ticketing_stop_exclusion_attribute_requires_nonempty_name(value):
    settings = {**TICKETING, "options": {
        **TICKETING["options"], "ticketing_deep_link_exclude_stop_attribute_name": value,
    }}
    with temporary_database() as db, pytest.raises(ConfigurationError, match="exclude_stop_attribute_name"):
        FaresTransformer().transform(db, settings)


def test_ticketing_stop_attribute_requires_columns():
    with temporary_database() as db:
        db.execute("CREATE TABLE dino_stop_attribute (VERSION TEXT)")
        with pytest.raises(InputError, match="missing required columns"):
            FaresTransformer().transform(db, TICKETING)
