"""Transform DINO fare information into GTFS fare fields."""
import logging
import sqlite3
from collections.abc import Mapping
from typing import Any

from dino2gtfs.domain.errors import CollisionError, ConfigurationError, InputError
from dino2gtfs.domain.field_mapping import FieldMapper, SourceLookup
from dino2gtfs.transformers.base_transformer import (
    TransformerBase, optional_source_value, source_columns, source_key, source_rows,
)

LOGGER = logging.getLogger(__name__)

TICKETING_FIELDS = {
    "web_url": ("ticketing_deep_link_web_attribute_name", "GtfsWebTicketingLinkUrl"),
    "android_intent_uri": ("ticketing_deep_link_android_attribute_name", "GtfsAndroidTicketingIntentUri"),
    "ios_universal_link_url": ("ticketing_deep_link_ios_attribute_name", "GtfsIosTicketingUniversalLinkUrl"),
}
LINE_KEY = ("VERSION", "LINE_NR", "STR_LINE_VAR", "LINE_DIR_NR")


def ticketing_attribute_names(options: Mapping[str, Any]) -> dict[str, str]:
    names = {}
    for field, (option, default) in TICKETING_FIELDS.items():
        name = options.get(option, default)
        if not isinstance(name, str) or not name.strip():
            raise ConfigurationError(f"options.{option} must be a non-empty string")
        names[field] = name
    
    return names


class FaresTransformer(TransformerBase):
    """Populate GTFS fare fields when fare extraction is enabled."""

    def initialize(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        pass

    def fingerprint_components(
        self, sources: Mapping[str, Mapping[str, object]], context: str
    ) -> tuple[str, ...]:
        return source_key(sources["fare_zone"], ("VERSION", "FARE_ZONE_NR"), context)

    def canonical_value(
        self, sources: Mapping[str, Mapping[str, object]], context: str,
        components: tuple[str, ...] | None = None,
    ) -> str:
        return ":".join(components or self.fingerprint_components(sources, context))

    def transform(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        features = settings.get("features", {})
        if not isinstance(features, Mapping):
            raise ConfigurationError("features must be a mapping")
        
        enabled = features.get("fares", False)
        if not isinstance(enabled, bool):
            raise ConfigurationError("features.fares must be a boolean")
        
        if not enabled:
            LOGGER.info("fares feature disabled; no fares generated")
            return

        options = settings.get("options", {})
        if not isinstance(options, Mapping):
            raise ConfigurationError("options must be a mapping")
        
        for option in ("extract_fares_v1", "extract_fares_v2", "extract_ticketing_deep_links"):
            if not isinstance(options.get(option, False), bool):
                raise ConfigurationError(f"options.{option} must be a boolean")
        
        if options.get("extract_fares_v1", False):
            self._transform_v1(database, settings)
        
        if options.get("extract_fares_v2", False):
            self._transform_v2(database, settings)

        if options.get("extract_ticketing_deep_links", False):
            self._transform_ticketing_deep_links(database, settings, options)
            self._exclude_ticketing_stops(database, options)

    def _exclude_ticketing_stops(self, database: sqlite3.Connection, options: Mapping[str, Any]) -> None:
        option = "ticketing_deep_link_exclude_stop_attribute_name"
        name = options.get(option, "GtfsExcludeStopFromTicketing")
        if not isinstance(name, str) or not name.strip():
            raise ConfigurationError(f"options.{option} must be a non-empty string")

        if not source_columns(
            database, "stop_attribute", ("VERSION", "STOP_NR", "ATT_SHORT_NAME", "ATT_VALUE"), optional=True
        ):
            return

        for rowid, row in source_rows(database, "stop_attribute"):
            if row.get("ATT_SHORT_NAME") == name and (optional_source_value(row, "ATT_VALUE") or "").strip() == "1":
                source_key(row, ("VERSION", "STOP_NR"), f"stop_attribute.din row {rowid}")

        database.execute(
            "WITH excluded_stations AS ("
            " SELECT DISTINCT m.gtfs_id FROM map_stop_2_stops AS m"
            " JOIN dino_stop_attribute AS a ON a.VERSION = m.VERSION AND a.STOP_NR = m.STOP_ID"
            " WHERE a.ATT_SHORT_NAME = ? AND TRIM(a.ATT_VALUE) = '1'"
            "), excluded_stops AS ("
            " SELECT gtfs_id AS stop_id FROM excluded_stations"
            " UNION SELECT s.stop_id FROM gtfs_stops AS s"
            " JOIN excluded_stations AS e ON s.parent_station = e.gtfs_id"
            ")"
            " UPDATE gtfs_stop_times SET ticketing_type = 1"
            " WHERE stop_id IN (SELECT stop_id FROM excluded_stops)",
            (name,),
        )
        
        LOGGER.info("applied ticketing exclusions from stop attributes")

    def _transform_ticketing_deep_links(
        self, database: sqlite3.Connection, settings: Mapping[str, Any], options: Mapping[str, Any]
    ) -> None:
        attribute_fields: dict[str, list[str]] = {}
        for field, name in ticketing_attribute_names(options).items():
            attribute_fields.setdefault(name, []).append(field)

        defaults = self.configured_fields(database, settings, "ticketing_deep_links", "defaults")
        overrides = self.configured_fields(database, settings, "ticketing_deep_links", "overrides")
        mapper = FieldMapper(database, "ticketing_deep_links", defaults, overrides, {
            "line": "line", "line_attribute": "line_attribute",
        })
        
        if not source_columns(
            database, "line_attribute", ("VERSION", "LINE_NR", "ATT_SHORT_NAME", "ATT_VALUE"), optional=True
        ):
            return
        
        source_columns(database, "line", LINE_KEY)

        attributes: dict[tuple[str, str], dict[str, object]] = {}
        last_attributes: dict[tuple[str, str], dict[str, object]] = {}
        for rowid, row in source_rows(database, "line_attribute"):
            matching_fields = attribute_fields.get(optional_source_value(row, "ATT_SHORT_NAME") or "")
            if matching_fields is None:
                continue
            
            context = f"line_attribute.din row {rowid}"
            key = source_key(row, ("VERSION", "LINE_NR"), context)
            for field in matching_fields:
                attributes.setdefault(key, {})[field] = optional_source_value(row, "ATT_VALUE")
            
            last_attributes[key] = row

        route_mappings: dict[tuple[str, ...], set[str]] = {}
        for *key, identifier in database.execute(
            "SELECT VERSION, LINE_NR, STR_LINE_VAR, LINE_DIR_NR, gtfs_id FROM map_line_2_routes"
        ):
            route_mappings.setdefault(tuple(key), set()).add(identifier)

        existing_ids = {row[0] for row in database.execute("SELECT ticketing_deep_link_id FROM gtfs_ticketing_deep_links")}
        links: dict[tuple[str | None, ...], str] = {}
        routes: dict[str, tuple[str | None, str]] = {}
        fields = tuple(TICKETING_FIELDS)
        for rowid, row in source_rows(database, "line"):
            context = f"line.din row {rowid}"
            key = source_key(row, LINE_KEY, context)
            if key[:2] not in attributes:
                continue
            
            identifiers = route_mappings.get(key, set())
            if not identifiers:
                LOGGER.warning("%s: no GTFS route mapping; ticketing link skipped", context)
                continue
            
            values = mapper.apply(
                {field: attributes[key[:2]].get(field) for field in fields},
                {"line": row, "line_attribute": last_attributes[key[:2]]}, context,
            )
            
            urls = tuple(
                str(int(value)) if isinstance(value, bool) else str(value) if value is not None else None
                for field in fields for value in (values[field],)
            )
            
            identifier = None
            if any(value is not None and value.strip() for value in urls):
                if urls not in links:
                    identifier = f"link:{len(links) + 1}"
                    if identifier in existing_ids:
                        raise CollisionError(f"{context}: identity collision in gtfs_ticketing_deep_links: {identifier!r}")
                    
                    links[urls] = identifier
                identifier = links[urls]
            else:
                LOGGER.warning("%s: ticketing attributes resolve to blank URLs; no link generated", context)

            for route in sorted(identifiers):
                previous = routes.get(route)
                if previous is not None and previous[0] != identifier:
                    LOGGER.warning(
                        "%s: conflicting ticketing links for merged route %r (previously %s); using last attributed line",
                        context, route, previous[1],
                    )
                
                routes[route] = (identifier, context)

        database.executemany(
            "INSERT INTO gtfs_ticketing_deep_links "
            "(ticketing_deep_link_id, web_url, android_intent_uri, ios_universal_link_url) VALUES (?, ?, ?, ?)",
            ((identifier, *urls) for urls, identifier in links.items()),
        )
        
        database.executemany(
            "UPDATE gtfs_routes SET ticketing_deep_link_id = ? WHERE route_id = ?",
            ((identifier, route) for route, (identifier, _) in routes.items()),
        )
        
        LOGGER.info("transformed %d unique ticketing links for %d routes", len(links), len(routes))

    def _transform_v1(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        defaults = self.configured_fields(database, settings, "stops", "defaults")
        overrides = self.configured_fields(database, settings, "stops", "overrides")
        mapper = FieldMapper(
            database, "stops",
            {key: value for key, value in defaults.items() if key == "zone_id"},
            {key: value for key, value in overrides.items() if key == "zone_id"},
            {"stop": "stop", "stop_point": "stop_point", "stop_place": "stop_point",
             "stop_area": "stop_area", "coordsys": "coordsys"},
        )
        
        stops = dict(source_rows(database, "stop"))
        point_sources = database.execute(
            "SELECT gtfs_id, stop_rowid, stop_point_rowid FROM map_stop_field_sources"
        ).fetchall()
        
        points = dict(source_rows(database, "stop_point")) if any(row[2] is not None for row in point_sources) else {}
        lookup = SourceLookup(database)
        updates = []
        for identifier, stop_rowid, point_rowid in point_sources:
            stop = stops[stop_rowid]
            point = points[point_rowid] if point_rowid is not None else None
            origin = point or stop
            area = None
            if "stop_area" in mapper.required_sources:
                area = lookup.last("stop_area", {
                    "VERSION": origin.get("VERSION"), "STOP_NR": origin.get("STOP_NR"),
                    **({"STOP_AREA_NR": point.get("STOP_AREA_NR")} if point else {}),
                })
            
            coordsys = (
                lookup.last("coordsys", {"VERSION": origin.get("VERSION")})
                if "coordsys" in mapper.required_sources else None
            )
            
            values = mapper.apply(
                {"zone_id": optional_source_value(stop, "FARE_ZONE1_NR")},
                {"stop": stop, "stop_point": point, "stop_place": point, "stop_area": area, "coordsys": coordsys},
                f"stop.din row {stop_rowid}",
            )
            
            updates.append((values["zone_id"], identifier))

        database.executemany("UPDATE gtfs_stops SET zone_id = ? WHERE stop_id = ?", updates)
        LOGGER.info("updated fare zones for %d GTFS stops", len(updates))

    def _transform_v2(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        defaults = self.configured_fields(database, settings, "areas", "defaults")
        overrides = self.configured_fields(database, settings, "areas", "overrides")
        template = self.make_id_template(settings, "areas", {"fare_zone": "fare_zone.din"})
        columns = source_columns(
            database, "fare_zone", ("VERSION", "FARE_ZONE_NR", "FARE_ZONE_TYPE")
        )
        
        self.validate_template_fields(template, {"fare_zone": columns})
        source_columns(database, "stop", ("VERSION", "STOP_NR"))
        mapper = FieldMapper(database, "areas", defaults, overrides, {"fare_zone": "fare_zone"})

        areas: dict[str, tuple[dict[str, object], str]] = {}
        source_areas: set[tuple[str, str]] = set()
        for rowid, row in source_rows(database, "fare_zone"):
            zone_type = optional_source_value(row, "FARE_ZONE_TYPE")
            if zone_type is None or zone_type.strip() != "0":
                continue
            
            context = f"fare_zone.din row {rowid}"
            version, number = source_key(row, ("VERSION", "FARE_ZONE_NR"), context)
            identifier = self.render_id(template, {"fare_zone": row}, context)
            values = mapper.apply(
                {"area_name": optional_source_value(row, "FARE_ZONE_LONG_NAME")}, {"fare_zone": row}, context
            )
            
            values["area_id"] = identifier
            areas[number] = (values, context)
            source_areas.add((version, number))

        existing_ids = {row[0] for row in database.execute("SELECT area_id FROM gtfs_areas")}
        identifiers: dict[object, str] = {}
        for values, context in areas.values():
            identifier = values["area_id"]
            if identifier in existing_ids or identifier in identifiers:
                previous = identifiers.get(identifier, "existing area")
                raise CollisionError(f"{context}: identity collision in gtfs_areas: {identifier!r} ({previous})")
            
            identifiers[identifier] = context

        database.execute("CREATE TABLE map_fare_zone_2_areas (VERSION TEXT, FARE_ZONE_NR TEXT, gtfs_id TEXT)")
        database.execute(
            "CREATE TABLE map_stop_2_stop_areas "
            "(VERSION TEXT, STOP_ID TEXT, FARE_ZONE_NR TEXT, gtfs_area_id TEXT, gtfs_stop_id TEXT)"
        )
        self.insert_with_configuration(database, "areas", ("area_id", "area_name"),
                                       (values for values, _ in areas.values()), {}, {})
        database.executemany(
            "INSERT INTO map_fare_zone_2_areas (VERSION, FARE_ZONE_NR, gtfs_id) VALUES (?, ?, ?)",
            ((version, number, areas[number][0]["area_id"]) for version, number in sorted(source_areas)),
        )
        
        area_ids = {
            (version, number): identifier
            for version, number, identifier in database.execute(
                "SELECT VERSION, FARE_ZONE_NR, gtfs_id FROM map_fare_zone_2_areas"
            )
        }

        stations: dict[tuple[str, str], set[str]] = {}
        for version, number, identifier in database.execute(
            "SELECT VERSION, STOP_ID, gtfs_id FROM map_stop_2_stops"
        ):
            stations.setdefault((version, number), set()).add(identifier)
        
        memberships: set[tuple[str, str]] = set()
        mappings: set[tuple[str, str, str, str, str]] = set()
        missing: set[tuple[str, str]] = set()
        for rowid, row in source_rows(database, "stop"):
            context = f"stop.din row {rowid}"
            version, number = source_key(row, ("VERSION", "STOP_NR"), context)
            for index in range(1, 7):
                zone = optional_source_value(row, f"FARE_ZONE{index}_NR")
                if zone is None:
                    continue
                
                area_id = area_ids.get((version, zone))
                if area_id is None:
                    if (version, zone) not in missing:
                        LOGGER.warning("%s: no eligible fare zone for VERSION %r, FARE_ZONE_NR %r",
                                       context, version, zone)
                        missing.add((version, zone))
                    
                    continue
                
                for station_id in stations.get((version, number), set()):
                    memberships.add((area_id, station_id))
                    mappings.add((version, number, zone, area_id, station_id))

        existing = set(database.execute("SELECT area_id, stop_id FROM gtfs_stop_areas"))
        database.executemany(
            "INSERT INTO gtfs_stop_areas (area_id, stop_id) VALUES (?, ?)", sorted(memberships - existing)
        )
        
        database.executemany(
            "INSERT INTO map_stop_2_stop_areas (VERSION, STOP_ID, FARE_ZONE_NR, gtfs_area_id, gtfs_stop_id) "
            "VALUES (?, ?, ?, ?, ?)", sorted(mappings),
        )
        
        LOGGER.info("transformed %d fare zones into areas with %d station memberships", len(areas), len(memberships))
