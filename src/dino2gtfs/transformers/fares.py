"""Transform DINO fare information into GTFS fare fields."""
import logging
import sqlite3
from collections.abc import Mapping
from typing import Any

from dino2gtfs.domain.errors import CollisionError, ConfigurationError
from dino2gtfs.domain.field_mapping import FieldMapper, SourceLookup
from dino2gtfs.transformers.base_transformer import (
    TransformerBase, optional_source_value, source_columns, source_key, source_rows,
)

LOGGER = logging.getLogger(__name__)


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
        
        for option in ("extract_fares_v1", "extract_fares_v2"):
            if not isinstance(options.get(option, False), bool):
                raise ConfigurationError(f"options.{option} must be a boolean")
        
        if options.get("extract_fares_v1", False):
            self._transform_v1(database, settings)
        
        if options.get("extract_fares_v2", False):
            self._transform_v2(database, settings)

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
