"""Transform DINO trips and their timing patterns into GTFS trips and stop times."""
import bisect
import logging
import math
import re
import sqlite3
from collections.abc import Mapping
from typing import Any

from dino2gtfs.domain.diagnostics import INVALID_TRIP_DIRECTION, REPEATED_TRIP_GLOBAL_ID
from dino2gtfs.domain.errors import CollisionError, ConfigurationError, InputError
from dino2gtfs.domain.id_template import IdTemplate
from dino2gtfs.domain.haversine_function import EARTH_RADIUS, haversine
from dino2gtfs.domain.identity import UNSAFE_CHARACTERS, normalize_trip_id
from dino2gtfs.transformers.base_transformer import (
    Row,
    SourceKey,
    TransformerBase,
    optional_source_value as _optional,
    required_source_value as _required,
    source_columns as _columns,
    source_key as _source_key,
    source_rows as _rows,
)
from dino2gtfs.transformers.field_mapping import FieldMapper, SourceLookup

LOGGER = logging.getLogger(__name__)

# GTFS fields written by this transformer
TRIP_FIELDS = ("trip_id", "route_id", "service_id", "trip_headsign", "trip_short_name", "direction_id", "shape_id", "bikes_allowed")
STOP_TIME_FIELDS = (
    "trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence", "stop_headsign",
    "pickup_type", "drop_off_type", "shape_dist_traveled",
)
# GTFS bikes_allowed by trip.din BIKE_ALLOWED; any other value is unknown (0)
BIKES_ALLOWED = {"0": 2, "1": 1}
# DINO columns identifying a route (one direction of a line variant) and a trip (source mapping keys)
LINE_KEY = ("VERSION", "LINE_NR", "STR_LINE_VAR", "LINE_DIR_NR")
TRIP_KEY = (*LINE_KEY, "TRIP_ID")
SERVICE_CONSTRAINT_KEY = (*TRIP_KEY, "LINE_CONSEC_NR", "STOP_NR", "STOPPING_POINT_NR")
# DINO stopping point types without a stop time row: pass-through and operational stop
OMITTED_TYPES = (-1, 5)
# GTFS (pickup_type, drop_off_type) by DINO stopping point type; 3 is MUST_ARRANGE_WITH_DRIVER.
# Every other type (0, 4, unknown or blank) is a regular stop.
PICKUP_DROP_OFF = {1: (3, 3), 2: (1, 0), 3: (0, 1)}
# Column of vehicle_destination_text.din used as headsign
HEADSIGN_COLUMN = "VDT_TEXT_FRONT1"
# A route stop: LINE_CONSEC_NR, STOP_NR, STOPPING_POINT_NR and STOPPING_POINT_TYPE.
RouteStop = tuple[int, str, str, int]
# A coordinate: latitude and longitude.
Point = tuple[float, float]
# A timing pattern entry: travel time from the previous stop and dwell time in seconds.
Timing = tuple[int, int]


def _integer(value: str, name: str, context: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise InputError(f"{context}: invalid {name}: {value!r}") from exc


def _match_stops(points: list[Point], travelled: list[float], stops: list[Point]) -> list[float]:
    """Project the stops in order onto the shape and return their strictly increasing travelled meters.

    Every stop is projected perpendicularly onto every shape segment. The segments are then chosen for all
    stops together such that the distances never decrease and the total offset between the stops and the
    shape is minimal. This keeps loops and nearby stops apart. The distances are rounded like in the shapes.
    """
    meters = EARTH_RADIUS * math.pi / 180
    previous_alongs: list[float] = []
    prefix: list[tuple[float, int]] = []
    pointers: list[list[int]] = []
    final_alongs: list[list[float]] = []
    for position, (lat, lon) in enumerate(stops):
        scale = math.cos(math.radians(lat)) * meters
        planar = [((p_lon - lon) * scale, (p_lat - lat) * meters) for p_lat, p_lon in points]
        alongs: list[float] = []
        costs: list[float] = []
        for index in range(len(points) - 1):
            (ax, ay), (bx, by) = planar[index], planar[index + 1]
            dx, dy = bx - ax, by - ay
            squared = dx * dx + dy * dy
            ratio = min(max(-(ax * dx + ay * dy) / squared, 0.0), 1.0) if squared else 0.0
            along = round(travelled[index] + ratio * (travelled[index + 1] - travelled[index]), 3)
            alongs.append(max(along, alongs[-1]) if alongs else along)
            costs.append(math.hypot(ax + ratio * dx, ay + ratio * dy))

        predecessors = [-1] * len(alongs)
        if position:
            for index, along in enumerate(alongs):
                # Only predecessors with a smaller or equal distance are allowed, i.e. a prefix of the candidates
                count = bisect.bisect_right(previous_alongs, along)
                if count:
                    best, predecessors[index] = prefix[count - 1]
                    costs[index] += best
                else:
                    costs[index] = math.inf

        prefix = []
        for index, cost in enumerate(costs):
            prefix.append((cost, index) if not prefix or cost < prefix[-1][0] else prefix[-1])

        pointers.append(predecessors)
        final_alongs.append(alongs)
        previous_alongs = alongs

    _, index = prefix[-1]
    matched: list[float] = []
    for alongs, predecessors in zip(reversed(final_alongs), reversed(pointers)):
        matched.append(alongs[index])
        index = predecessors[index]

    # Stops projecting onto the same point (e.g. beyond a corner) still need strictly increasing distances
    result: list[float] = []
    for along in reversed(matched):
        result.append(round(max(along, result[-1] + 0.001), 3) if result else along)

    return result


def _time(seconds: int) -> str:
    """Format seconds after midnight as GTFS time; hours may exceed 24 for trips running over midnight."""
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


class TripsTransformer(TransformerBase):
    """Create trips and their stop times from DINO trips, routes and timing patterns."""

    def initialize(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        database.execute(
            "CREATE TABLE map_trip_2_trips "
            "(VERSION TEXT, LINE_NR TEXT, STR_LINE_VAR TEXT, LINE_DIR_NR TEXT, TRIP_ID TEXT, "
            "DAY_ATTRIBUTE_NR TEXT, RESTRICTION TEXT, gtfs_id TEXT)"
        )

    def fingerprint_components(
        self, sources: Mapping[str, Mapping[str, object]], context: str
    ) -> tuple[str, ...]:
        # The same DINO trip may run on several day attributes and restrictions
        trip = sources["trip"]
        restriction = _optional(trip, "RESTRICTION")
        return (
            *_source_key(trip, (*TRIP_KEY, "DAY_ATTRIBUTE_NR"), context),
            *((restriction,) if restriction else ()),
        )

    def canonical_value(
        self, sources: Mapping[str, Mapping[str, object]], context: str,
        components: tuple[str, ...] | None = None,
    ) -> str:
        return ":".join(components or self.fingerprint_components(sources, context))

    def transform(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        # Step 1: read and validate the configuration
        self._configure(database, settings)

        # Step 2: validate the DINO source tables
        trip_columns = _columns(database, "trip", (*TRIP_KEY, "TIMING_GROUP_NR", "DEPARTURE_TIME", "DAY_ATTRIBUTE_NR"))
        _columns(database, "route", (*LINE_KEY, "LINE_CONSEC_NR", "STOP_NR", "STOPPING_POINT_NR"))
        _columns(database, "timing_pattern", (*LINE_KEY, "LINE_CONSEC_NR", "TIMING_GROUP_NR", "TT_REL"))
        sources = {
            "trip": "trip", "line": "line", "route": "route", "timing_pattern": "timing_pattern",
            "trip_stop_time": "trip_stop_time", "service_constraint": "service_constraint",
            "trip_vdt": "trip_vdt", "vehicle_destination_text": "vehicle_destination_text",
        }
        
        self._lookup = SourceLookup(database)
        self._mapper = FieldMapper(database, "trips", self._defaults, self._overrides, sources)
        self._stop_time_mapper = FieldMapper(
            database, "stop_times", self._stop_time_defaults, self._stop_time_overrides, sources
        )
        if self._template is not None:
            self.validate_template_fields(self._template, {"trip": trip_columns})

        # Step 3: read the resolved route, service, shape and stop IDs from the mapping tables
        self._read_mappings(database)
        if self._shapes_enabled:
            self._read_shape_geometry(database)

        # Step 4: read route stops, timing patterns and trip specific dwell times
        self._read_route_stops(database)
        self._read_service_constraints(database)
        self._read_timings(database)
        self._read_trip_dwell_times(database)

        # Step 5: read the destination texts of trips and stops
        self._read_headsigns(database)

        # Step 6: convert the trips and derive their stop times
        existing_ids = {row[0] for row in database.execute("SELECT trip_id FROM gtfs_trips")}
        trips: list[Row] = []
        stop_times: list[Row] = []
        mappings: list[tuple[tuple[str | None, ...], str]] = []
        contexts: dict[str, str] = {}
        for rowid, row in _rows(database, "trip"):
            context = f"trip.din row {rowid}"
            key = _source_key(row, TRIP_KEY, context)
            identifier = self._identifier(row, context)
            if identifier in existing_ids:
                raise CollisionError(f"{context}: identity collision in gtfs_trips: {identifier!r} (existing trip and {context})")

            if identifier in contexts:
                if self._mode == "global":
                    raise CollisionError(REPEATED_TRIP_GLOBAL_ID.format(
                        context=context, global_id=identifier, previous=contexts[identifier]
                    ))
                raise CollisionError(
                    f"{context}: identity collision in gtfs_trips: {identifier!r} ({contexts[identifier]} and {context})"
                )

            contexts[identifier] = context
            converted = self._convert_trip(row, key, identifier, context)
            if converted is not None:
                trips.append(converted[0])
                stop_times.extend(converted[1])
                mappings.append(((*key, row["DAY_ATTRIBUTE_NR"], _optional(row, "RESTRICTION")), identifier))

        # Step 7: write trips, stop times and the trip mapping table
        self.insert_with_configuration(
            database, "trips", tuple(dict.fromkeys((*TRIP_FIELDS, *self._defaults, *self._overrides))), trips, {}, {}
        )
        
        self.insert_with_configuration(
            database, "stop_times",
            tuple(dict.fromkeys((*STOP_TIME_FIELDS, *self._stop_time_defaults, *self._stop_time_overrides))),
            stop_times, {}, {},
        )
        
        database.executemany(
            "INSERT INTO map_trip_2_trips "
            "(VERSION, LINE_NR, STR_LINE_VAR, LINE_DIR_NR, TRIP_ID, DAY_ATTRIBUTE_NR, RESTRICTION, gtfs_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ((*key, identifier) for key, identifier in mappings),
        )

        LOGGER.info(
            "transformed %d DINO trips into %d GTFS trips with %d stop times",
            len(contexts), len(trips), len(stop_times),
        )

    # -- configuration -------------------------------------------------------------------------

    def _configure(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        """Load defaults, overrides, ID mode and ID template."""
        self._defaults = self.configured_fields(database, settings, "trips", "defaults")
        self._overrides = self.configured_fields(database, settings, "trips", "overrides")
        self._stop_time_defaults = self.configured_fields(database, settings, "stop_times", "defaults")
        self._stop_time_overrides = self.configured_fields(database, settings, "stop_times", "overrides")

        features = settings.get("features")
        features = features if isinstance(features, Mapping) else {}
        self._shapes_enabled = features.get("shapes", True) is not False
        self._headsigns_enabled = features.get("headsigns", True) is not False
        if not self._headsigns_enabled:
            self._defaults.pop("trip_headsign", None)
            self._overrides.pop("trip_headsign", None)
            self._stop_time_defaults.pop("stop_headsign", None)
            self._stop_time_overrides.pop("stop_headsign", None)

        ids = settings.get("ids")
        if not isinstance(ids, Mapping) or not isinstance(ids.get("trips"), Mapping):
            raise ConfigurationError("ids.trips must be a mapping with mode")

        self._mode = ids["trips"].get("mode")
        if self._mode not in ("global", "template"):
            raise ConfigurationError("ids.trips.mode must be global or template")

        self._template: IdTemplate | None = None
        if self._mode == "template":
            self._template = self.make_id_template(settings, "trips", {"trip": "trip.din"})

    def _identifier(self, row: Row, context: str) -> str:
        """Build the GTFS trip ID from the global ID or the ID template, without whitespace or control characters."""
        if self._mode == "global":
            identifier = _required(row, "GLOBAL_ID", context)
        else:
            assert self._template is not None
            identifier = self.render_id(self._template, {"trip": row}, context)

        normalized = normalize_trip_id(identifier)
        if not normalized:
            raise InputError(f"{context}: trip ID is empty")

        return normalized

    # -- source reading ------------------------------------------------------------------------

    def _read_mappings(self, database: sqlite3.Connection) -> None:
        """Read the GTFS IDs of routes, services, shapes and stops, and the stop names, by their source keys."""
        self._route_ids: dict[SourceKey, str] = {
            tuple(row[:4]): row[4] for row in database.execute(
                "SELECT VERSION, LINE_NR, STR_LINE_VAR, LINE_DIR_NR, gtfs_id FROM map_line_2_routes"
            )
        }

        self._service_ids: dict[tuple[str, str, str | None], str] = {
            (row[0], row[1], row[2] or None): row[3] for row in database.execute(
                "SELECT VERSION, DAY_ATTRIBUTE_NR, RESTRICTION, gtfs_id FROM map_calendar_2_calendar"
            )
        }

        self._shape_ids: dict[SourceKey, str | None] = {
            tuple(row[:4]): row[4] for row in database.execute(
                "SELECT VERSION, LINE_NR, STR_LINE_VAR, LINE_DIR_NR, gtfs_id FROM map_route_2_shapes"
            )
        }

        self._point_ids: dict[SourceKey, set[str]] = {}
        for version, stop, _, point, identifier in database.execute(
            "SELECT VERSION, STOP_ID, STOP_AREA_ID, STOPPING_POINT_NR, gtfs_id FROM map_stop_point_2_stops"
        ):
            self._point_ids.setdefault((version, stop, point), set()).add(identifier)

        self._station_ids: dict[SourceKey, str] = {
            (row[0], row[1]): row[2] for row in database.execute(
                "SELECT VERSION, STOP_ID, gtfs_id FROM map_stop_2_stops"
            )
        }
        
        self._stop_names: dict[str, str] = {
            row[0]: row[1] for row in database.execute(
                "SELECT stop_id, stop_name FROM gtfs_stops WHERE stop_name IS NOT NULL AND TRIM(stop_name) <> ''"
            )
        }

    def _read_route_stops(self, database: sqlite3.Connection) -> None:
        """Read the ordered stops of each route with their cumulative distance."""
        self._route_stops: dict[SourceKey, list[RouteStop]] = {}
        for rowid, row in _rows(database, "route"):
            context = f"route.din row {rowid}"
            stop_type = _optional(row, "STOPPING_POINT_TYPE")
            self._route_stops.setdefault(_source_key(row, LINE_KEY, context), []).append((
                _integer(_required(row, "LINE_CONSEC_NR", context), "LINE_CONSEC_NR", context),
                _required(row, "STOP_NR", context), _required(row, "STOPPING_POINT_NR", context),
                int(stop_type) if stop_type is not None and re.fullmatch(r"-?\d+", stop_type.strip()) else 0,
            ))

        for stops in self._route_stops.values():
            stops.sort()

    def _read_service_constraints(self, database: sqlite3.Connection) -> None:
        """Read supported trip-specific boarding and alighting restrictions."""
        self._service_constraints: dict[SourceKey, set[str]] = {}
        required = (*SERVICE_CONSTRAINT_KEY, "SERVICE_INTERDICTION_CODE")
        if not _columns(database, "service_constraint", required, optional=True):
            return

        for rowid, row in _rows(database, "service_constraint"):
            context = f"service_constraint.din row {rowid}"
            code = (_optional(row, "SERVICE_INTERDICTION_CODE") or "").strip().upper()
            if code not in ("A", "E"):
                continue

            key = (
                *_source_key(row, TRIP_KEY, context),
                _integer(_required(row, "LINE_CONSEC_NR", context), "LINE_CONSEC_NR", context),
                _required(row, "STOP_NR", context),
                _required(row, "STOPPING_POINT_NR", context),
            )
            self._service_constraints.setdefault(key, set()).add(code)

    def _read_shape_geometry(self, database: sqlite3.Connection) -> None:
        """Read the shape points with their travelled meters, and the stop coordinates, for matching stops."""
        self._shape_points: dict[str, tuple[list[Point], list[float]]] = {}
        for shape_id, lat, lon in database.execute(
            "SELECT shape_id, shape_pt_lat, shape_pt_lon FROM gtfs_shapes ORDER BY shape_id, shape_pt_sequence"
        ):
            points, travelled = self._shape_points.setdefault(shape_id, ([], []))
            # Same accumulation and rounding as the shapes transformer
            distance = (travelled[-1] if travelled else 0.0) + (haversine(points[-1], (lat, lon)) if points else 0.0)
            points.append((lat, lon))
            travelled.append(distance)

        self._stop_positions: dict[str, Point] = {
            row[0]: (row[1], row[2]) for row in database.execute(
                "SELECT stop_id, stop_lat, stop_lon FROM gtfs_stops WHERE stop_lat IS NOT NULL AND stop_lon IS NOT NULL"
            )
        }
        self._stop_distances: dict[tuple[str, tuple[str, ...]], list[float | None]] = {}

    def _read_timings(self, database: sqlite3.Connection) -> None:
        """Read the travel and dwell times of each timing group and route position."""
        self._timings: dict[SourceKey, dict[int, Timing]] = {}
        for rowid, row in _rows(database, "timing_pattern"):
            context = f"timing_pattern.din row {rowid}"
            key = _source_key(row, (*LINE_KEY, "TIMING_GROUP_NR"), context)
            consecutive = _integer(_required(row, "LINE_CONSEC_NR", context), "LINE_CONSEC_NR", context)
            dwell = _optional(row, "STOPPING_TIME")
            self._timings.setdefault(key, {})[consecutive] = (
                _integer(_required(row, "TT_REL", context), "TT_REL", context),
                _integer(dwell, "STOPPING_TIME", context) if dwell is not None else 0,
            )

    def _read_trip_dwell_times(self, database: sqlite3.Connection) -> None:
        """Read the dwell times of single trips, which supersede the timing pattern."""
        self._trip_dwell: dict[SourceKey, dict[int, int]] = {}
        columns = _columns(
            database, "trip_stop_time", ("VERSION", "LINE_NR", "TRIP_ID", "LINE_CONSEC_NR"), optional=True
        )
        if "STOPPING_TIME" not in columns:
            return

        for rowid, row in _rows(database, "trip_stop_time"):
            context = f"trip_stop_time.din row {rowid}"
            dwell = _optional(row, "STOPPING_TIME")
            if dwell is None:
                continue

            key = _source_key(row, ("VERSION", "LINE_NR", "TRIP_ID"), context)
            consecutive = _integer(_required(row, "LINE_CONSEC_NR", context), "LINE_CONSEC_NR", context)
            self._trip_dwell.setdefault(key, {})[consecutive] = _integer(dwell, "STOPPING_TIME", context)

    def _read_headsigns(self, database: sqlite3.Connection) -> None:
        """Read the destination texts and the destination changes along each trip."""
        self._branches: dict[SourceKey, str] = {}
        self._texts: dict[SourceKey, Row] = {}
        self._trip_vdt: dict[SourceKey, list[tuple[int, str]]] = {}
        if not self._headsigns_enabled:
            return

        if _columns(database, "line", ("VERSION", "LINE_NR"), optional=True):
            for rowid, row in _rows(database, "line"):
                context = f"line.din row {rowid}"
                self._branches[_source_key(row, ("VERSION", "LINE_NR"), context)] = _optional(row, "BRANCH_NR") or ""

        # The branch of a destination text is optional; texts without branch are valid for every branch
        columns = _columns(database, "vehicle_destination_text", ("VERSION", "VDT_NR"), optional=True)
        for rowid, row in _rows(database, "vehicle_destination_text") if columns else ():
            context = f"vehicle_destination_text.din row {rowid}"
            branch = _optional(row, "BRANCH_NR") or ""
            self._texts[(*_source_key(row, ("VERSION",), context), branch, _required(row, "VDT_NR", context))] = row

        required = (*TRIP_KEY, "LINE_CONSEC_NR", "VDT_NR")
        if _columns(database, "trip_vdt", required, optional=True):
            for rowid, row in _rows(database, "trip_vdt"):
                context = f"trip_vdt.din row {rowid}"
                consecutive = _integer(_required(row, "LINE_CONSEC_NR", context), "LINE_CONSEC_NR", context)
                self._trip_vdt.setdefault(_source_key(row, TRIP_KEY, context), []).append(
                    (consecutive, _required(row, "VDT_NR", context))
                )

            for changes in self._trip_vdt.values():
                changes.sort()

    # -- conversion ----------------------------------------------------------------------------

    def _convert_trip(
        self, row: Row, key: SourceKey, identifier: str, context: str
    ) -> tuple[Row, list[Row]] | None:
        """Convert one DINO trip into a GTFS trip with its stop times, or None when it has no stop times."""
        version, direction = key[0], key[3]
        line_key = key[:4]

        # Resolve the route, service, shape and direction
        route_id = self._route_ids.get(line_key)
        if route_id is None:
            raise InputError(f"{context}: no GTFS route for the line of the trip in map_line_2_routes")

        restriction = _optional(row, "RESTRICTION")
        attribute = _required(row, "DAY_ATTRIBUTE_NR", context)
        service_id = self._service_ids.get((version, attribute, restriction))
        if service_id is None:
            raise InputError(
                f"{context}: no GTFS service for DAY_ATTRIBUTE_NR {attribute!r} and RESTRICTION "
                f"{restriction!r} in map_calendar_2_calendar"
            )

        shape_id = None
        if self._shapes_enabled:
            shape_id = self._shape_ids.get(line_key)
            if shape_id is None:
                LOGGER.warning("%s: trip %r has no shape", context, identifier)

        if direction not in ("1", "2"):
            raise InputError(INVALID_TRIP_DIRECTION.format(context=context, direction=direction))

        # Derive the stop times and the destination texts
        stops = self._route_stops.get(line_key)
        if not stops:
            raise InputError(f"{context}: route.din has no stops for the line of the trip")

        times = self._stop_times(row, key, stops, context)
        stop_rows = self._stop_rows(identifier, key, stops, times, context)
        if not stop_rows:
            LOGGER.warning("%s: trip %r has no stop times; skipped", context, identifier)
            return None

        if shape_id is not None:
            self._apply_distances(shape_id, stop_rows, context)

        trip_headsign = None
        if self._headsigns_enabled:
            destination = self._trip_destination(key, stops)
            source_headsign = self._headsign_text(destination)
            trip_headsign = source_headsign
            if trip_headsign is None:
                # Fall back to the name of the last stop
                trip_headsign = self._stop_names.get(stop_rows[-1]["stop_id"])

            # A stop headsign is only needed where the destination text differs from the trip's
            for stop in stop_rows:
                if stop["stop_headsign"] == source_headsign:
                    stop["stop_headsign"] = None

        sources = self._mapping_sources(row, key)
        trip = self._mapper.apply({
            "trip_id": identifier, "route_id": route_id, "service_id": service_id,
            "trip_headsign": trip_headsign, "trip_short_name": _optional(row, "TRAIN_NR"),
            "direction_id": int(direction) - 1, "shape_id": shape_id,
            "bikes_allowed": BIKES_ALLOWED.get((_optional(row, "BIKE_ALLOWED") or "").strip(), 0),
        }, sources, context)
        
        if isinstance(trip.get("trip_headsign"), str):
            trip["trip_headsign"] = UNSAFE_CHARACTERS.sub(" ", trip["trip_headsign"]).strip() or None
        
        return trip, [self._stop_time_mapper.apply(stop, sources, context) for stop in stop_rows]

    def _mapping_sources(self, trip: Row, key: SourceKey) -> dict[str, Row | None]:
        required = self._mapper.required_sources | self._stop_time_mapper.required_sources
        result: dict[str, Row | None] = {"trip": trip}
        line_keys = dict(zip(LINE_KEY, key[:4]))
        for table, keys in (
            ("line", {"VERSION": key[0], "LINE_NR": key[1]}),
            ("route", line_keys),
            ("timing_pattern", {**line_keys, "TIMING_GROUP_NR": trip.get("TIMING_GROUP_NR")}),
            ("trip_stop_time", {"VERSION": key[0], "LINE_NR": key[1], "TRIP_ID": key[4]}),
            ("service_constraint", dict(zip(TRIP_KEY, key))),
            ("trip_vdt", dict(zip(TRIP_KEY, key))),
        ):
            if table in required or (table in ("line", "trip_vdt") and "vehicle_destination_text" in required):
                result[table] = self._lookup.last(table, keys)
        
        if "vehicle_destination_text" in required:
            vdt = result.get("trip_vdt") or {}
            line = result.get("line") or {}
            text_keys = {"VERSION": key[0], "BRANCH_NR": line.get("BRANCH_NR") or "", "VDT_NR": vdt.get("VDT_NR")}
            columns = _columns(self._lookup.database, "vehicle_destination_text", (), optional=True)
            if "BRANCH_NR" not in columns:
                result["vehicle_destination_text"] = self._lookup.last(
                    "vehicle_destination_text", {"VERSION": key[0], "VDT_NR": vdt.get("VDT_NR")}
                )
            else:
                result["vehicle_destination_text"] = (
                    self._lookup.last("vehicle_destination_text", text_keys, ("BRANCH_NR",))
                    or self._lookup.last(
                        "vehicle_destination_text", {**text_keys, "BRANCH_NR": None}, ("BRANCH_NR",)
                    )
                )
        
        return result

    def _stop_times(
        self, row: Row, key: SourceKey, stops: list[RouteStop], context: str
    ) -> dict[int, tuple[int, int]]:
        """Derive arrival and departure seconds per route position from the start time and timing pattern."""
        start = _integer(_required(row, "DEPARTURE_TIME", context), "DEPARTURE_TIME", context)
        if start < 0:
            raise InputError(f"{context}: invalid DEPARTURE_TIME: {row['DEPARTURE_TIME']!r}")

        group = _required(row, "TIMING_GROUP_NR", context)
        timing = self._timings.get((*key[:4], group))
        if timing is None:
            raise InputError(f"{context}: timing_pattern.din has no entries for TIMING_GROUP_NR {group!r}")

        overrides = self._trip_dwell.get((key[0], key[1], key[4]), {})
        result: dict[int, tuple[int, int]] = {}
        departure = start
        for index, (consecutive, _, _, stop_type) in enumerate(stops):
            entry = timing.get(consecutive)
            if entry is None:
                raise InputError(
                    f"{context}: timing_pattern.din has no entry for LINE_CONSEC_NR {consecutive} "
                    f"of TIMING_GROUP_NR {group!r}"
                )

            travel, dwell = entry
            if travel < 0 and index and stop_type not in OMITTED_TYPES:
                raise InputError(
                    f"{context}: timing_pattern.din has no travel time for LINE_CONSEC_NR {consecutive} "
                    f"of TIMING_GROUP_NR {group!r}"
                )

            arrival = departure + max(travel, 0) if index else start
            departure = arrival + overrides.get(consecutive, dwell)
            result[consecutive] = (arrival, departure)

        return result

    def _stop_rows(
        self, identifier: str, key: SourceKey, stops: list[RouteStop], times: Mapping[int, tuple[int, int]],
        context: str,
    ) -> list[Row]:
        """Create the stop time rows of all passenger stops, renumbering the sequence after omitted stops."""
        changes = self._trip_vdt.get(key, [])
        branch = self._branches.get((key[0], key[1]))
        rows: list[Row] = []
        for consecutive, stop, point, stop_type in stops:
            if stop_type in OMITTED_TYPES:
                continue

            # Unlisted types are regular stops
            active = [vdt for position, vdt in changes if position <= consecutive]
            arrival, departure = times[consecutive]
            pickup, drop_off = PICKUP_DROP_OFF.get(stop_type, (0, 0))
            constraints = self._service_constraints.get((*key, consecutive, stop, point), set())
            if "A" in constraints:
                pickup = 1
            if "E" in constraints:
                drop_off = 1
            rows.append({
                "trip_id": identifier, "arrival_time": _time(arrival), "departure_time": _time(departure),
                "stop_id": self._stop_id(key[0], stop, point, context), "stop_sequence": len(rows) + 1,
                "stop_headsign": self._headsign_text(self._destination(key[0], branch or "", active[-1])) if active else None,
                "pickup_type": pickup, "drop_off_type": drop_off, "shape_dist_traveled": None,
            })

        return rows

    def _apply_distances(self, shape_id: str, stop_rows: list[Row], context: str) -> None:
        """Set shape_dist_traveled in meters by matching the stops in order onto the shape; cached per shape."""
        stop_ids = tuple(row["stop_id"] for row in stop_rows)
        cache_key = (shape_id, stop_ids)
        if cache_key not in self._stop_distances:
            geometry = self._shape_points.get(shape_id)
            distances: list[float | None] = [None] * len(stop_ids)
            if geometry is not None and len(geometry[0]) >= 2:
                positions = []
                for stop_id in stop_ids:
                    position = self._stop_positions.get(stop_id)
                    if position is None:
                        raise InputError(f"{context}: stop {stop_id!r} has no coordinates to match it onto its shape")

                    positions.append(position)

                distances = _match_stops(*geometry, positions)

            self._stop_distances[cache_key] = distances

        for row, distance in zip(stop_rows, self._stop_distances[cache_key]):
            row["shape_dist_traveled"] = distance

    def _destination(self, version: str, branch: str, number: str) -> Row | None:
        """Find a destination text by branch, falling back to texts without branch."""
        return self._texts.get((version, branch, number)) or self._texts.get((version, "", number))

    def _trip_destination(self, key: SourceKey, stops: list[RouteStop]) -> Row | None:
        """Use the destination text that is valid at the first passenger stop as the trip's destination."""
        first = next(stop[0] for stop in stops if stop[3] not in OMITTED_TYPES)
        active = [vdt for position, vdt in self._trip_vdt.get(key, []) if position <= first]
        branch = self._branches.get((key[0], key[1]), "")
        return self._destination(key[0], branch, active[-1]) if active else None

    @staticmethod
    def _headsign_text(destination: Row | None) -> str | None:
        text = _optional(destination, HEADSIGN_COLUMN) if destination else None
        return UNSAFE_CHARACTERS.sub(" ", text).strip() or None if text else None

    def _stop_id(self, version: str, stop: str, point: str, context: str) -> str:
        """Resolve the final stop ID of a route stop, falling back to the station for stopping point 0."""
        identifiers = self._point_ids.get((version, stop, point), set())
        if len(identifiers) > 1:
            raise InputError(
                f"{context}: stopping point {stop}:{point} of VERSION {version!r} is ambiguous across stop areas"
            )

        if identifiers:
            return next(iter(identifiers))

        station = self._station_ids.get((version, stop)) if point == "0" else None
        if station is None:
            raise InputError(
                f"{context}: stopping point {stop}:{point} of VERSION {version!r} has no final stop in the stop mappings"
            )

        return station
