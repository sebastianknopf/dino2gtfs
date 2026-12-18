import pytest

from dino2gtfs.domain.errors import ConfigurationError, InputError
from dino2gtfs.domain.id_template import IdTemplate


def test_id_template_supports_multiple_sources_and_computed_fields():
    template = IdTemplate(
        {"ids": {"routes": {"mode": "template", "template": "route:{{{line.LINE_NR}}}:{gtfs.route_type}"}}},
        "routes", {"line": "line.din", "gtfs": "GTFS context"},
    )
    template.validate_fields({"line": ["line_nr"], "gtfs": ["route_type"]})
    assert template.render({"line": {"LINE_NR": "42"}, "gtfs": {"route_type": "3"}}, "line.din row 1") == "route:{42}:3"


def test_id_template_reports_missing_fields_and_values():
    template = IdTemplate(
        {"ids": {"routes": {"mode": "template", "template": "{line.LINE_NR}:{gtfs.route_type}"}}},
        "routes", {"line": "line.din", "gtfs": "GTFS context"},
    )
    with pytest.raises(InputError, match=r"GTFS context is missing column.*gtfs.route_type"):
        template.validate_fields({"line": ["LINE_NR"], "gtfs": []})
    with pytest.raises(InputError, match=r"line.din row 2: gtfs.route_type is required"):
        template.render({"line": {"LINE_NR": "1"}, "gtfs": {"route_type": ""}}, "line.din row 2")


def test_id_template_rejects_unavailable_namespace():
    with pytest.raises(ConfigurationError, match=r"ids.routes.template"):
        IdTemplate({"ids": {"routes": {"mode": "template", "template": "{trip.TRIP_ID}"}}},
                   "routes", {"line": "line.din"})


def test_optional_template_field_does_not_relax_other_fields_or_allow_empty_ids():
    settings = {"ids": {"routes": {"mode": "template", "template": "{line.LINE_NR}:{line.op_code}"}}}
    template = IdTemplate(settings, "routes", {"line": "line.din"})
    assert template.render(
        {"line": {"LINE_NR": "42"}}, "line.din row 1", optional_fields=(("line", "OP_CODE"),)
    ) == "42:"
    with pytest.raises(InputError, match="line.LINE_NR is required"):
        template.render({"line": {}}, "line.din row 1", optional_fields=(("line", "OP_CODE"),))
    empty = IdTemplate(
        {"ids": {"routes": {"mode": "template", "template": "{line.OP_CODE}"}}}, "routes", {"line": "line.din"}
    )
    with pytest.raises(InputError, match="produced an empty ID"):
        empty.render({"line": {}}, "line.din row 1", optional_fields=(("line", "OP_CODE"),))


def test_id_templates_preserve_source_whitespace_and_report_invalid_braces():
    settings = {"ids": {"routes": {"mode": "template", "template": "{line.LINE_NR}"}}}
    template = IdTemplate(settings, "routes", {"line": "line.din"})
    assert template.render({"line": {"LINE_NR": " 42 "}}, "line.din row 1") == " 42 "
    settings["ids"]["routes"]["template"] = "{line.LINE_NR"
    with pytest.raises(ConfigurationError, match=r"invalid ids\.routes\.template"):
        IdTemplate(settings, "routes", {"line": "line.din"})
