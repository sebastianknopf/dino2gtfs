"""Transform DINO footpaths, connections and interchanges into GTFS transfers."""
import logging
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from dino2gtfs.domain.errors import ConfigurationError, InputError
from dino2gtfs.domain.diagnostics import source_name
from dino2gtfs.transformers.base_transformer import (
    Row,
    SourceKey,
    TransformerBase,
    optional_source_value as _optional,
    required_source_value as _required,
    source_columns as _columns,
    source_rows as _rows,
)

LOGGER = logging.getLogger(__name__)

# GTFS fields written by this transformer; transfers have no ID, so there is no mapping table either
GTFS_FIELDS = (
    "from_stop_id", "to_stop_id", "from_route_id", "to_route_id", "from_trip_id", "to_trip_id",
    "transfer_type", "min_transfer_time",
)
# DINO columns of a footpath and a connection
FOOTPATH_KEY = ("VERSION", "ORIG_STOP_NR", "ORIG_STOP_AREA_NR", "DEST_STOP_NR", "DEST_STOP_AREA_NR", "TRANSFER_TIME")
CONNECTION_KEY = (
    "VERSION", "ORIG_DAY_ATTRIBUTE_NR", "ORIG_LINE_NR", "ORIG_LINE_DIR_NR", "ORIG_STOP_NR", "ORIG_STOP_AREA_NR",
    "DEST_DAY_ATTRIBUTE_NR", "DEST_LINE_NR", "DEST_LINE_DIR_NR", "DEST_STOP_NR", "DEST_STOP_AREA_NR",
)
INTERCHANGE_KEY = (
    "VERSION", "CONNECTION_NR", "FEEDER_LINE_NR", "FEEDER_DIR_NR", "FEEDER_STOP_NR", "FETCHER_LINE_NR",
    "FETCHER_DIR_NR", "FETCHER_STOP_NR", "SECURED_INTERCHANGE",
)
# GTFS transfer types; every connection is an in-seat transfer, whatever its CONNECTION_TYPE, every secured
# interchange is timed and every unsecured interchange is recommended
RECOMMENDED, TIMED, MINIMUM_TIME, IN_SEAT = 0, 1, 2, 4
# Longest wait between the arrival of a feeding trip and the departure of an in-seat continuation
DEFAULT_WAITING_MINUTES = 10
# stop_footpath.din PROPERTY of a blocked footpath
BLOCKED_PROPERTY = "7"

# A stop area inside one version: stop number and stop area number.
AreaKey = tuple[str, str, str]
# A visit of a trip at a stop: stop sequence, stop ID, arrival and departure in seconds after midnight.
Visit = tuple[int, str, int, int]


def _seconds(value: str, field: str, context: str) -> int:
    """Parse whole seconds."""
    try:
        return int(float(value))
    except ValueError as exc:
        raise InputError(f"{context}: invalid {field}: {value!r}") from exc


def _time(value: object) -> int | None:
    """Parse a GTFS time, which may exceed 24 hours, into seconds after midnight."""
    if not isinstance(value, str):
        return None

    hours, minutes, seconds = (int(part) for part in value.split(":"))
    return hours * 3600 + minutes * 60 + seconds


def _rank(version: str) -> tuple[int, str]:
    """Rank versions numerically where possible; the later version wins."""
    return (int(version), version) if version.isdigit() else (0, version)


class _ServiceDays:
    """Check whether two trips run on a common day according to their GTFS services."""

    def __init__(self, database: sqlite3.Connection) -> None:
        self._database = database
        self._services = dict(database.execute("SELECT trip_id, service_id FROM gtfs_trips"))
        self._days: dict[str, frozenset[int]] = {}
        self._shared: dict[tuple[str, str], bool] = {}

    def shared(self, first_trip: str, second_trip: str) -> bool:
        first, second = self._services.get(first_trip), self._services.get(second_trip)
        if first is None or second is None:
            return False

        if first == second:
            return bool(self._service(first))

        key = (first, second) if first <= second else (second, first)
        if key not in self._shared:
            self._shared[key] = not self._service(first).isdisjoint(self._service(second))

        return self._shared[key]

    def same_service(self, first_trip: str, second_trip: str) -> bool:
        """Check whether two trips reference the exact same GTFS service."""
        first, second = self._services.get(first_trip), self._services.get(second_trip)
        return first is not None and first == second

    def of(self, trip: str) -> frozenset[int]:
        """Find the active days of a trip as date ordinals."""
        service = self._services.get(trip)
        return self._service(service) if service is not None else frozenset()

    def _service(self, service_id: str) -> frozenset[int]:
        """Expand a service to its active days as date ordinals."""
        if service_id in self._days:
            return self._days[service_id]

        days: set[int] = set()
        for *weekdays, start, end in self._database.execute(
            "SELECT monday, tuesday, wednesday, thursday, friday, saturday, sunday, start_date, end_date "
            "FROM gtfs_calendar WHERE service_id = ?", (service_id,)
        ):
            first, last = datetime.strptime(start, "%Y%m%d").toordinal(), datetime.strptime(end, "%Y%m%d").toordinal()
            # Ordinal 1 is a Monday, so the weekday of an ordinal is (ordinal - 1) % 7
            days.update(day for day in range(first, last + 1) if weekdays[(day - 1) % 7])

        for day, exception in self._database.execute(
            "SELECT date, exception_type FROM gtfs_calendar_dates WHERE service_id = ?", (service_id,)
        ):
            ordinal = datetime.strptime(day, "%Y%m%d").toordinal()
            if exception == 1:
                days.add(ordinal)
            else:
                days.discard(ordinal)

        self._days[service_id] = frozenset(days)
        return self._days[service_id]


class TransfersTransformer(TransformerBase):
    """Create stop-to-stop transfers from footpaths and trip-to-trip transfers from connections."""

    def initialize(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        # Transfers have no GTFS ID, so no mapping table is needed
        pass

    def fingerprint_components(
        self, sources: Mapping[str, Mapping[str, object]], context: str
    ) -> tuple[str, ...]:
        raise NotImplementedError("transfers have no identity")

    def transform(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        # Step 0: transfers are only generated when the feature is enabled
        features = settings.get("features")
        if isinstance(features, Mapping) and features.get("transfers", True) is False:
            LOGGER.info("transfers feature disabled; no transfers generated")
            return

        # Step 1: read and validate the configuration
        defaults = self.configured_fields(database, settings, "transfers", "defaults")
        overrides = self.configured_fields(database, settings, "transfers", "overrides")

        options = settings.get("options")
        minutes = options.get("max_connection_waiting_time_minutes", DEFAULT_WAITING_MINUTES) if isinstance(
            options, Mapping
        ) else DEFAULT_WAITING_MINUTES
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or minutes < 0:
            raise ConfigurationError("options.max_connection_waiting_time_minutes must be a non-negative number")

        self._maximum_waiting = minutes * 60

        # Step 2: validate the DINO source tables; all of them are optional
        footpaths = bool(_columns(database, "stop_footpath", FOOTPATH_KEY, optional=True))
        connections = bool(_columns(database, "connection", CONNECTION_KEY, optional=True))
        interchanges = bool(_columns(database, "interchange_definition", INTERCHANGE_KEY, optional=True))
        if interchanges:
            # The validity of an interchange is optional
            _columns(database, "interchange_validity", ("VERSION", "CONNECTION_NR"), optional=True)

        if not footpaths and not connections and not interchanges:
            LOGGER.info(
                "none of stop_footpath.din, connection.din and interchange_definition.din found; "
                "no transfers generated"
            )
            return

        # Step 3: read the GTFS stops of each stop area and stop from the stop mapping and the GTFS trips from the
        # trip mapping
        self._read_stops(database)
        self._read_trips(database)

        # Step 4: expand the footpaths between stop areas to transfers between their boarding stops
        rows: list[Row] = []
        if footpaths:
            rows.extend(self._convert_footpaths(database))

        # Step 5: resolve the connections and interchanges to transfers between trips
        days = _ServiceDays(database)
        if connections:
            rows.extend(self._convert_connections(database, days))

        if interchanges:
            rows.extend(self._convert_interchanges(database, days))

        # Step 6: write the transfers; a transfer between the same stops and trips is written only once
        unique: dict[tuple[object, ...], Row] = {}
        for row in rows:
            unique.setdefault(
                (row["from_stop_id"], row["to_stop_id"], row["from_trip_id"], row["to_trip_id"]), row
            )

        self.insert_with_configuration(database, "transfers", GTFS_FIELDS, unique.values(), defaults, overrides)

        by_type = Counter(row["transfer_type"] for row in unique.values())
        interchanges = sum(
            row["from_trip_id"] is not None and row["transfer_type"] in (RECOMMENDED, TIMED)
            for row in unique.values()
        )
        
        LOGGER.info(
            "transformed DINO footpaths, connections and interchanges into %d GTFS transfers: "
            "%d interchanges, %d stop transfers and %d in-seat transfers",
            len(unique), interchanges,
            sum(row["from_trip_id"] is None for row in unique.values()),
            by_type[IN_SEAT],
        )

    # -- source reading ------------------------------------------------------------------------

    def _read_stops(self, database: sqlite3.Connection) -> None:
        """Read the mapped GTFS boarding stops of each stop area and the GTFS station and boarding stops of a stop."""
        self._stop_names: dict[tuple[str, str], str] = {}
        columns = {row[1].upper() for row in database.execute("SELECT * FROM pragma_table_info('dino_stop')")}
        if {"VERSION", "STOP_NR"}.issubset(columns):
            for _, row in _rows(database, "stop"):
                version = _optional(row, "VERSION")
                stop = _optional(row, "STOP_NR")
                if version is not None and stop is not None:
                    self._stop_names[(version, stop)] = source_name(row, "STOP_NAME", "STOP_NR")
        self._area_stops: dict[AreaKey, set[str]] = defaultdict(set)
        for version, stop, area, _, identifier in database.execute(
            "SELECT VERSION, STOP_ID, STOP_AREA_ID, STOPPING_POINT_NR, gtfs_id FROM map_stop_point_2_stops"
        ):
            self._area_stops[(version, stop, area)].add(identifier)

        self._stations: dict[tuple[str, str], str] = {}
        self._station_by_number: dict[str, str] = {}
        for version, stop, identifier in database.execute("SELECT VERSION, STOP_ID, gtfs_id FROM map_stop_2_stops"):
            self._stations[(version, stop)] = identifier
            self._station_by_number.setdefault(stop, identifier)

        # A DINO stop is a GTFS station; its boarding stops are all the child stops of that station
        self._children: dict[str, set[str]] = defaultdict(set)
        for identifier, parent in database.execute(
            "SELECT stop_id, parent_station FROM gtfs_stops WHERE parent_station IS NOT NULL"
        ):
            self._children[parent].add(identifier)

    def _station(self, version: str, stop: str) -> str | None:
        """Find the GTFS station of a stop; stops without a station in that version are looked up in any version."""
        return self._stations.get((version, stop)) or self._station_by_number.get(stop)

    def _boarding_stops(self, station: str) -> set[str]:
        """Find all boarding stops of a station; a station without boarding stops is used as it is."""
        return self._children.get(station) or {station}

    def _read_trips(self, database: sqlite3.Connection) -> None:
        """Read the GTFS trips by line, direction and optionally day attribute."""
        self._trips: dict[SourceKey, list[str]] = defaultdict(list)
        self._line_trips: dict[SourceKey, list[str]] = defaultdict(list)
        for version, line, direction, attribute, identifier in database.execute(
            "SELECT VERSION, LINE_NR, LINE_DIR_NR, DAY_ATTRIBUTE_NR, gtfs_id FROM map_trip_2_trips"
        ):
            self._trips[(version, line, direction, attribute)].append(identifier)
            self._line_trips[(version, line, direction)].append(identifier)

        # A day attribute is a set of days, which is usually wider than the attribute of a single trip (for example
        # "daily" for trips of "Monday to Friday")
        self._attribute_days: dict[tuple[str, str], set[int]] = defaultdict(set)
        self._attribute_trips: dict[tuple[str, str, str, str], list[str]] = {}
        if _columns(database, "day_type_calendar", ("VERSION", "DAY", "DAY_TYPE_NR"), optional=True) and _columns(
            database, "day_type_2_day_attribute", ("VERSION", "DAY_TYPE_NR", "DAY_ATTRIBUTE_NR"), optional=True
        ):
            attributes: dict[tuple[str, str], list[str]] = defaultdict(list)
            for version, day_type, attribute in database.execute(
                "SELECT VERSION, DAY_TYPE_NR, DAY_ATTRIBUTE_NR FROM dino_day_type_2_day_attribute"
            ):
                attributes[(version, day_type)].append(attribute)

            for version, day, day_type in database.execute(
                "SELECT VERSION, DAY, DAY_TYPE_NR FROM dino_day_type_calendar"
            ):
                for attribute in attributes.get((version, day_type), ()):
                    self._attribute_days[(version, attribute)].add(datetime.strptime(day, "%Y%m%d").toordinal())

    def _trips_of(
        self, days: "_ServiceDays", version: str, line: str, direction: str, attribute: str | None
    ) -> list[str]:
        """Find the trips of a line and direction that run on at least one day of a day attribute.

        Without a day attribute, all trips of the line are found. If the days of the attribute are unknown, only
        trips with exactly this day attribute are found.
        """
        if attribute is None:
            return self._line_trips.get((version, line, direction), [])

        attribute_days = self._attribute_days.get((version, attribute))
        if not attribute_days:
            return self._trips.get((version, line, direction, attribute), [])

        key = (version, line, direction, attribute)
        if key not in self._attribute_trips:
            self._attribute_trips[key] = [
                trip for trip in self._line_trips.get((version, line, direction), [])
                if not days.of(trip).isdisjoint(attribute_days)
            ]

        return self._attribute_trips[key]

    # -- footpaths -----------------------------------------------------------------------------

    def _convert_footpaths(self, database: sqlite3.Connection) -> list[Row]:
        """Expand each directed area-to-area footpath to every pair of boarding stops of the two areas."""
        # The same stop pair may be defined by several versions; the latest version wins
        winners: dict[tuple[str, str], tuple[tuple[int, str], Row]] = {}
        for rowid, row in _rows(database, "stop_footpath"):
            context = f"stop_footpath.din row {rowid}"
            version = _required(row, "VERSION", context)
            if _optional(row, "PROPERTY") == BLOCKED_PROPERTY:
                LOGGER.debug("%s: blocked footpath skipped", context)
                continue

            origin = (version, _required(row, "ORIG_STOP_NR", context), _required(row, "ORIG_STOP_AREA_NR", context))
            destination = (
                version, _required(row, "DEST_STOP_NR", context), _required(row, "DEST_STOP_AREA_NR", context)
            )
            missing = [area for area in (origin, destination) if not self._area_stops.get(area)]
            if missing:
                LOGGER.warning(
                    "%s: no GTFS stops for stop area %s; footpath skipped",
                    context, ", ".join(
                        repr(self._stop_names.get(area[:2], area[1])) for area in missing
                    ),
                )
                continue

            # An unknown (blank or negative) walking time still yields a recommended transfer
            time = _seconds(_required(row, "TRANSFER_TIME", context), "TRANSFER_TIME", context)
            transfer_type, minimum = (MINIMUM_TIME, time) if time >= 0 else (RECOMMENDED, None)
            for from_stop in sorted(self._area_stops[origin]):
                for to_stop in sorted(self._area_stops[destination]):
                    if from_stop == to_stop:
                        continue

                    key = (from_stop, to_stop)
                    if key not in winners or _rank(version) >= winners[key][0]:
                        winners[key] = (_rank(version), self._row(
                            from_stop, to_stop, None, None, transfer_type, minimum
                        ))

        return [row for _, row in winners.values()]

    # -- connections ---------------------------------------------------------------------------

    def _convert_connections(self, database: sqlite3.Connection, days: "_ServiceDays") -> list[Row]:
        """Pair the trips of each connection by line, direction, day attribute and time interval."""
        records: list[tuple[str, Row, SourceKey, SourceKey]] = []
        for rowid, row in _rows(database, "connection"):
            context = f"connection.din row {rowid}"
            version = _required(row, "VERSION", context)
            origin = (version, _required(row, "ORIG_STOP_NR", context), _required(row, "ORIG_STOP_AREA_NR", context))
            destination = (
                version, _required(row, "DEST_STOP_NR", context), _required(row, "DEST_STOP_AREA_NR", context)
            )
            missing = [area for area in (origin, destination) if not self._area_stops.get(area)]
            if missing:
                LOGGER.warning(
                    "%s: no GTFS stops for stop area %s; connection skipped",
                    context, ", ".join(
                        repr(self._stop_names.get(area[:2], area[1])) for area in missing
                    ),
                )
                continue

            records.append((context, row, origin, destination))

        # Read the stop times only of the trips and stops that the connections can refer to
        trips: dict[str, tuple[list[str], list[str]]] = {}
        stops: set[str] = set()
        for context, row, origin, destination in records:
            trips[context] = (
                self._trips_of(
                    days, origin[0], row["ORIG_LINE_NR"], row["ORIG_LINE_DIR_NR"], row["ORIG_DAY_ATTRIBUTE_NR"]
                ),
                self._trips_of(
                    days, origin[0], row["DEST_LINE_NR"], row["DEST_LINE_DIR_NR"], row["DEST_DAY_ATTRIBUTE_NR"]
                ),
            )
            stops |= self._area_stops[origin] | self._area_stops[destination]

        visits = self._read_visits(
            database, {trip for pair in trips.values() for group in pair for trip in group}, stops
        )

        transfers: dict[tuple[str, str, str, str], Row] = {}
        for context, row, origin, destination in records:
            origin_trips, destination_trips = trips[context]
            # Connections are in-seat transfers, which are only built between the last stop of the feeding trip and
            # the first stop of the next trip
            pairs, counts = self._pair_trips(
                visits, days, origin_trips, destination_trips, self._area_stops[origin], self._area_stops[destination],
                self._window(row, "ORIG", context), self._window(row, "DEST", context), self._maximum_waiting, True,
                require_same_service_id=True,
            )
            for from_stop, to_stop, from_trip, to_trip in pairs:
                transfers.setdefault((from_stop, to_stop, from_trip, to_trip), self._row(
                    from_stop, to_stop, from_trip, to_trip, IN_SEAT, None
                ))

            if not all(counts):
                LOGGER.warning("%s: no trips found for the connection; no transfer created", context)

        return list(transfers.values())

    # -- interchanges --------------------------------------------------------------------------

    def _convert_interchanges(self, database: sqlite3.Connection, days: "_ServiceDays") -> list[Row]:
        """Pair the trips of each interchange by line, direction, stop, day attribute and time window."""
        validities: dict[tuple[str, str], list[Row]] = defaultdict(list)
        if _columns(database, "interchange_validity", ("VERSION", "CONNECTION_NR"), optional=True):
            for rowid, row in _rows(database, "interchange_validity"):
                context = f"interchange_validity.din row {rowid}"
                validities[(_required(row, "VERSION", context), _required(row, "CONNECTION_NR", context))].append(row)

        records: list[tuple[str, Row, str, str, str, str]] = []
        for rowid, row in _rows(database, "interchange_definition"):
            context = f"interchange_definition.din row {rowid}"
            secured = _optional(row, "SECURED_INTERCHANGE")
            if secured not in ("0", "1"):
                LOGGER.debug("%s: interchange security is unknown; skipped", context)
                continue

            version = _required(row, "VERSION", context)
            feeder = (version, _required(row, "FEEDER_STOP_NR", context))
            fetcher = (version, _required(row, "FETCHER_STOP_NR", context))
            missing = [stop for stop in (feeder, fetcher) if self._station(*stop) is None]
            if missing:
                LOGGER.warning(
                    "%s: no GTFS station for stop %s; interchange skipped",
                    context, ", ".join(
                        repr(self._stop_names.get(stop, stop[1])) for stop in missing
                    ),
                )
                continue

            records.append((
                context, row, version, _required(row, "CONNECTION_NR", context),
                self._station(*feeder), self._station(*fetcher),
            ))

        # Each validity restricts the day attribute, the time window and the maximum duration of the interchange;
        # an interchange without validity is unrestricted
        plans: list[tuple[str, Row, str, str, list[str], list[str], tuple[int, int], int]] = []
        trips: set[str] = set()
        stops: set[str] = set()
        for context, row, version, number, feeder, fetcher in records:
            for validity in validities.get((version, number), [None]):
                attribute = _optional(validity, "DAY_ATTRIBUTE_NR") if validity else None
                feeder_trips = self._interchange_trips(
                    days, version, row, "FEEDER_LINE_NR", "FEEDER_DIR_NR", attribute
                )
                fetcher_trips = self._interchange_trips(
                    days, version, row, "FETCHER_LINE_NR", "FETCHER_DIR_NR", attribute
                )
                window, maximum = (0, 10 ** 9), self._maximum_waiting
                if validity:
                    window = self._validity_window(validity, context)
                    duration = _optional(validity, "INTERCHANGE_MAXIMUM_DURATION")
                    if duration:
                        maximum = _seconds(duration, "INTERCHANGE_MAXIMUM_DURATION", context)

                plans.append((context, row, feeder, fetcher, feeder_trips, fetcher_trips, window, maximum))
                trips.update(feeder_trips, fetcher_trips)

            stops |= self._boarding_stops(feeder) | self._boarding_stops(fetcher)

        visits = self._read_visits(database, trips, stops)

        transfers: dict[tuple[str, str, str, str], Row] = {}
        found: dict[str, list[int]] = {}
        for context, row, feeder, fetcher, feeder_trips, fetcher_trips, window, maximum in plans:
            # The feeder may be left and the fetcher boarded at any boarding stop of the stations and at any stop of
            # the trips
            pairs, counts = self._pair_trips(
                visits, days, feeder_trips, fetcher_trips, self._boarding_stops(feeder),
                self._boarding_stops(fetcher), window, window, maximum, False,
            )
            for _, _, from_trip, to_trip in pairs:
                key = (feeder, fetcher, from_trip, to_trip)
                transfer_type = TIMED if _optional(row, "SECURED_INTERCHANGE") == "1" else RECOMMENDED
                if key not in transfers or transfer_type == TIMED:
                    transfers[key] = self._row(
                        feeder, fetcher, from_trip, to_trip, transfer_type, None
                    )

            total = found.setdefault(context, [0, 0, 0, 0])
            for index, value in enumerate((*counts, len(feeder_trips), len(fetcher_trips))):
                total[index] += value

        for context, (arrivals, departures, feeders, fetchers) in found.items():
            if not arrivals or not departures:
                LOGGER.warning(
                    "%s: no trips found for the interchange (%d feeder and %d fetcher trips on the lines, "
                    "%d at the station in the time window and %d at the fetcher station); no transfer created",
                    context, feeders, fetchers, arrivals, departures,
                )

        return list(transfers.values())

    def _interchange_trips(
        self, days: "_ServiceDays", version: str, row: Row, line: str, direction: str, attribute: str | None
    ) -> list[str]:
        """Find the trips of a line and direction, restricted to a day attribute if there is one."""
        line_number, direction_number = _optional(row, line), _optional(row, direction)
        if line_number is None or direction_number is None:
            return []

        return self._trips_of(days, version, line_number, direction_number, attribute)

    @staticmethod
    def _validity_window(validity: Row, context: str) -> tuple[int, int]:
        """Read the validity time in seconds after midnight; a blank start is midnight and a blank end is open."""
        start, end = _optional(validity, "VALIDITY_START_TIME"), _optional(validity, "VALIDITY_END_TIME")
        return (
            _seconds(start, "VALIDITY_START_TIME", context) if start else 0,
            _seconds(end, "VALIDITY_END_TIME", context) if end else 10 ** 9,
        )

    # -- trip pairing --------------------------------------------------------------------------

    def _pair_trips(
        self, visits: Mapping[str, list[Visit]], days: "_ServiceDays", origin_trips: list[str],
        destination_trips: list[str], origin_stops: set[str], destination_stops: set[str],
        origin_window: tuple[int, int], destination_window: tuple[int, int], maximum: int, terminal: bool,
        require_same_service_id: bool = False,
    ) -> tuple[list[tuple[str, str, str, str]], tuple[int, int]]:
        """Connect every feeding trip to the first fetching trip that departs in time and shares a service day.

        Returns the pairs as (feeder stop, fetcher stop, feeder trip, fetcher trip) and the numbers of candidate
        feeder and fetcher trips. With terminal, the feeder must end and the fetcher must start in its stops.
        """
        arrivals = sorted(
            (visit[2], trip, visit[1])
            for trip in origin_trips
            if (visit := self._visit(trip, visits, origin_stops, True, terminal)) is not None
            and origin_window[0] <= visit[2] <= origin_window[1]
        )
        
        departures = sorted(
            (visit[3], trip, visit[1])
            for trip in destination_trips
            if (visit := self._visit(trip, visits, destination_stops, False, terminal)) is not None
            and destination_window[0] <= visit[3] <= destination_window[1]
        )

        # The pair is dropped silently when the first matching trip departs after the maximum (closed interval)
        pairs = []
        for arrival, from_trip, from_stop in arrivals:
            for departure, to_trip, to_stop in departures:
                if departure < arrival or to_trip == from_trip:
                    continue

                if require_same_service_id:
                    services_match = days.same_service(from_trip, to_trip) and days.shared(from_trip, to_trip)
                else:
                    services_match = days.shared(from_trip, to_trip)
                if not services_match:
                    continue

                if departure - arrival <= maximum:
                    pairs.append((from_stop, to_stop, from_trip, to_trip))
                break

        return pairs, (len(arrivals), len(departures))

    @staticmethod
    def _window(row: Mapping[str, object], prefix: str, context: str) -> tuple[int, int]:
        """Read a time interval in seconds after midnight; a blank bound is open."""
        bounds = []
        for field, fallback in ((f"{prefix}_TIME_INTERVAL_BEGIN", 0), (f"{prefix}_TIME_INTERVAL_END", 10 ** 9)):
            value = _optional(row, field)
            bounds.append(_seconds(value, field, context) if value else fallback)

        return bounds[0], bounds[1]

    def _read_visits(
        self, database: sqlite3.Connection, needed_trips: set[str], needed_stops: set[str]
    ) -> dict[str, list[Visit]]:
        """Read the stop times of the given trips at the given stops, and the first and last stop of the trips."""
        visits: dict[str, list[Visit]] = defaultdict(list)
        self._ends: dict[str, list[int]] = {}
        for trip, stop, arrival, departure, sequence in database.execute(
            "SELECT trip_id, stop_id, arrival_time, departure_time, stop_sequence FROM gtfs_stop_times "
            "ORDER BY trip_id, stop_sequence"
        ):
            if trip not in needed_trips:
                continue

            # First and last stop sequence of the trip, which in-seat transfers are bound to
            ends = self._ends.setdefault(trip, [sequence, sequence])
            ends[1] = sequence
            if stop in needed_stops:
                arrival_seconds, departure_seconds = _time(arrival), _time(departure)
                if arrival_seconds is not None and departure_seconds is not None:
                    visits[trip].append((sequence, stop, arrival_seconds, departure_seconds))

        return visits

    def _visit(self, trip: str, visits: Any, stops: set[str], last: bool, terminal: bool) -> Visit | None:
        """Find the last (or first) visit of the trip in the stops; if terminal, it must be the end of the trip."""
        sequence = self._ends[trip][1 if last else 0] if trip in self._ends else None
        matching = [
            visit for visit in visits.get(trip, ())
            if visit[1] in stops and (not terminal or visit[0] == sequence)
        ]
        if not matching:
            return None

        return matching[-1] if last else matching[0]

    @staticmethod
    def _row(
        from_stop: str, to_stop: str, from_trip: str | None, to_trip: str | None,
        transfer_type: int, minimum: int | None,
    ) -> Row:
        return {
            "from_stop_id": from_stop, "to_stop_id": to_stop, "from_route_id": None, "to_route_id": None,
            "from_trip_id": from_trip, "to_trip_id": to_trip, "transfer_type": transfer_type,
            "min_transfer_time": minimum,
        }
