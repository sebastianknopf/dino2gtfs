import logging
import sqlite3

import pytest

from dino2gtfs.domain.errors import CollisionError, ConfigurationError, InputError
from dino2gtfs.infrastructure.sqlite import temporary_database
from dino2gtfs.inspectors.global_id import GlobalIdInspector
from dino2gtfs.inspectors.route import RouteInspector
from dino2gtfs.inspectors.unique_id import UniqueIdInspector
from dino2gtfs.transformers.agency import AgencyTransformer
from dino2gtfs.transformers.routes import RoutesTransformer


SETTINGS = {
    "defaults": {"routes": {"route_type": 3}},
    "mapping": {"mode_of_transport": {"3": 0, "0": 2}},
    "ids": {"routes": {"mode": "template", "template": "route:{gtfs.canonical}"}},
}
COLUMNS = ("VERSION", "LINE_NR", "STR_LINE_VAR", "LINE_DIR_NR", "OP_CODE", "LINE_NAME", "MOT_NR", "GLOBAL_ID")


@pytest.fixture
def db():
    with temporary_database() as database:
        database.execute("CREATE TABLE dino_operator (VERSION TEXT, OP_CODE TEXT, OP_LONG_NAME TEXT)")
        database.executemany("INSERT INTO dino_operator VALUES (?, ?, ?)", [
            ("1", "A", "First"), ("2", "A", "First"), ("1", "B", "Second"),
        ])
        settings = {
            "defaults": {"agency": {"agency_url": "https://example.org", "agency_timezone": "UTC"}},
            "ids": {"agency": {"mode": "template", "template": "agency:{operator.OP_CODE}"}},
        }
        transformer = AgencyTransformer()
        transformer.initialize(database, settings)
        transformer.transform(database, settings)
        database.execute("CREATE TABLE dino_means_of_transport_desc (VERSION TEXT, MOT_NR TEXT, TMOT_NR TEXT)")
        database.executemany("INSERT INTO dino_means_of_transport_desc VALUES (?, ?, ?)", [
            ("1", "10", "3"), ("1", "20", "0"), ("1", "11", "4"),
            ("2", "10", "3"), ("2", "20", "0"), ("2", "11", "4"),
        ])
        yield database


def create_lines(db, rows, columns=COLUMNS):
    if "BRANCH_NR" not in columns:
        columns = (*columns, "BRANCH_NR")
        rows = [(*row, "1") if len(row) == len(columns) - 1 else row for row in rows]
    db.execute(f"CREATE TABLE dino_line ({', '.join(column + ' TEXT' for column in columns)})")
    db.executemany(f"INSERT INTO dino_line VALUES ({', '.join('?' for _ in columns)})", rows)


def transform(db, settings=SETTINGS):
    transformer = RoutesTransformer()
    transformer.initialize(db, settings)
    transformer.transform(db, settings)


@pytest.mark.parametrize("mode,identifier", [
    ("template", "route:2:1:42"), ("global", "G"),
])
def test_consolidates_variants_and_versions_and_maps_every_source(db, caplog, mode, identifier):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "42", "unknown", "G"),
        ("1", "42", "b", "2", "A", "42", "unknown", "G"),
        ("2", "42", "a", "1", "A", "42", "unknown", "G"),
        ("2", "42", "a", "1", "A", "42", "unknown", "G"),
    ])
    settings = {**SETTINGS, "ids": {"routes": {**SETTINGS["ids"]["routes"], "mode": mode}}}
    transform(db, settings)
    assert db.execute(
        "SELECT route_id, agency_id, route_short_name, route_long_name, route_type, network_id FROM gtfs_routes"
    ).fetchall() == [(identifier, "agency:A", "42", None, 3, None)]
    assert db.execute("SELECT * FROM map_line_2_routes ORDER BY VERSION, STR_LINE_VAR").fetchall() == [
        ("1", "42", "a", "1", identifier), ("1", "42", "b", "2", identifier),
        ("2", "42", "a", "1", identifier),
    ]
    assert not any(record.levelno >= logging.WARNING for record in caplog.records)


@pytest.mark.parametrize("override_name", [False, True])
def test_template_identity_uses_branch_and_line_not_name_or_mode(db, override_name):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Blue", "10", "old"),
        ("1", "42", "b", "1", "A", "Red", "10", "red"),
        ("2", "99", "c", "2", "A", "Blue", "11", "blue"),
        ("1", "100", "d", "1", "B", "Blue", "unknown", "bus"),
    ])
    settings = {
        **SETTINGS,
        "mapping": {"mode_of_transport": {"3": 0, "4": 0}},
    }
    if override_name:
        settings["overrides"] = {"routes": {"route_short_name": "Forced"}}
    transform(db, settings)
    assert db.execute("SELECT route_short_name, route_type FROM gtfs_routes ORDER BY route_type, route_short_name").fetchall() == (
        [("Forced", 0), ("Forced", 0), ("Forced", 3)] if override_name else
        [("Blue", 0), ("Red", 0), ("Blue", 3)]
    )
    identifiers = dict(db.execute("SELECT STR_LINE_VAR, gtfs_id FROM map_line_2_routes"))
    assert identifiers["a"] == identifiers["b"]
    assert len({identifiers["a"], identifiers["c"], identifiers["d"]}) == 3
    assert db.execute("SELECT count(*) FROM map_line_2_routes").fetchone() == (4,)
    assert identifiers["a"] == "route:1:1:42"


def test_route_canonical_uses_version_branch_and_line_number(db):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Same", "10", "", "2"),
        ("2", "99", "b", "1", "A", "Same", "10", "", "7"),
    ])
    transform(db)
    assert db.execute("SELECT route_id, route_short_name FROM gtfs_routes ORDER BY route_id").fetchall() == [
        ("route:1:2:42", "Same"),
        ("route:2:7:99", "Same"),
    ]
    assert db.execute("SELECT gtfs_id FROM map_line_2_routes ORDER BY VERSION").fetchall() == [
        ("route:1:2:42",), ("route:2:7:99",),
    ]


def test_template_identity_distinguishes_branches_for_same_line(db):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Same", "10", "G", "1"),
        ("1", "42", "b", "1", "A", "Same", "10", "H", "2"),
    ])
    transform(db)
    assert db.execute("SELECT route_id FROM gtfs_routes ORDER BY route_id").fetchall() == [
        ("route:1:1:42",), ("route:1:2:42",),
    ]
    assert db.execute("SELECT gtfs_id FROM map_line_2_routes ORDER BY STR_LINE_VAR").fetchall() == [
        ("route:1:1:42",), ("route:1:2:42",),
    ]


def test_operators_merge_but_different_mapped_modes_split_routes(db):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "42", "10", "G"),
        ("1", "42", "b", "1", "B", "42", "10", "H"),
        ("1", "43", "c", "1", "A", "42", "20", "I"),
    ])
    transform(db)
    assert db.execute("SELECT agency_id, route_type FROM gtfs_routes ORDER BY agency_id, route_type").fetchall() == [
        ("agency:A", 2), ("agency:B", 0),
    ]
    assert db.execute("SELECT count(DISTINCT gtfs_id) FROM map_line_2_routes").fetchone() == (2,)
    ids = db.execute("SELECT gtfs_id FROM map_line_2_routes ORDER BY STR_LINE_VAR").fetchall()
    assert ids[0] == ids[1] and ids[0] != ids[2]


@pytest.mark.parametrize("mode", ["global", "template"])
@pytest.mark.parametrize("last_code", ["B", ""])
def test_last_operator_wins_across_versions_and_all_sources_map_to_one_route(db, caplog, mode, last_code):
    create_lines(db, [
        ("2", "42", "a", "1", "A", "Last", "", "G"),
        ("1", "42", "b", "2", "A", "Last", "", "G"),
        ("1", "42", "b", "2", last_code, "Last", "", "G"),
    ])
    settings = {**SETTINGS, "ids": {"routes": {**SETTINGS["ids"]["routes"], "mode": mode}}}
    transform(db, settings)
    identifier = "G" if mode == "global" else "route:1:1:42"
    assert db.execute("SELECT route_id, agency_id, route_short_name FROM gtfs_routes").fetchall() == [
        (identifier, "agency:B" if last_code else None, "Last"),
    ]
    assert db.execute("SELECT * FROM map_line_2_routes ORDER BY VERSION").fetchall() == [
        ("1", "42", "b", "2", identifier), ("2", "42", "a", "1", identifier),
    ]
    assert not any("global ID collision" in record.message for record in caplog.records)


def test_source_fields_and_computed_mode_are_available_to_template(db):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "20", "")])
    settings = {**SETTINGS, "ids": {"routes": {
        "mode": "template", "template": "{gtfs.entity}:{line.LINE_NR}:{line.OP_CODE}:{gtfs.route_type}"
    }}}
    transform(db, settings)
    assert db.execute("SELECT route_id FROM gtfs_routes").fetchall() == [("routes:42:A:2",)]


def test_fingerprint_uses_last_line_name_and_resolved_mode(db):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "42", "10", ""),
        ("1", "99", "b", "2", "B", "42", "10", ""),
        ("1", "42", "c", "1", "A", "42", "20", ""),
    ])
    settings = {**SETTINGS, "ids": {"routes": {"mode": "template", "template": "{gtfs.fingerprint}"}}}
    transform(db, settings)
    ids = db.execute("SELECT gtfs_id FROM map_line_2_routes ORDER BY VERSION, STR_LINE_VAR").fetchall()
    assert len(ids[0][0]) == 64
    assert ids[0] == ids[2]
    assert ids[0] != ids[1]


def test_distinct_merged_lines_with_same_fingerprint_fail(db):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Same", "10", "G"),
        ("1", "43", "a", "1", "A", "Same", "10", "H"),
    ])
    settings = {**SETTINGS, "ids": {"routes": {"mode": "template", "template": "{gtfs.fingerprint}"}}}
    with pytest.raises(CollisionError, match="identity collision.*line.din row 1 and line.din row 2"):
        transform(db, settings)


def test_mode_mapping_accepts_yaml_integer_keys_without_a_default(db):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "10", "")])
    transform(db, {**SETTINGS, "defaults": {}, "mapping": {"mode_of_transport": {3: 0}}})
    assert db.execute("SELECT route_type FROM gtfs_routes").fetchall() == [(0,)]


def test_transport_description_lookup_uses_selected_line_version(db):
    db.execute("UPDATE dino_means_of_transport_desc SET TMOT_NR = '0' WHERE VERSION = '2' AND MOT_NR = '10'")
    create_lines(db, [
        ("1", "42", "a", "1", "A", "42", "10", ""),
        ("2", "42", "a", "1", "A", "42", "10", ""),
    ])
    transform(db)
    assert db.execute("SELECT route_id, route_type FROM gtfs_routes ORDER BY route_type").fetchall() == [
        ("route:2:1:42", 2),
    ]
    assert db.execute("SELECT VERSION, gtfs_id FROM map_line_2_routes ORDER BY VERSION").fetchall() == [
        ("1", "route:2:1:42"), ("2", "route:2:1:42"),
    ]


@pytest.mark.parametrize("unresolved", ["missing-table", "missing-row", "wrong-version", "blank-tmot", "unmapped-tmot"])
@pytest.mark.parametrize("has_default", [False, True])
def test_unresolved_transport_type_uses_only_configured_fallback(db, unresolved, has_default):
    if unresolved == "missing-table":
        db.execute("DROP TABLE dino_means_of_transport_desc")
    elif unresolved == "missing-row":
        db.execute("DELETE FROM dino_means_of_transport_desc WHERE MOT_NR = '10'")
    elif unresolved == "wrong-version":
        db.execute("DELETE FROM dino_means_of_transport_desc WHERE VERSION = '1'")
    else:
        db.execute("UPDATE dino_means_of_transport_desc SET TMOT_NR = ? WHERE MOT_NR = '10'",
                   ("   " if unresolved == "blank-tmot" else "unknown",))
    create_lines(db, [("1", "42", "a", "1", "A", "42", "10", "")])
    settings = {**SETTINGS, "mapping": {"mode_of_transport": {**SETTINGS["mapping"]["mode_of_transport"], "10": 7}}}
    if not has_default:
        settings["defaults"] = {}
        with pytest.raises(InputError, match="line.din row 1.*TMOT_NR.*means_of_transport_desc.din"):
            transform(db, settings)
        assert db.execute("SELECT * FROM gtfs_routes").fetchall() == []
        assert db.execute("SELECT * FROM map_line_2_routes").fetchall() == []
    else:
        transform(db, settings)
        assert db.execute("SELECT route_type FROM gtfs_routes").fetchall() == [(3,)]


@pytest.mark.parametrize("conflicting", [False, True])
def test_transport_description_duplicates_must_agree(db, conflicting):
    db.execute("INSERT INTO dino_means_of_transport_desc VALUES ('1', '10', ?)", ("0" if conflicting else "3",))
    create_lines(db, [("1", "42", "a", "1", "A", "42", "10", "")])
    if conflicting:
        with pytest.raises(CollisionError, match="means_of_transport_desc.din row 1.*means_of_transport_desc.din row 7"):
            transform(db)
        assert db.execute("SELECT * FROM gtfs_routes").fetchall() == []
    else:
        transform(db)
        assert db.execute("SELECT route_type FROM gtfs_routes").fetchall() == [(0,)]


def test_transport_description_requires_lookup_columns_when_present(db):
    db.execute("DROP TABLE dino_means_of_transport_desc")
    db.execute("CREATE TABLE dino_means_of_transport_desc (VERSION TEXT, MOT_NR TEXT)")
    create_lines(db, [])
    with pytest.raises(InputError, match="means_of_transport_desc.din: missing required columns: TMOT_NR"):
        transform(db)


def test_defaults_populate_gtfs_columns_without_inventing_source_metadata(db):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "", "")])
    settings = {**SETTINGS, "overrides": {"routes": {"route_short_name": None}}, "defaults": {"routes": {
        "route_type": 3, "route_short_name": None, "route_long_name": "Configured line",
        "route_desc": "Description", "route_url": "https://example.org/42",
        "route_color": "ABCDEF", "route_text_color": "000000", "route_sort_order": 5,
    }}}
    transform(db, settings)
    assert db.execute(
        "SELECT route_short_name, route_long_name, route_desc, route_url, route_color, route_text_color, "
        "route_sort_order FROM gtfs_routes"
    ).fetchall() == [(None, "Configured line", "Description", "https://example.org/42", "ABCDEF", "000000", 5)]


@pytest.mark.parametrize("mode", ["global", "template"])
@pytest.mark.parametrize("override", [False, True])
def test_route_configuration_precedence_is_used_for_names_modes_ids_and_mappings(db, mode, override):
    create_lines(db, [("1", "42", "a", "1", "A", "Source", "20", "G")])
    settings = {
        **SETTINGS,
        "ids": {"routes": {"mode": mode, "template": "route:{gtfs.canonical}"}},
        "defaults": {"routes": {"route_type": 3, "route_short_name": "Default", "route_desc": "Description"}},
    }
    if override:
        settings["overrides"] = {"routes": {"route_type": 3, "route_short_name": "Forced", "route_desc": None}}
    transform(db, settings)
    route_type = 3 if override else 2
    identifier = "G" if mode == "global" else "route:1:1:42"
    assert db.execute("SELECT route_id, route_short_name, route_type, route_desc FROM gtfs_routes").fetchall() == [
        (identifier, "Forced" if override else "Source", route_type, None if override else "Description")
    ]
    assert db.execute("SELECT gtfs_id FROM map_line_2_routes").fetchall() == [(identifier,)]


def test_route_type_override_works_without_a_mapping_or_default(db):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "", "")])
    transform(db, {**SETTINGS, "mapping": {}, "defaults": {}, "overrides": {"routes": {"route_type": 7}}})
    assert db.execute("SELECT route_type FROM gtfs_routes").fetchone() == (7,)


@pytest.mark.parametrize("field,value,message", [
    ("route_type", None, "overrides.routes.route_type"),
    ("route_short_name", 123, "overrides.routes.route_short_name"),
    ("route_type", -1, "overrides.routes.route_type"),
])
def test_route_overrides_keep_entity_validation(db, field, value, message):
    with pytest.raises(ConfigurationError, match=message):
        transform(db, {**SETTINGS, "overrides": {"routes": {field: value}}})


@pytest.mark.parametrize("change,message", [
    ({"defaults": {}}, "no mapping.mode_of_transport"),
    ({"ids": {"routes": {"mode": "global"}}}, "GLOBAL_ID is required"),
])
def test_missing_mode_or_global_id_never_uses_an_implicit_fallback(db, change, message):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "unknown", "")])
    with pytest.raises(InputError, match=message):
        transform(db, {**SETTINGS, **change})
    assert db.execute("SELECT * FROM gtfs_routes").fetchall() == []
    assert db.execute("SELECT * FROM map_line_2_routes").fetchall() == []


def test_missing_global_id_message_matches_inspection(db: sqlite3.Connection) -> None:
    create_lines(db, [("1", "42", "a", "1", "A", "42", "unknown", "")])
    settings = {**SETTINGS, "ids": {"routes": {"mode": "global"}}}
    findings = GlobalIdInspector().inspect(db, settings).errors
    with pytest.raises(InputError) as error:
        transform(db, settings)
    assert [finding.message for finding in findings] == [str(error.value)]
    assert "(route '42')" in str(error.value)


def test_missing_route_name_is_reported_by_inspection_and_transformer(db: sqlite3.Connection) -> None:
    create_lines(db, [("1", "42", "a", "1", "A", "", "unknown", "G")])
    findings = RouteInspector().inspect(db, SETTINGS).errors
    with pytest.raises(InputError) as error:
        transform(db)
    assert [finding.message for finding in findings] == ["line.din row 1: LINE_NAME is required (route '42')"]
    assert "(route '42')" in str(error.value)


def test_missing_agency_message_matches_inspection(db: sqlite3.Connection, caplog: pytest.LogCaptureFixture) -> None:
    create_lines(db, [("1", "42", "a", "1", "", "42", "unknown", "G")])
    findings = RouteInspector().inspect(db, SETTINGS).warnings
    with caplog.at_level(logging.WARNING):
        transform(db)
    assert [finding.message for finding in findings] == [
        record.getMessage() for record in caplog.records if "OP_CODE" in record.getMessage()
    ]


@pytest.mark.parametrize("version,code,message", [
    ("3", "A", "no agency mapping"), ("1", "X", "no agency mapping"),
])
def test_agency_assignment_requires_line_operator_and_exact_version(db, version, code, message):
    create_lines(db, [(version, "42", "a", "1", code, "42", "", "")])
    db.execute("CREATE TABLE dino_trip (VERSION TEXT, LINE_NR TEXT, OP_CODE TEXT)")
    db.execute("INSERT INTO dino_trip VALUES ('1', '42', 'A')")
    with pytest.raises(InputError, match=message):
        transform(db)


@pytest.mark.parametrize("code", [None, "", "   ", "missing-column"])
@pytest.mark.parametrize("mode,template,identifier", [
    ("global", None, "G"),
    ("template", "route:{gtfs.canonical}", "route:1:1:42"),
    ("template", "route:{line.LINE_NR}:{line.OP_CODE}:{gtfs.route_type}", "route:42::3"),
])
def test_missing_operator_warns_and_leaves_agency_unassigned(db, caplog, code, mode, template, identifier):
    row = ("1", "42", "a", "1", code, "42", "", "G")
    if code == "missing-column":
        create_lines(db, [row[:4] + row[5:]], COLUMNS[:4] + COLUMNS[5:])
    else:
        create_lines(db, [row])
    settings = {**SETTINGS, "ids": {"routes": {"mode": mode, "template": template}}}
    transform(db, settings)
    assert db.execute("SELECT route_id, agency_id FROM gtfs_routes").fetchall() == [(identifier, None)]
    assert db.execute("SELECT * FROM map_line_2_routes").fetchall() == [("1", "42", "a", "1", identifier)]
    assert "line.din row 1: OP_CODE for route '42' is missing" in caplog.text
    assert "without an agency assignment" in caplog.text


def test_missing_operator_fingerprints_merge_with_assigned_routes(db):
    create_lines(db, [
        ("1", "42", "a", "1", "", "42", "", ""),
        ("2", "42", "b", "2", None, "42", "", ""),
        ("1", "42", "c", "1", "A", "42", "", ""),
    ])
    settings = {**SETTINGS, "ids": {"routes": {"mode": "template", "template": "{gtfs.fingerprint}"}}}
    transform(db, settings)
    routes = db.execute("SELECT route_id, agency_id FROM gtfs_routes ORDER BY agency_id").fetchall()
    assert len(routes) == 1
    assert len(routes[0][0]) == 64
    assert routes[0][1] == "agency:A"
    assert db.execute("SELECT gtfs_id FROM map_line_2_routes ORDER BY VERSION, STR_LINE_VAR").fetchall() == [
        (routes[0][0],), (routes[0][0],), (routes[0][0],),
    ]


@pytest.mark.parametrize("conflict", [False, True])
def test_rejects_dangling_or_ambiguous_agency_mapping(db, conflict):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "", "")])
    if conflict:
        db.execute("INSERT INTO map_operator_2_agency VALUES ('1', 'A', 'agency:B')")
    else:
        db.execute("DELETE FROM gtfs_agency WHERE agency_id = 'agency:A'")
    with pytest.raises(CollisionError if conflict else InputError, match="line.din row 1.*agency"):
        transform(db)


def test_reports_missing_agency_transformer():
    with temporary_database() as db:
        create_lines(db, [])
        with pytest.raises(InputError, match="run AgencyTransformer first"):
            transform(db)


@pytest.mark.parametrize("template,second_row,message", [
    ("same", ("1", "43", "b", "1", "A", "43", "", ""), "identity collision"),
    ("{gtfs.canonical}", ("1", "42", "a", "1", "A", "42", "20", "", "2"), "source identity"),
])
def test_conflicts_fail_before_inserting_any_route_or_mapping(db, template, second_row, message):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "", ""), second_row])
    settings = {**SETTINGS, "ids": {"routes": {"mode": "template", "template": template}}}
    with pytest.raises(CollisionError, match=message + ".*line.din row 1 and line.din row 2"):
        transform(db, settings)
    assert db.execute("SELECT * FROM gtfs_routes").fetchall() == []
    assert db.execute("SELECT * FROM map_line_2_routes").fetchall() == []


@pytest.mark.parametrize("override_name", [False, True])
def test_global_identity_merges_different_names_modes_and_operators_and_warns(db, caplog, override_name):
    create_lines(db, [
        ("2", "42", "a", "1", "A", "First", "10", "G"),
        ("1", "43", "b", "2", "B", "Last", "20", "G"),
        ("1", "43", "b", "2", "B", "Last", "20", "G"),
    ])
    settings = {**SETTINGS, "ids": {"routes": {"mode": "global"}}}
    if override_name:
        settings["overrides"] = {"routes": {"route_short_name": "Forced"}}
    transform(db, settings)
    assert db.execute("SELECT route_id, agency_id, route_short_name, route_type FROM gtfs_routes").fetchall() == [
        ("G", "agency:B", "Forced" if override_name else "Last", 2),
    ]
    assert db.execute("SELECT * FROM map_line_2_routes ORDER BY VERSION").fetchall() == [
        ("1", "43", "b", "2", "G"), ("2", "42", "a", "1", "G"),
    ]
    warnings = [record.message for record in caplog.records if "LINE_NAME" in record.message]
    assert len(warnings) == 1
    assert all(text in warnings[0] for text in ("line.din row 1", "line.din row 2", "First", "Last", "GLOBAL_ID", "'G'"))
    assert not any("global ID collision" in record.message for record in caplog.records)


@pytest.mark.parametrize("mode", ["global", "template"])
def test_route_id_inspection_warnings_match_transformer(db, caplog, mode):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Blue", "10", "G", "1"),
        ("2", "42", "a", "1", "A", "Blue", "10", "G", "1"),
        ("1", "43", "b", "1", "A", "Red", "10", "G", "2"),
        ("2", "43", "b", "1", "A", "Green", "10", "G", "2"),
        ("1", "44", "c", "1", "A", "Other", "10", " G ", "1"),
    ])
    settings = {**SETTINGS, "ids": {"routes": {
        "mode": mode, "template": "route:{gtfs.canonical}",
    }}}
    result = UniqueIdInspector().inspect(db, settings)
    with caplog.at_level(logging.WARNING):
        transform(db, settings)
    assert not result.errors
    assert [finding.message for finding in result.warnings] == [record.message for record in caplog.records]


def test_template_route_id_inspection_reports_missing_global_ids(db, caplog):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "10", "")])
    result = UniqueIdInspector().inspect(db, SETTINGS)
    with caplog.at_level(logging.WARNING):
        transform(db)
    assert [finding.message for finding in result.warnings] == [record.message for record in caplog.records]


def test_global_identity_keeps_different_global_ids_with_same_name_and_mode(db, caplog):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Same", "", "G"),
        ("2", "42", "a", "1", "A", "Same", "", "H"),
    ])
    transform(db, {**SETTINGS, "ids": {"routes": {"mode": "global"}}})
    assert db.execute("SELECT route_id FROM gtfs_routes ORDER BY route_id").fetchall() == [
        ("G",), ("H",),
    ]
    assert db.execute("SELECT gtfs_id FROM map_line_2_routes ORDER BY VERSION").fetchall() == [
        ("G",), ("H",),
    ]
    assert not any(record.levelno >= logging.WARNING for record in caplog.records)


@pytest.mark.parametrize("global_id", ["de:line:42", "  de:line:42  "])
def test_global_route_id_is_used_verbatim_in_routes_and_mappings(db, global_id):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "20", global_id)])
    transform(db, {**SETTINGS, "ids": {"routes": {"mode": "global"}}})
    assert db.execute("SELECT route_id FROM gtfs_routes").fetchall() == [(global_id,)]
    assert db.execute("SELECT gtfs_id FROM map_line_2_routes").fetchall() == [(global_id,)]


@pytest.mark.parametrize("line,branch,code,mot", [
    ("43", "1", "A", ""), ("43", "1", "B", ""), ("42", "2", "A", "20"),
])
def test_global_id_collision_between_different_merged_lines(db, caplog, line, branch, code, mot):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Last", "", "old"),
        ("1", line, "b", "1", code, "Other", mot, "G", branch),
        ("2", "42", "a", "1", "A", "Last", "", "G"),
    ])
    transform(db)
    warnings = [record.message for record in caplog.records if "global ID collision" in record.message]
    assert len(warnings) == 1
    assert "gtfs_routes" in warnings[0] and "'G'" in warnings[0]
    assert "line.din row 2" in warnings[0] and "line.din row 3" in warnings[0]
    assert "'Other'" in warnings[0] and "'Last'" in warnings[0]
    assert "line.din row 1" not in warnings[0]
    assert db.execute("SELECT count(*) FROM gtfs_routes").fetchone() == (2,)


def test_global_ids_of_replaced_line_records_are_checked(db, caplog):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Last", "", "G"),
        ("1", "43", "a", "1", "A", "Other", "", "G"),
        ("2", "42", "b", "2", "A", "Last", "", "final"),
    ])
    transform(db)
    assert db.execute("SELECT count(*) FROM gtfs_routes").fetchone() == (2,)
    warnings = [record.message for record in caplog.records if "global ID collision" in record.message]
    assert len(warnings) == 1
    assert "'G'" in warnings[0] and "line.din row 1" in warnings[0] and "line.din row 2" in warnings[0]


def test_inspection_reports_each_missing_global_id(db, caplog):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "First", "10", ""),
        ("1", "43", "b", "1", "A", "Second", "10", ""),
        ("1", "44", "c", "1", "A", "Third", "10", ""),
    ])
    settings = {
        **SETTINGS,
        "ids": {"routes": {"mode": "global"}},
    }
    from dino2gtfs.inspectors.global_id import GlobalIdInspector
    inspector = GlobalIdInspector()
    result = inspector.inspect(db, settings)
    assert len(result.errors) == 3
    assert all(f"line.din row {row}" in result.errors[row - 1].message
               for row in range(1, 4))


@pytest.mark.parametrize("global_id", [None, "", "   "])
def test_blank_global_ids_do_not_collide_in_template_mode(db, caplog, global_id):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "First", "", global_id),
        ("1", "43", "a", "1", "A", "Second", "", global_id),
    ])
    transform(db)
    assert db.execute("SELECT count(*) FROM gtfs_routes").fetchone() == (2,)
    warnings = [record.message for record in caplog.records if "GLOBAL_ID is missing" in record.message]
    assert warnings == ["line.din row 1: GLOBAL_ID is missing", "line.din row 2: GLOBAL_ID is missing"]
    assert not any("global ID collision" in record.message for record in caplog.records)


@pytest.mark.parametrize("mode", ["global", "template"])
def test_missing_global_id_column_depends_on_mode(db, caplog, mode):
    create_lines(db, [("1", "42", "a", "1", "A", "Name", "10")], COLUMNS[:-1])
    settings = {**SETTINGS, "ids": {"routes": {"mode": mode, "template": "route:{gtfs.canonical}"}}}
    if mode == "global":
        with pytest.raises(InputError, match=r"line\.din row 1: GLOBAL_ID is required"):
            transform(db, settings)
        assert db.execute("SELECT * FROM gtfs_routes").fetchall() == []
    else:
        transform(db, settings)
        assert "line.din row 1: GLOBAL_ID is missing" in caplog.text
        assert db.execute("SELECT route_id FROM gtfs_routes").fetchall() == [("route:1:1:42",)]


@pytest.mark.parametrize("branch", [None, "", "   "])
def test_template_mode_requires_nonblank_branch(db, branch):
    create_lines(db, [("1", "42", "a", "1", "A", "Name", "10", "G", branch)])
    with pytest.raises(InputError, match=r"line\.din row 1: BRANCH_NR is required"):
        transform(db)
    assert db.execute("SELECT * FROM gtfs_routes").fetchall() == []


@pytest.mark.parametrize("mode", ["global", "template"])
def test_missing_branch_column_is_only_required_in_template_mode(db, mode):
    db.execute(f"CREATE TABLE dino_line ({', '.join(column + ' TEXT' for column in COLUMNS)})")
    db.execute("INSERT INTO dino_line VALUES ('1', '42', 'a', '1', 'A', 'Name', '10', 'G')")
    settings = {**SETTINGS, "ids": {"routes": {"mode": mode, "template": "{line.LINE_NR}"}}}
    if mode == "template":
        with pytest.raises(InputError, match=r"line\.din: missing required columns: BRANCH_NR"):
            transform(db, settings)
    else:
        transform(db, settings)
        assert db.execute("SELECT route_id FROM gtfs_routes").fetchall() == [("G",)]


def test_global_mode_rejects_missing_id_even_if_a_later_line_is_valid(db):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Name", "", ""),
        ("2", "42", "a", "1", "A", "Name", "", "G"),
    ])
    with pytest.raises(InputError, match=r"line\.din row 1: GLOBAL_ID is required"):
        transform(db, {**SETTINGS, "ids": {"routes": {"mode": "global"}}})
    assert db.execute("SELECT * FROM gtfs_routes").fetchall() == []
    assert db.execute("SELECT * FROM map_line_2_routes").fetchall() == []


def test_existing_route_id_is_a_collision(db):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "", "")])
    db.execute("INSERT INTO gtfs_routes (route_id, route_type) VALUES ('route:1:1:42', 3)")
    with pytest.raises(CollisionError, match="existing route and line.din row 1"):
        transform(db)


@pytest.mark.parametrize("value", [None, "", "   "])
def test_missing_public_name_fails_with_dino_attribute(db, value):
    create_lines(db, [("1", "42", "a", "1", "A", value, "", "")])
    with pytest.raises(InputError, match=r"^line\.din row 1: LINE_NAME is required; configure defaults\.routes\.route_short_name \(route '42'\)$"):
        transform(db)
    assert db.execute("SELECT * FROM gtfs_routes").fetchall() == []
    assert db.execute("SELECT * FROM map_line_2_routes").fetchall() == []


@pytest.mark.parametrize("field", ["route_short_name", "route_long_name"])
@pytest.mark.parametrize("section", ["defaults", "overrides"])
@pytest.mark.parametrize("value", [None, "", "   "])
@pytest.mark.parametrize("mode", ["global", "template"])
def test_configured_name_falls_back_when_line_name_missing(db, field, section, value, mode):
    create_lines(db, [("1", "42", "a", "1", "A", value, "", "G")])
    settings = {
        **SETTINGS, "ids": {"routes": {"mode": mode, "template": "route:{gtfs.fingerprint}"}},
        section: {"routes": {"route_type": 3, field: "Configured"}},
    }
    transform(db, settings)
    assert db.execute(f"SELECT {field} FROM gtfs_routes").fetchall() == [("Configured",)]
    assert db.execute("SELECT count(*) FROM map_line_2_routes").fetchone() == (1,)


def test_route_mapping_resolves_related_rows_before_identity(db):
    create_lines(db, [("1", "42", "a", "1", "A", "42", "10", "G")])
    settings = {
        **SETTINGS,
        "ids": {"routes": {"mode": "template", "template": "route:{gtfs.route_type}"}},
        "overrides": {"routes": {"route_type": "{means_of_transport_desc.TMOT_NR}",
                                 "route_desc": "{operator.OP_LONG_NAME}"}},
    }
    transform(db, settings)
    assert db.execute("SELECT route_id, route_type, route_desc FROM gtfs_routes").fetchone() == (
        "route:3", 3, "First",
    )


def test_route_inspector_reports_raw_missing_name_even_when_override_allows_conversion(db):
    create_lines(db, [("1", "42", "a", "1", "A", "", "10", "G")])
    settings = {**SETTINGS, "overrides": {"routes": {"route_short_name": "{line.LINE_NR}"}}}
    assert len(RouteInspector().inspect(db, settings).errors) == 1
    transform(db, settings)
    assert db.execute("SELECT route_short_name FROM gtfs_routes").fetchone() == ("42",)


@pytest.mark.parametrize("ids,identifier", [
    ({"mode": "template", "template": "route:{gtfs.canonical}"}, "route:1:1:42"),
    ({"mode": "template", "template": "route:{line.VERSION}:{line.STR_LINE_VAR}"}, "route:1:c"),
])
def test_last_route_wins_and_all_source_mappings_use_its_final_id(db, caplog, ids, identifier):
    create_lines(db, [
        ("2", "42", "a", "1", "A", "Final", "", "old"),
        ("1", "42", "b", "2", "A", "Final", "", "earlier"),
        ("1", "42", "c", "1", "A", "Final", "", "last"),
        ("1", "42", "c", "1", "A", "Final", "", "final"),
    ])
    transform(db, {**SETTINGS, "ids": {"routes": ids}})
    assert db.execute("SELECT route_id, route_short_name FROM gtfs_routes").fetchall() == [(identifier, "Final")]
    assert db.execute("SELECT * FROM map_line_2_routes ORDER BY VERSION, STR_LINE_VAR").fetchall() == [
        ("1", "42", "b", "2", identifier), ("1", "42", "c", "1", identifier),
        ("2", "42", "a", "1", identifier),
    ]
    assert not any(record.levelno >= logging.WARNING for record in caplog.records)


def test_last_route_with_missing_name_fails_without_reusing_an_older_name(db):
    create_lines(db, [
        ("2", "42", "a", "1", "A", "Old name", "", ""),
        ("1", "42", "b", "2", "A", "", "", ""),
    ])
    with pytest.raises(InputError, match=r"^line\.din row 2: LINE_NAME is required; configure defaults\.routes\.route_short_name \(route '42'\)$"):
        transform(db)
    assert db.execute("SELECT * FROM gtfs_routes").fetchall() == []
    assert db.execute("SELECT * FROM map_line_2_routes").fetchall() == []


@pytest.mark.parametrize("mode", ["global", "template"])
@pytest.mark.parametrize("override", [False, True])
def test_last_line_uses_default_name_and_applies_override(db, mode, override):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Old", "", "G"),
        ("2", "42", "b", "1", "A", "", "", "G"),
    ])
    settings = {
        **SETTINGS,
        "ids": {"routes": {"mode": mode, "template": "route:{gtfs.fingerprint}"}},
        "defaults": {"routes": {"route_type": 3, "route_short_name": "Default"}},
    }
    if override:
        settings["overrides"] = {"routes": {"route_short_name": "Forced"}}
    transform(db, settings)
    route_id, name = db.execute("SELECT route_id, route_short_name FROM gtfs_routes").fetchone()
    assert name == ("Forced" if override else "Default")
    assert db.execute("SELECT gtfs_id FROM map_line_2_routes ORDER BY VERSION").fetchall() == [
        (route_id,), (route_id,),
    ]


def test_replaced_route_ids_do_not_cause_false_collisions(db):
    create_lines(db, [
        ("1", "42", "a", "1", "A", "Blue", "", "shared"),
        ("1", "43", "a", "1", "A", "Red", "", "shared"),
        ("2", "42", "a", "1", "A", "Blue", "", "final"),
    ])
    transform(db, {**SETTINGS, "ids": {"routes": {"mode": "template", "template": "{line.GLOBAL_ID}"}}})
    assert db.execute("SELECT route_id FROM gtfs_routes ORDER BY route_id").fetchall() == [("final",), ("shared",)]
    assert db.execute("SELECT gtfs_id FROM map_line_2_routes WHERE LINE_NR = '42'").fetchall() == [
        ("final",), ("final",),
    ]


@pytest.mark.parametrize("change,message", [
    ({"mapping": None}, "mapping must be a mapping"),
    ({"mapping": {"mode_of_transport": []}}, "mapping.mode_of_transport must be a mapping"),
    ({"mapping": {"mode_of_transport": {"": 3}}}, "keys must be non-empty"),
    ({"mapping": {"mode_of_transport": {"10": -1}}}, "GTFS route_type integer"),
    ({"mapping": {"mode_of_transport": {"10": 2**63}}}, "SQLite integer range"),
    ({"mapping": {"mode_of_transport": {True: 3}}}, "keys must be non-empty"),
    ({"mapping": {"mode_of_transport": {10: 3, "10": 2}}}, "duplicate TMOT_NR"),
    ({"defaults": {"routes": {"route_type": None}}}, "defaults.routes.route_type"),
    ({"defaults": {"routes": {"route_type": True}}}, "GTFS route_type integer"),
    ({"defaults": {"routes": {"route_type": "3"}}}, "GTFS route_type integer"),
    ({"defaults": {"routes": {"route_type": 3.5}}}, "GTFS route_type integer"),
    ({"defaults": {"routes": {"route_long_name": 5}}}, "route_long_name"),
    ({"defaults": {"routes": {"ROUTE_TYPE": 3}}}, "unknown GTFS field"),
    ({"ids": {}}, "ids.routes"),
    ({"ids": {"routes": {"mode": "other"}}}, "ids.routes.mode"),
])
def test_rejects_invalid_configuration_before_inserting(db, change, message):
    with pytest.raises(ConfigurationError, match=message):
        transform(db, {**SETTINGS, **change})
    assert db.execute("SELECT * FROM gtfs_routes").fetchall() == []


def test_validates_template_fields_even_without_lines(db):
    create_lines(db, [])
    settings = {**SETTINGS, "ids": {"routes": {"mode": "template", "template": "{line.UNKNOWN}"}}}
    with pytest.raises(InputError, match="line.din is missing column.*line.UNKNOWN"):
        transform(db, settings)


def test_requires_line_source_and_composite_key(db):
    transformer = RoutesTransformer()
    transformer.initialize(db, SETTINGS)
    with pytest.raises(InputError, match="line.din: missing DINO source file"):
        transformer.transform(db, SETTINGS)
    create_lines(db, [], ("VERSION", "LINE_NR", "OP_CODE"))
    with pytest.raises(InputError, match="missing required columns.*LINE_DIR_NR.*STR_LINE_VAR"):
        transformer.transform(db, SETTINGS)


@pytest.mark.parametrize("has_default", [False, True])
def test_missing_line_name_column_uses_default_or_fails(db, has_default):
    create_lines(db, [("1", "42", "a", "1", "A", "10", "G")], COLUMNS[:5] + COLUMNS[6:])
    settings = {**SETTINGS, "defaults": {"routes": {"route_type": 3}}}
    if has_default:
        settings["defaults"]["routes"]["route_short_name"] = "Default"
        transform(db, settings)
        assert db.execute("SELECT route_short_name FROM gtfs_routes").fetchall() == [("Default",)]
    else:
        with pytest.raises(InputError, match=r"line\.din row 1: LINE_NAME is required"):
            transform(db, settings)
