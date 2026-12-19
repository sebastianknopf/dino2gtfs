import pytest

from dino2gtfs.domain.errors import ConfigurationError, InputError
from dino2gtfs.domain.field_mapping import FieldMapper, SourceLookup
from dino2gtfs.infrastructure.sqlite import temporary_database
from dino2gtfs.transformers.agency import AgencyTransformer
from dino2gtfs.transformers.base_transformer import TransformerBase
from dino2gtfs.transformers.routes import RoutesTransformer
from dino2gtfs.transformers.stops import StopsTransformer


class ExampleTransformer(TransformerBase):
    def __init__(self, components):
        self.components = components

    def initialize(self, database, settings):
        pass

    def transform(self, database, settings):
        pass

    def fingerprint_components(self, sources, context):
        return self.components


def test_base_requires_transform_and_fingerprint_implementation():
    with pytest.raises(TypeError):
        TransformerBase()


def test_initialize_creates_mapping_tables_without_relations_or_indexes():
    with temporary_database() as db:
        AgencyTransformer().initialize(db, {})
        StopsTransformer().initialize(db, {})
        RoutesTransformer().initialize(db, {})
        for table, columns in (
            ("map_operator_2_agency", ["VERSION", "OP_CODE", "gtfs_id"]),
            ("map_stop_2_stops", ["VERSION", "STOP_ID", "gtfs_id"]),
            ("map_stop_point_2_stops", ["VERSION", "STOP_ID", "STOP_AREA_ID", "STOPPING_POINT_NR", "gtfs_id"]),
            ("map_line_2_routes", ["VERSION", "LINE_NR", "STR_LINE_VAR", "LINE_DIR_NR", "gtfs_id"]),
        ):
            info = db.execute("SELECT * FROM pragma_table_info(?)", (table,)).fetchall()
            assert [(row[1], row[2], row[5]) for row in info] == [(column, "TEXT", 0) for column in columns]
            assert db.execute("SELECT * FROM pragma_index_list(?)", (table,)).fetchall() == []
            assert db.execute("SELECT * FROM pragma_foreign_key_list(?)", (table,)).fetchall() == []


def test_fingerprint_is_stable_and_components_are_unambiguous():
    settings = {"ids": {"example": {"mode": "template", "template": "{gtfs.fingerprint}"}}}
    transformer = ExampleTransformer(("A",))
    template = transformer.make_id_template(settings, "example", {})
    transformer.validate_template_fields(template, {})
    assert transformer.render_id(template, {}, "example") == (
        "ead76f8e70b5dd3b1a07a92c25c425b2b27198728862103d65c31c621e52a6aa"
    )
    assert transformer.render_id(template, {}, "example") == ExampleTransformer(("A",)).render_id(
        template, {}, "example"
    )
    assert ExampleTransformer(("ab", "c")).render_id(template, {}, "example") != ExampleTransformer(
        ("a", "bc")
    ).render_id(template, {}, "example")


def test_fingerprint_is_only_computed_when_requested():
    transformer = ExampleTransformer(())
    template = transformer.make_id_template(
        {"ids": {"example": {"mode": "template", "template": "{source.ID}"}}},
        "example", {"source": "source.din"},
    )
    transformer.validate_template_fields(template, {"source": ["ID"]})
    assert transformer.render_id(template, {"source": {"ID": "1"}}, "source row 1") == "1"

    fingerprint = transformer.make_id_template(
        {"ids": {"example": {"mode": "template", "template": "{gtfs.fingerprint}"}}}, "example", {}
    )
    with pytest.raises(InputError, match="fingerprint requires canonical string components"):
        transformer.render_id(fingerprint, {}, "source row 1")


def test_entity_placeholder_does_not_require_identity_components():
    transformer = ExampleTransformer(())
    template = transformer.make_id_template(
        {"ids": {"routes": {"mode": "template", "template": "{gtfs.entity}"}}}, "routes", {}
    )
    transformer.validate_template_fields(template, {})
    assert transformer.render_id(template, {}, "example") == "routes"


def test_canonical_preserves_component_boundaries_and_utf8_lengths():
    transformer = ExampleTransformer(("é", "a:b"))
    template = transformer.make_id_template(
        {"ids": {"example": {"mode": "template", "template": "{gtfs.canonical}"}}}, "example", {}
    )
    transformer.validate_template_fields(template, {})
    assert transformer.render_id(template, {}, "example") == "2:é3:a:b"
    assert ExampleTransformer(("ab", "c")).render_id(template, {}, "example") == "2:ab1:c"
    assert ExampleTransformer(("a", "bc")).render_id(template, {}, "example") == "1:a2:bc"
    with pytest.raises(InputError, match="canonical requires canonical string components"):
        ExampleTransformer(()).render_id(template, {}, "example")


def test_key_and_fingerprint_share_the_same_identity_components():
    class CountingTransformer(ExampleTransformer):
        calls = 0

        def fingerprint_components(self, sources, context):
            self.calls += 1
            return self.components

    transformer = CountingTransformer(("A",))
    template = transformer.make_id_template(
        {"ids": {"example": {"mode": "template", "template": "{gtfs.canonical}:{gtfs.fingerprint}"}}},
        "example", {},
    )
    transformer.validate_template_fields(template, {})
    assert transformer.render_id(template, {}, "example") == (
        "1:A:ead76f8e70b5dd3b1a07a92c25c425b2b27198728862103d65c31c621e52a6aa"
    )
    assert transformer.calls == 1


def test_defaults_only_fill_missing_or_blank_values():
    transformer = ExampleTransformer(())
    assert transformer.apply_configuration(
        {"stop_name": "Source", "stop_code": "", "stop_desc": "  ", "stop_lat": 0.0, "stop_access": False},
        {"stop_name": "Default", "stop_code": "Code", "stop_desc": "Description", "stop_lat": 52,
         "stop_access": True, "stop_lon": 13},
        {},
    ) == {
        "stop_name": "Source", "stop_code": "Code", "stop_desc": "Description",
        "stop_lat": 0.0, "stop_access": False, "stop_lon": 13,
    }


def test_overrides_take_precedence_and_all_configured_columns_are_inserted():
    transformer = ExampleTransformer(())
    with temporary_database() as db:
        settings = {
            "defaults": {"stops": {"stop_name": "Default", "wheelchair_boarding": 1, "stop_desc": "Description"}},
            "overrides": {"stops": {"stop_name": "Forced", "stop_desc": None, "stop_code": "Code"}},
        }
        defaults = transformer.configured_fields(db, settings, "stops", "defaults")
        overrides = transformer.configured_fields(db, settings, "stops", "overrides")
        transformer.insert_with_configuration(
            db, "stops", ("stop_id", "stop_name"),
            [{"stop_id": "s", "stop_name": "Source"}], defaults, overrides,
        )
        assert db.execute(
            "SELECT stop_id, stop_name, wheelchair_boarding, stop_desc, stop_code FROM gtfs_stops"
        ).fetchall() == [
            ("s", "Forced", 1, None, "Code")
        ]


@pytest.mark.parametrize("section", ["defaults", "overrides"])
@pytest.mark.parametrize("configured, message", [
    (None, "must be a mapping"),
    ({"stops": None}, "must be an entity mapping"),
    ({"stops": {"STOP_NAME": "Wrong case"}}, "unknown GTFS field"),
    ({"stops": {"missing": "x"}}, "unknown GTFS field"),
    ({"missing": {}}, "unknown GTFS entity"),
    ({"stops": {"stop_id": "x"}}, "id field"),
    ({"stops": {"parent_station": "x"}}, "id field"),
    ({"areas": {"area_id": "x"}}, "id field"),
    ({"locations": {"id": "x"}}, "unsupported GTFS entity"),
    ({"stops": {"stop_name": ["invalid"]}}, "scalar SQLite value"),
    ({"stops": {"stop_lat": float("nan")}}, "must be finite"),
    ({"stops": {"wheelchair_boarding": 2**63}}, "SQLite integer range"),
])
def test_invalid_configured_fields_are_rejected_even_for_other_entities(section, configured, message):
    with temporary_database() as db, pytest.raises(ConfigurationError, match=message):
        ExampleTransformer(()).configured_fields(db, {section: configured}, "agency", section)


def test_mapping_validation_distinguishes_keys_from_direction_and_limits_entities():
    transformer = ExampleTransformer(())
    with temporary_database() as db:
        assert transformer.configured_fields(
            db, {"overrides": {"trips": {"direction_id": 1}}}, "trips", "overrides"
        ) == {"direction_id": 1}
        assert transformer.configured_fields(
            db, {"overrides": {"stops": {"zone_id": "zone"}}}, "stops", "overrides"
        ) == {"zone_id": "zone"}
        for entity, field in (("trips", "shape_id"), ("stops", "stop_id"), ("stop_times", "pickup_type")):
            with pytest.raises(ConfigurationError):
                transformer.configured_fields(db, {"overrides": {entity: {field: 1}}}, entity, "overrides")
        with pytest.raises(ConfigurationError, match="unsupported GTFS entity"):
            transformer.configured_fields(db, {"defaults": {"shapes": {"shape_pt_lat": 1}}}, "shapes", "defaults")


def test_mapper_precedence_missing_values_types_and_last_row():
    with temporary_database() as db:
        db.execute("CREATE TABLE dino_trip (ID TEXT, NAME TEXT, NUMBER TEXT)")
        db.executemany("INSERT INTO dino_trip VALUES (?, ?, ?)", [
            ("1", "First", "0"), ("1", "Last", "1"), ("2", None, "2"),
        ])
        lookup = SourceLookup(db)
        mapper = FieldMapper(db, "trips", {
            "trip_short_name": "{trip.NAME}", "bikes_allowed": 2,
        }, {
            "trip_headsign": "To {trip.NAME}", "direction_id": "{trip.NUMBER}",
        }, {"trip": "trip"})
        first = mapper.apply({"trip_short_name": "Existing", "bikes_allowed": 0}, {
            "trip": lookup.last("trip", {"ID": "1"}),
        }, "trip 1")
        assert first == {
            "trip_short_name": "Existing", "bikes_allowed": 0, "trip_headsign": "To Last", "direction_id": 1,
        }
        missing = mapper.apply({"trip_short_name": None}, {
            "trip": lookup.last("trip", {"ID": "2"}),
        }, "trip 2")
        assert missing["trip_short_name"] is None
        assert missing["trip_headsign"] is None
        assert missing["direction_id"] == 2
        with pytest.raises(ConfigurationError, match="missing column"):
            FieldMapper(db, "trips", {}, {"trip_headsign": "{trip.MISSING}"}, {"trip": "trip"})
        with pytest.raises(InputError, match="invalid mapped value"):
            mapper.apply({}, {"trip": {"NAME": "Name", "NUMBER": "invalid"}}, "trip 3")
        mapper = FieldMapper(db, "trips", {"direction_id": "{trip.NUMBER}"}, {"direction_id": 0}, {"trip": "trip"})
        assert mapper.apply({}, {"trip": {"NUMBER": "invalid"}}, "trip 3")["direction_id"] == 0


@pytest.mark.parametrize("entity", ["agency", "stops", "routes", "trips", "notices"])
def test_every_non_key_column_accepts_generic_templates(entity):
    with temporary_database() as db:
        db.execute("CREATE TABLE dino_source (VALUE TEXT)")
        columns = [row[1] for row in db.execute("SELECT * FROM pragma_table_info(?)", ("gtfs_" + entity,))]
        fields = {
            field: "{source.VALUE}" for field in columns
            if field != "parent_station" and (not field.endswith("_id") or field == "direction_id")
        }
        configured = ExampleTransformer(()).configured_fields(
            db, {"overrides": {entity: fields}}, entity, "overrides"
        )
        mapper = FieldMapper(db, entity, {}, configured, {"source": "source"})
        values = mapper.apply({}, {"source": {"VALUE": "1"}}, "source")
        assert set(values) == set(fields)
        assert all(value in ("1", 1) for value in values.values())


def test_field_templates_trim_source_values_and_report_invalid_braces():
    with temporary_database() as db:
        db.execute("CREATE TABLE dino_trip (NAME TEXT)")
        mapper = FieldMapper(db, "trips", {}, {"trip_headsign": "{trip.NAME}"}, {"trip": "trip"})
        assert mapper.apply({}, {"trip": {"NAME": " Destination "}}, "trip")["trip_headsign"] == "Destination"
        with pytest.raises(ConfigurationError, match=r"invalid overrides\.trips\.trip_headsign"):
            FieldMapper(db, "trips", {}, {"trip_headsign": "{trip.NAME"}, {"trip": "trip"})
