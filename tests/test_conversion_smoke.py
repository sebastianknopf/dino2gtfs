from zipfile import ZipFile
from contextlib import closing
import csv
import io
import sqlite3
import pytest
from dino2gtfs.cli import main


def add_calendar(archive):
    archive.writestr("version.din", "VERSION;PERIOD_DATE_FROM;PERIOD_DATE_TO\n1;20260105;20260111\n")
    archive.writestr("day_type_calendar.din", "VERSION;DAY;DAY_TYPE_NR\n1;20260105;1\n1;20260106;1\n")
    archive.writestr("day_type_2_day_attribute.din", "VERSION;DAY_TYPE_NR;DAY_ATTRIBUTE_NR\n1;1;1\n")
    archive.writestr("day_attribute.din", "VERSION;DAY_ATTRIBUTE_NR;STR_DAY_ATTRIBUTE\n1;1;\n")


CALENDAR_IDS = (
    "  calendar:\n    mode: template\n    template: 'service:{gtfs.canonical}'\n"
    "  shapes:\n    mode: template\n    template: 'shape:{gtfs.canonical}'\n"
    "  trips:\n    mode: template\n    template: 'trip:{gtfs.canonical}'\n"
)


def add_route_stops(archive):
    archive.writestr(
        "route.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;LINE_CONSEC_NR;STOP_NR;STOPPING_POINT_NR;LENGTH\n"
    )
    archive.writestr(
        "timing_pattern.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;LINE_CONSEC_NR;TIMING_GROUP_NR;TT_REL\n"
    )
    archive.writestr(
        "trip.din",
        "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;TRIP_ID;TIMING_GROUP_NR;DEPARTURE_TIME;DAY_ATTRIBUTE_NR\n",
    )


def global_config(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        "defaults:\n  agency:\n    agency_url: https://example.org\n    agency_timezone: Europe/Berlin\n"
        "  routes:\n    route_type: 3\n"
        "mapping:\n  mode_of_transport:\n    3: 0\n"
        "ids:\n  agency:\n    mode: template\n    template: 'agency:{operator.OP_CODE}'\n"
        "  stops:\n    mode: global\n"
        "  routes:\n    mode: global\n" + CALENDAR_IDS
    )
    return config


def test_end_to_end_exports_agency(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = global_config(tmp_path)
    with ZipFile(source, "w") as archive:
        add_calendar(archive)
        add_route_stops(archive)
        archive.writestr("stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID;IS_RESPONSIBLE_STOP\n"
                                    "1;1;Test;S1;1\n1;2;External;S2;0\n")
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;1;Operator\n")
        archive.writestr("line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;MOT_NR;GLOBAL_ID;BRANCH_NR\n"
                                    "1;42;a;1;1;42;10;R;1\n")
        archive.writestr("means_of_transport_desc.din", "VERSION;MOT_NR;TMOT_NR\n1;10;3\n")
    assert main(["convert", "--profile", "dino212_default", "--config", str(config), "--input", str(source), "--output", str(destination)]) == 0
    with ZipFile(destination) as archive:
        assert b"agency:1,Operator,https://example.org,Europe/Berlin" in archive.read("agency.txt")
        stops = archive.read("stops.txt").splitlines()
        assert len(stops) == 3
        assert stops[1].startswith(b"S1,")
        assert stops[2].startswith(b"S2,")
        assert b"R,agency:1,42,,,0," in archive.read("routes.txt")


def test_end_to_end_exports_fare_zones(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = global_config(tmp_path)
    with config.open("a") as stream:
        stream.write(
            "features:\n  fares: true\n"
            "options:\n  extract_fares_v1: true\n"
            "overrides:\n  stops:\n    zone_id: 'zone-{stop.FARE_ZONE1_NR}'\n"
        )
    with ZipFile(source, "w") as archive:
        add_calendar(archive)
        add_route_stops(archive)
        archive.writestr(
            "stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID;FARE_ZONE1_NR\n"
            "1;1;Test;S1;12\n1;2;No zone;S2;\n"
        )
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;1;Operator\n")
        archive.writestr(
            "line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;GLOBAL_ID;BRANCH_NR\n"
            "1;42;a;1;1;42;R;1\n"
        )

    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination)]) == 0
    with ZipFile(destination) as archive, archive.open("stops.txt") as stream:
        rows = list(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")))
    assert {row["stop_id"]: row["zone_id"] for row in rows} == {"S1": "zone-12", "S2": ""}


def test_end_to_end_exports_fares_v2_areas_and_station_memberships(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = global_config(tmp_path)
    with config.open("a") as stream:
        stream.write(
            "  areas:\n    mode: template\n    template: 'zone-{fare_zone.FARE_ZONE_NR}'\n"
            "features:\n  fares: true\n"
            "options:\n  extract_fares_v2: true\n"
        )
    with ZipFile(source, "w") as archive:
        add_calendar(archive)
        add_route_stops(archive)
        archive.writestr(
            "stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID;FARE_ZONE1_NR;FARE_ZONE2_NR\n"
            "1;1;Test;S1;12;13\n"
        )
        archive.writestr(
            "stop_point.din", "VERSION;STOP_NR;STOP_AREA_NR;STOPPING_POINT_NR;GLOBAL_ID\n1;1;1;1;P1\n"
        )
        archive.writestr(
            "fare_zone.din", "VERSION;FARE_ZONE_NR;FARE_ZONE_LONG_NAME;FARE_ZONE_TYPE\n"
            "1;12;City;0\n1;13;Excluded;1\n"
        )
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;1;Operator\n")
        archive.writestr(
            "line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;GLOBAL_ID;BRANCH_NR\n"
            "1;42;a;1;1;42;R;1\n"
        )
    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination)]) == 0
    with ZipFile(destination) as archive:
        with archive.open("areas.txt") as stream:
            areas = list(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")))
        with archive.open("stop_areas.txt") as stream:
            memberships = list(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")))
    assert areas == [{"area_id": "zone-12", "area_name": "City"}]
    assert memberships == [{"area_id": "zone-12", "stop_id": "S1"}]


def test_end_to_end_exports_ticketing_deep_links(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = global_config(tmp_path)
    with config.open("a") as stream:
        stream.write(
            "features:\n  fares: true\n"
            "options:\n  extract_ticketing_deep_links: true\n"
            "  ticketing_deep_link_web_attribute_name: CustomWeb\n"
            "  ticketing_deep_link_android_attribute_name: CustomAndroid\n"
            "  ticketing_deep_link_ios_attribute_name: CustomIos\n"
            "overrides:\n  ticketing_deep_links:\n    ios_universal_link_url: 'https://ios.example'\n"
        )
    with ZipFile(source, "w") as archive:
        add_calendar(archive)
        add_route_stops(archive)
        archive.writestr("stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID\n1;1;Test;S1\n")
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;1;Operator\n")
        archive.writestr(
            "line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;GLOBAL_ID;BRANCH_NR\n"
            "1;42;a;1;1;42;R;1\n"
        )
        archive.writestr(
            "line_attribute.din", "VERSION;ATT_SHORT_NAME;ATT_VALUE;LINE_NR\n"
            "1;CustomWeb;https://web.example;42\n"
            "1;CustomAndroid;android://tickets;42\n"
            "1;CustomIos;https://ignored.example;42\n"
        )
    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination)]) == 0
    with ZipFile(destination) as archive:
        with archive.open("ticketing_deep_links.txt") as stream:
            links = list(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")))
        with archive.open("routes.txt") as stream:
            routes = list(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")))
    assert links == [{
        "ticketing_deep_link_id": "link:1", "web_url": "https://web.example",
        "android_intent_uri": "android://tickets", "ios_universal_link_url": "https://ios.example",
    }]
    assert routes[0]["ticketing_deep_link_id"] == "link:1"


def test_end_to_end_excludes_ticketing_for_station_and_children(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = global_config(tmp_path)
    with config.open("a") as stream:
        stream.write(
            "features:\n  fares: true\n  notices: false\n  shapes: false\n  transfers: false\n"
            "options:\n  extract_ticketing_deep_links: true\n"
            "  ticketing_deep_link_exclude_stop_attribute_name: NoTicket\n"
        )
    with ZipFile(source, "w") as archive:
        add_calendar(archive)
        archive.writestr(
            "stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID\n1;1;First;S1\n1;2;Second;S2\n"
        )
        archive.writestr(
            "stop_point.din", "VERSION;STOP_NR;STOP_AREA_NR;STOPPING_POINT_NR;GLOBAL_ID\n"
            "1;1;1;1;P1\n1;2;1;1;P2\n"
        )
        archive.writestr("stop_attribute.din", "VERSION;STOP_NR;ATT_SHORT_NAME;ATT_VALUE\n1;1;NoTicket;1\n")
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;1;Operator\n")
        archive.writestr(
            "line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;GLOBAL_ID;BRANCH_NR\n"
            "1;42;a;1;1;42;R;1\n"
        )
        archive.writestr(
            "route.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;LINE_CONSEC_NR;STOP_NR;STOPPING_POINT_NR\n"
            "1;42;a;1;1;1;1\n1;42;a;1;2;2;1\n"
        )
        archive.writestr(
            "timing_pattern.din",
            "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;LINE_CONSEC_NR;TIMING_GROUP_NR;TT_REL\n"
            "1;42;a;1;1;1;0\n1;42;a;1;2;1;60\n"
        )
        archive.writestr(
            "trip.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;TRIP_ID;TIMING_GROUP_NR;DEPARTURE_TIME;"
            "DAY_ATTRIBUTE_NR\n1;42;a;1;T1;1;3600;1\n"
        )
    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination)]) == 0
    with ZipFile(destination) as archive, archive.open("stop_times.txt") as stream:
        rows = list(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")))
    assert [(row["stop_id"], row["ticketing_type"]) for row in rows] == [("P1", "1"), ("P2", "")]


def test_end_to_end_generic_mappings(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = global_config(tmp_path)
    with config.open("a") as stream:
        stream.write(
            "  notices:\n    mode: template\n    template: 'notice:{gtfs.canonical}'\n"
            "  trip_segments:\n    mode: template\n    template: 'segment:{gtfs.canonical}'\n"
            "features:\n  shapes: false\n  transfers: false\n  notices: true\n"
            "overrides:\n"
            "  agency:\n    agency_phone: '{operator.OP_CODE}'\n"
            "  stops:\n    stop_desc: '{stop.STOP_NAME}'\n"
            "  routes:\n    route_desc: '{line.LINE_NR}'\n"
            "  trips:\n    trip_short_name: '{trip.TRIP_ID}'\n"
            "  stop_times:\n    timepoint: 1\n"
            "  notices:\n    display_text: 'Notice {notice.NOTICE}'\n"
        )
    with ZipFile(source, "w") as archive:
        add_calendar(archive)
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;1;Operator\n")
        archive.writestr("stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID\n1;1;Station;S1\n")
        archive.writestr(
            "stop_point.din", "VERSION;STOP_NR;STOP_AREA_NR;STOPPING_POINT_NR;GLOBAL_ID\n1;1;1;1;P1\n"
        )
        archive.writestr(
            "line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;GLOBAL_ID;BRANCH_NR\n"
            "1;42;a;1;1;42;R;1\n"
        )
        archive.writestr(
            "route.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;LINE_CONSEC_NR;STOP_NR;STOPPING_POINT_NR\n"
            "1;42;a;1;1;1;1\n"
        )
        archive.writestr(
            "timing_pattern.din",
            "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;LINE_CONSEC_NR;TIMING_GROUP_NR;TT_REL\n"
            "1;42;a;1;1;1;0\n"
        )
        archive.writestr(
            "trip.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;TRIP_ID;TIMING_GROUP_NR;DEPARTURE_TIME;"
            "DAY_ATTRIBUTE_NR\n1;42;a;1;T1;1;3600;1\n"
        )
        archive.writestr("notice.din", "VERSION;LINE_NR;NOTICE;NOTICE_TEXT\n1;42;N;Text\n")

    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination)]) == 0
    with ZipFile(destination) as archive:
        def rows(name):
            with archive.open(name + ".txt") as stream:
                return list(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")))

        assert rows("agency")[0]["agency_phone"] == "1"
        assert all(row["stop_desc"] == "Station" for row in rows("stops"))
        assert rows("routes")[0]["route_desc"] == "42"
        assert rows("trips")[0]["trip_short_name"] == "T1"
        assert rows("stop_times")[0]["timepoint"] == "1"
        assert rows("notices")[0]["display_text"] == "Notice N"


def test_end_to_end_ignores_unused_missing_ids_and_maps_station_id_collisions(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    database = tmp_path / "debug.db3"
    config = global_config(tmp_path)
    with ZipFile(source, "w") as archive:
        add_calendar(archive)
        add_route_stops(archive)
        archive.writestr("stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID\n1;1;Test;S1\n")
        archive.writestr(
            "stop_point.din",
            "VERSION;STOP_NR;STOP_AREA_NR;STOPPING_POINT_NR;SEGMENT_ID;GLOBAL_ID\n"
            "1;99;1;1;1;\n1;1;1;2;-1;S1\n",
        )
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;1;Operator\n")
        archive.writestr(
            "line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;GLOBAL_ID;BRANCH_NR\n"
            "1;42;a;1;1;42;R;1\n",
        )
    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination), "--database", str(database)]) == 0
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT stop_id, location_type FROM gtfs_stops").fetchall() == [("S1", 1)]
        assert connection.execute("SELECT * FROM map_stop_point_2_stops").fetchall() == [
            ("1", "1", "1", "2", "S1"),
        ]


@pytest.mark.parametrize("extract_incomplete_shapes", [False, True])
def test_end_to_end_trip_uses_segment_minus_one_point(tmp_path, extract_incomplete_shapes):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    database = tmp_path / "debug.db3"
    config = global_config(tmp_path)
    with config.open("a") as stream:
        stream.write(
            "input:\n  crs: EPSG:4326\noptions:\n  extract_incomplete_shapes: "
            f"{str(extract_incomplete_shapes).lower()}\n"
        )
    with ZipFile(source, "w") as archive:
        add_calendar(archive)
        archive.writestr(
            "stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID;STOP_POS_X;STOP_POS_Y\n"
            "1;1;First;S1;13;52\n1;2;Second;S2;13.01;52.01\n",
        )
        archive.writestr(
            "stop_point.din", "VERSION;STOP_NR;STOP_AREA_NR;STOPPING_POINT_NR;SEGMENT_ID;GLOBAL_ID\n"
            "1;1;1;1;-1;P1\n1;2;1;1;1;P2\n1;1;1;2;-1;\n",
        )
        archive.writestr(
            "route.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;LINE_CONSEC_NR;STOP_NR;STOPPING_POINT_NR;LENGTH\n"
            "1;42;a;1;1;1;1;0\n1;42;a;1;2;2;1;100\n",
        )
        archive.writestr(
            "timing_pattern.din",
            "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;LINE_CONSEC_NR;TIMING_GROUP_NR;TT_REL\n"
            "1;42;a;1;1;1;0\n1;42;a;1;2;1;60\n",
        )
        archive.writestr(
            "trip.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;TRIP_ID;TIMING_GROUP_NR;DEPARTURE_TIME;DAY_ATTRIBUTE_NR\n"
            "1;42;a;1;T1;1;3600;1\n",
        )
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;1;Operator\n")
        archive.writestr(
            "line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;GLOBAL_ID;BRANCH_NR\n"
            "1;42;a;1;1;42;R;1\n",
        )
    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination), "--database", str(database)]) == 0
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT stop_id FROM gtfs_stop_times ORDER BY stop_sequence").fetchall() == [
            ("P1",), ("P2",),
        ]
        assert connection.execute(
            "SELECT STOPPING_POINT_NR, gtfs_id FROM map_stop_point_2_stops WHERE STOP_ID = '1'"
        ).fetchall() == [("1", "P1")]
        shape_id = connection.execute("SELECT gtfs_id FROM map_route_2_shapes").fetchone()[0]
        assert (shape_id is not None) == extract_incomplete_shapes
        assert connection.execute("SELECT shape_id FROM gtfs_trips").fetchone() == (shape_id,)
        distances = connection.execute("SELECT shape_dist_traveled FROM gtfs_stop_times").fetchall()
        assert all((distance is not None) == extract_incomplete_shapes for (distance,) in distances)
    with ZipFile(destination) as archive:
        with archive.open("trips.txt") as stream:
            trips = list(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")))
        with archive.open("stop_times.txt") as stream:
            stop_times = list(csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")))
        assert [trip["shape_id"] for trip in trips] == [shape_id or ""]
        assert all(bool(stop["shape_dist_traveled"]) == extract_incomplete_shapes for stop in stop_times)


def test_default_conversion_retains_import_for_debugging(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = tmp_path / "config.yaml"
    database = tmp_path / "debug.db3"
    config.write_text(
        "input:\n  encoding: utf-8\n"
        "defaults:\n  agency:\n    agency_url: https://example.org\n    agency_timezone: UTC\n"
        "    agency_name: Fallback agency\n"
        "  routes:\n    route_type: 3\n    route_short_name: Fallback route\n"
        "  stops:\n    stop_name: Fallback stop\n"
        "overrides:\n  agency:\n    agency_timezone: Europe/Berlin\n"
        "  stops:\n    stop_desc: Configured description\n"
        "  routes:\n    route_long_name: Configured long name\n"
        "ids:\n  agency:\n    mode: template\n    template: 'operator-{operator.OP_CODE}'\n"
        "  stops:\n    mode: template\n    template: 'stop:{gtfs.canonical}'\n"
        "  routes:\n    mode: template\n    template: 'route-{line.LINE_NR}-{gtfs.route_type}'\n" + CALENDAR_IDS
    )
    with ZipFile(source, "w") as archive:
        add_calendar(archive)
        add_route_stops(archive)
        archive.writestr("stop.din", "VERSION;STOP_NR;STOP_NAME;IS_RESPONSIBLE_STOP\n1;1;Test;1\n")
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;1;Operator\n")
        archive.writestr("line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;BRANCH_NR\n1;42;a;1;1;42;1\n")
    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination), "--database", str(database)]) == 0
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT STOP_NR, STOP_NAME FROM dino_stop").fetchall() == [("1", "Test")]
        assert connection.execute("SELECT stop_id, stop_name FROM gtfs_stops").fetchall() == [
            ("stop:1:1", "Test")
        ]
        assert connection.execute("SELECT agency_id FROM gtfs_agency").fetchall() == [("operator-1",)]
        assert connection.execute("SELECT agency_name, agency_timezone FROM gtfs_agency").fetchall() == [
            ("Operator", "Europe/Berlin")
        ]
        assert connection.execute("SELECT stop_desc FROM gtfs_stops").fetchall() == [("Configured description",)]
        assert connection.execute("SELECT * FROM map_operator_2_agency").fetchall() == [("1", "1", "operator-1")]
        assert connection.execute("SELECT * FROM map_stop_2_stops").fetchall() == [("1", "1", "stop:1:1")]
        assert connection.execute("SELECT * FROM map_stop_point_2_stops").fetchall() == []
        assert connection.execute("SELECT route_id, agency_id, route_type FROM gtfs_routes").fetchall() == [
            ("route-42-3", "operator-1", 3)
        ]
        assert connection.execute("SELECT * FROM map_line_2_routes").fetchall() == [
            ("1", "42", "a", "1", "route-42-3")
        ]
        assert connection.execute("SELECT route_short_name, route_long_name FROM gtfs_routes").fetchall() == [
            ("42", "Configured long name")
        ]
    assert destination.exists()


def test_end_to_end_exports_fingerprint_agency_id(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    config = tmp_path / "config.yaml"
    config.write_text(
        "defaults:\n  agency:\n    agency_url: https://example.org\n    agency_timezone: UTC\n"
        "  routes:\n    route_type: 3\n"
        "ids:\n  agency:\n    mode: template\n    template: 'agency:{gtfs.fingerprint}'\n"
        "  stops:\n    mode: global\n"
        "  routes:\n    mode: template\n    template: 'route:{gtfs.fingerprint}'\n" + CALENDAR_IDS
    )
    with ZipFile(source, "w") as archive:
        add_calendar(archive)
        add_route_stops(archive)
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;A;Operator\n")
        archive.writestr("stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID;IS_RESPONSIBLE_STOP\n1;1;Test;S1;1\n")
        archive.writestr("line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;BRANCH_NR\n1;42;a;1;A;42;1\n")
    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination)]) == 0
    with ZipFile(destination) as archive:
        assert b"agency:ead76f8e70b5dd3b1a07a92c25c425b2b27198728862103d65c31c621e52a6aa,Operator" in archive.read("agency.txt")


def test_missing_global_stop_id_fails_and_rolls_back_conversion(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    database = tmp_path / "debug.db3"
    config = global_config(tmp_path)
    with ZipFile(source, "w") as archive:
        archive.writestr("operator.din", "OP_CODE;OP_LONG_NAME\nA;Operator\n")
        archive.writestr("stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID;IS_RESPONSIBLE_STOP\n1;1;Test;;1\n")
    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination), "--database", str(database)]) == 3
    assert not destination.exists()
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT count(*) FROM gtfs_agency").fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM gtfs_stops").fetchone() == (0,)


def test_missing_route_agency_rolls_back_all_transformations(tmp_path):
    source = tmp_path / "input.zip"
    destination = tmp_path / "output.zip"
    database = tmp_path / "debug.db3"
    config = global_config(tmp_path)
    with ZipFile(source, "w") as archive:
        archive.writestr("operator.din", "VERSION;OP_CODE;OP_LONG_NAME\n1;A;Operator\n")
        archive.writestr("stop.din", "VERSION;STOP_NR;STOP_NAME;GLOBAL_ID;IS_RESPONSIBLE_STOP\n1;1;Test;S1;1\n")
        archive.writestr("line.din", "VERSION;LINE_NR;STR_LINE_VAR;LINE_DIR_NR;OP_CODE;LINE_NAME;GLOBAL_ID\n"
                                    "1;42;a;1;B;42;R\n")
    assert main(["convert", "--profile", "dino212_default", "--config", str(config),
                 "--input", str(source), "--output", str(destination), "--database", str(database)]) == 3
    assert not destination.exists()
    with closing(sqlite3.connect(database)) as connection:
        for table in ("gtfs_agency", "gtfs_stops", "gtfs_routes"):
            assert connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
