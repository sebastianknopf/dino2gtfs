"""Transform DINO notices and their assignments into GTFS notices, notice assignments and trip segments."""
import logging
import sqlite3
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from dino2gtfs.domain.diagnostics import NOTICE_MISSING_TEXT, NOTICE_TRUNCATED
from dino2gtfs.domain.errors import CollisionError, ConfigurationError, InputError
from dino2gtfs.transformers.base_transformer import (
    TransformerBase,
    optional_source_value as _optional,
    required_source_value as _required,
    source_columns as _columns,
    source_key as _source_key,
    source_rows as _rows,
)
from dino2gtfs.transformers.trips import OMITTED_TYPES
from dino2gtfs.transformers.field_mapping import FieldMapper, SourceLookup

LOGGER = logging.getLogger(__name__)

# GTFS fields written by this transformer
NOTICE_FIELDS = ("notice_id", "display_text")
ASSIGNMENT_FIELDS = ("notice_id", "table_name", "record_id")
SEGMENT_FIELDS = ("trip_segment_id", "trip_id", "from_stop_sequence", "to_stop_sequence")
# Longest display text allowed by GTFS
MAXIMUM_TEXT_LENGTH = 250
# DINO columns identifying a route and a trip
ROUTE_KEY = ("VERSION", "LINE_NR", "STR_LINE_VAR", "LINE_DIR_NR")
TRIP_KEY = (*ROUTE_KEY, "TRIP_ID")
# DINO columns of a trip referencing notices
TRIP_NOTICES = ("NOTICE", "NOTICE_2", "NOTICE_3", "NOTICE_4", "NOTICE_5")
# Virtual source of the trip segment ID template
SEGMENT_KEY = ("TRIP_ID", "FROM_STOP_SEQUENCE", "TO_STOP_SEQUENCE")

# A notice: version, line number (None for notices of all lines) and notice code.
NoticeKey = tuple[str, str | None, str]
# A notice assignment: notice ID, GTFS table name and GTFS record ID.
Assignment = tuple[str, str, str]


def _integer(value: object, name: str, context: str) -> int:
    try:
        return int(str(value).strip())
    except ValueError as exc:
        raise InputError(f"{context}: invalid {name}: {value!r}") from exc


def _runs(sequences: set[int]) -> list[tuple[int, int]]:
    """Split stop sequences into runs of consecutive stops, returned as (first, last)."""
    runs: list[tuple[int, int]] = []
    for sequence in sorted(sequences):
        if runs and runs[-1][1] + 1 == sequence:
            runs[-1] = (runs[-1][0], sequence)
        else:
            runs.append((sequence, sequence))

    return runs


class NoticesTransformer(TransformerBase):
    """Create notices per version, line and code and assign them to trips and trip segments."""

    def initialize(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        database.execute(
            "CREATE TABLE map_notices_2_notices (VERSION TEXT, LINE_NR TEXT, NOTICE TEXT, gtfs_id TEXT)"
        )

    def fingerprint_components(
        self, sources: Mapping[str, Mapping[str, object]], context: str
    ) -> tuple[str, ...]:
        if "trip_segment" in sources:
            return _source_key(sources["trip_segment"], SEGMENT_KEY, context)

        # The line number is empty for notices of all lines
        notice = sources["notice"]
        return (
            _required(notice, "VERSION", context), _optional(notice, "LINE_NR") or "",
            _required(notice, "NOTICE", context),
        )

    def canonical_value(
        self, sources: Mapping[str, Mapping[str, object]], context: str,
        components: tuple[str, ...] | None = None,
    ) -> str:
        return ":".join(components or self.fingerprint_components(sources, context))

    def transform(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        # Step 0: notices are only generated when the feature is enabled
        features = settings.get("features")
        if not isinstance(features, Mapping) or features.get("notices", False) is not True:
            LOGGER.info("notices feature disabled; no notices generated")
            return

        # Step 1: read and validate the configuration
        defaults = self.configured_fields(database, settings, "notices", "defaults")
        overrides = self.configured_fields(database, settings, "notices", "overrides")

        ids = settings.get("ids")
        for entity in ("notices", "trip_segments"):
            if not isinstance(ids, Mapping) or not isinstance(ids.get(entity), Mapping):
                raise ConfigurationError(f"ids.{entity} must be a mapping with mode")

            if ids[entity].get("mode") != "template":
                raise ConfigurationError(f"ids.{entity}.mode must be template")

        template = self.make_id_template(settings, "notices", {"notice": "notice.din"})
        self._segment_template = self.make_id_template(settings, "trip_segments", {"trip_segment": "trip segment"})

        # Step 2: validate the DINO source tables
        notice_columns = _columns(database, "notice", ("VERSION", "NOTICE", "NOTICE_TEXT"))
        self.validate_template_fields(template, {"notice": notice_columns})
        self.validate_template_fields(self._segment_template, {"trip_segment": SEGMENT_KEY})
        trip_columns = _columns(database, "trip", TRIP_KEY, optional=True)
        string_columns = _columns(
            database, "notice_str", (*TRIP_KEY, "LINE_CONSEC_NR", "HINW_STR_CODE"), optional=True
        )
        if string_columns:
            _columns(database, "route", (*ROUTE_KEY, "LINE_CONSEC_NR"))
        
        self._lookup = SourceLookup(database)
        self._mapper = FieldMapper(database, "notices", defaults, overrides, {
            "notice": "notice", "notice_str": "notice_str", "trip": "trip", "route": "route",
        })

        # Step 3: convert the notices
        notices = self._convert_notices(database, template)

        # Step 4: assign the notices to trips and trip segments
        self._read_trips(database)
        assignments: set[Assignment] = set()
        if trip_columns:
            assignments |= self._assign_trips(database, trip_columns)

        segments: dict[tuple[str, int, int], str] = {}
        if string_columns:
            assignments |= self._assign_segments(database, segments)

        # Step 5: write the notices, trip segments, notice assignments and the notice mapping table
        self.insert_with_configuration(
            database, "notices", NOTICE_FIELDS,
            ({"notice_id": identifier, "display_text": text} for identifier, text in notices.values()),
            {}, {},
        )
        self.insert_with_configuration(
            database, "trip_segments", SEGMENT_FIELDS,
            (
                {"trip_segment_id": identifier, "trip_id": trip, "from_stop_sequence": first, "to_stop_sequence": last}
                for (trip, first, last), identifier in segments.items()
            ), {}, {},
        )
        self.insert_with_configuration(
            database, "notice_assignments", ASSIGNMENT_FIELDS,
            (
                {"notice_id": notice, "table_name": table, "record_id": record}
                for notice, table, record in sorted(assignments)
            ), {}, {},
        )
        database.executemany(
            "INSERT INTO map_notices_2_notices (VERSION, LINE_NR, NOTICE, gtfs_id) VALUES (?, ?, ?, ?)",
            ((key[0], key[1] or "", key[2], identifier) for key, (identifier, _) in notices.items()),
        )

        LOGGER.info(
            "transformed %d DINO notices into GTFS notices with %d assignments and %d trip segments",
            len(notices), len(assignments), len(segments),
        )

    def _convert_notices(self, database: sqlite3.Connection, template: Any) -> dict[NoticeKey, tuple[str, str]]:
        """Convert the notices, which are identified by version, line number and notice code."""
        existing_ids = {row[0] for row in database.execute("SELECT notice_id FROM gtfs_notices")}
        notices: dict[NoticeKey, tuple[str, str]] = {}
        contexts: dict[NoticeKey, str] = {}
        identifiers: dict[str, str] = {}
        records = list(_rows(database, "notice"))
        last_rows = {
            (row.get("VERSION"), _optional(row, "LINE_NR"), row.get("NOTICE")): row
            for _, row in records
        }
       
        related: dict[str, dict[tuple[object, ...], dict[str, object]]] = {"trip": {}, "notice_str": {}}
        required = self._mapper.required_sources
        for table, fields in (("trip", TRIP_NOTICES), ("notice_str", ("HINW_STR_CODE",))):
            if not (table in required or "route" in required):
                continue
            
            if not _columns(database, table, (), optional=True):
                continue
            
            for _, source in _rows(database, table):
                for field in fields:
                    code = _optional(source, field)
                    if code is None:
                        continue
                    
                    specific = (source.get("VERSION"), _optional(source, "LINE_NR"), code)
                    general = (source.get("VERSION"), None, code)
                    target = specific if specific in last_rows else general
                    if target in last_rows:
                        related[table][target] = source
        
        for rowid, row in records:
            context = f"notice.din row {rowid}"
            key = (_required(row, "VERSION", context), _optional(row, "LINE_NR"), _required(row, "NOTICE", context))
            text = _optional(row, "NOTICE_TEXT")
            source = last_rows[key]
            notice_str = related["notice_str"].get(key)
            trip = related["trip"].get(key)
            route_source = notice_str or trip
            route = self._lookup.last(
                "route", {field: route_source.get(field) for field in ROUTE_KEY}
            ) if route_source and "route" in required else None
            values = self._mapper.apply({"display_text": text}, {
                "notice": source, "notice_str": notice_str, "trip": trip, "route": route,
            }, context)
            
            text = values["display_text"]
            if text is not None and not isinstance(text, str):
                raise InputError(f"{context}: display_text must be a string")
            
            if isinstance(text, str) and not text.strip():
                text = None
            
            if text is None:
                if "display_text" in self._mapper.overrides:
                    raise InputError(f"{context}: overrides.notices.display_text produced a blank required value")
                
                LOGGER.warning("%s", NOTICE_MISSING_TEXT.format(context=context, key=key))
                continue

            if len(text) > MAXIMUM_TEXT_LENGTH:
                LOGGER.warning("%s", NOTICE_TRUNCATED.format(
                    context=context, key=key, length=len(text), maximum=MAXIMUM_TEXT_LENGTH
                ))
                
                text = text[:MAXIMUM_TEXT_LENGTH]

            if key in notices:
                if notices[key][1] != text:
                    LOGGER.warning(
                        "%s: notice %r has a different text than %s; text ignored", context, key, contexts[key]
                    )

                continue

            identifier = self.render_id(template, {"notice": row}, context)
            if identifier in existing_ids:
                raise CollisionError(
                    f"{context}: identity collision in gtfs_notices: {identifier!r} (existing notice and {context})"
                )

            if identifier in identifiers:
                raise CollisionError(
                    f"{context}: identity collision in gtfs_notices: {identifier!r} ({identifiers[identifier]} and {context})"
                )

            identifiers[identifier] = context
            contexts[key] = context
            notices[key] = (identifier, text)

        self._notices = {key: identifier for key, (identifier, _) in notices.items()}
        self._unresolved: set[NoticeKey] = set()
        
        return notices

    def _notice(self, version: str, line: str, code: str, context: str) -> str | None:
        """Find the notice of a line; without such a notice, the notice of all lines (empty LINE_NR) is used."""
        identifier = self._notices.get((version, line, code)) or self._notices.get((version, None, code))
        if identifier is None and (version, line, code) not in self._unresolved:
            self._unresolved.add((version, line, code))
            LOGGER.warning(
                "%s: no notice in notice.din for (VERSION, LINE_NR, NOTICE) = %s; assignment skipped",
                context, (version, line, code),
            )

        return identifier

    def _read_trips(self, database: sqlite3.Connection) -> None:
        """Read the GTFS trips of each DINO trip, which is one trip per day attribute and restriction."""
        self._trips: dict[tuple[str, ...], list[str]] = defaultdict(list)
        self._variants: dict[tuple[str | None, ...], str] = {}
        for *key, attribute, restriction, identifier in database.execute(
            "SELECT VERSION, LINE_NR, STR_LINE_VAR, LINE_DIR_NR, TRIP_ID, DAY_ATTRIBUTE_NR, RESTRICTION, gtfs_id "
            "FROM map_trip_2_trips"
        ):
            self._trips[tuple(key)].append(identifier)
            self._variants[(*key, attribute, restriction)] = identifier

    def _assign_trips(self, database: sqlite3.Connection, columns: set[str]) -> set[Assignment]:
        """Assign the notices referenced by trip.din to the GTFS trips."""
        fields = [field for field in TRIP_NOTICES if field in columns]
        assignments: set[Assignment] = set()
        for rowid, row in _rows(database, "trip"):
            codes = [code for field in fields if (code := _optional(row, field))]
            if not codes:
                continue

            context = f"trip.din row {rowid}"
            key = _source_key(row, TRIP_KEY, context)
            trip = self._variants.get((*key, row.get("DAY_ATTRIBUTE_NR"), _optional(row, "RESTRICTION")))
            if trip is None:
                continue

            for code in codes:
                notice = self._notice(key[0], key[1], code, context)
                if notice is not None:
                    assignments.add((notice, "trips", trip))

        return assignments

    def _assign_segments(
        self, database: sqlite3.Connection, segments: dict[tuple[str, int, int], str]
    ) -> set[Assignment]:
        """Assign the notices of notice_str.din to trip segments, one per run of consecutive stops."""
        sequences = self._read_sequences(database)

        # The stops of a trip per notice, as GTFS stop sequences
        stops: dict[tuple[str, ...], dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
        contexts: dict[tuple[str, ...], str] = {}
        for rowid, row in _rows(database, "notice_str"):
            context = f"notice_str.din row {rowid}"
            key = _source_key(row, TRIP_KEY, context)
            notice = self._notice(key[0], key[1], _required(row, "HINW_STR_CODE", context), context)
            if notice is None:
                continue

            consecutive = _integer(_required(row, "LINE_CONSEC_NR", context), "LINE_CONSEC_NR", context)
            sequence = sequences.get(key[:4], {}).get(consecutive)
            # Omitted stops are not part of the GTFS trip
            if sequence is not None:
                stops[key][notice].add(sequence)
                contexts.setdefault(key, context)

        existing_ids = {row[0] for row in database.execute("SELECT trip_segment_id FROM gtfs_trip_segments")}
        identifiers: dict[str, str] = {}
        assignments: set[Assignment] = set()
        for key, by_notice in stops.items():
            trips = self._trips.get(key, [])
            if not trips:
                LOGGER.debug("%s: trip has no GTFS trip; notices skipped", contexts[key])
                continue

            for notice, covered in by_notice.items():
                for first, last in _runs(covered):
                    for trip in trips:
                        segment = self._segment(trip, first, last, contexts[key], segments, existing_ids, identifiers)
                        assignments.add((notice, "trip_segments", segment))

        return assignments

    def _segment(
        self, trip: str, first: int, last: int, context: str, segments: dict[tuple[str, int, int], str],
        existing_ids: set[str], identifiers: dict[str, str],
    ) -> str:
        """Find or create the trip segment of the stops of a trip."""
        key = (trip, first, last)
        if key not in segments:
            row = {"TRIP_ID": trip, "FROM_STOP_SEQUENCE": str(first), "TO_STOP_SEQUENCE": str(last)}
            identifier = self.render_id(self._segment_template, {"trip_segment": row}, context)
            if identifier in existing_ids:
                raise CollisionError(
                    f"{context}: identity collision in gtfs_trip_segments: {identifier!r} (existing segment and {context})"
                )

            if identifier in identifiers:
                raise CollisionError(
                    f"{context}: identity collision in gtfs_trip_segments: {identifier!r} ({identifiers[identifier]} and {context})"
                )

            identifiers[identifier] = context
            segments[key] = identifier

        return segments[key]

    @staticmethod
    def _read_sequences(database: sqlite3.Connection) -> dict[tuple[str, ...], dict[int, int]]:
        """Map route stops to the GTFS stop sequences of their trips, which skip the omitted stops."""
        stops: dict[tuple[str, ...], list[tuple[int, int | None]]] = defaultdict(list)
        for rowid, row in _rows(database, "route"):
            context = f"route.din row {rowid}"
            stop_type = _optional(row, "STOPPING_POINT_TYPE")
            stops[_source_key(row, ROUTE_KEY, context)].append((
                _integer(_required(row, "LINE_CONSEC_NR", context), "LINE_CONSEC_NR", context),
                _integer(stop_type, "STOPPING_POINT_TYPE", context) if stop_type is not None else None,
            ))

        sequences: dict[tuple[str, ...], dict[int, int]] = {}
        for key, route in stops.items():
            mapping: dict[int, int] = {}
            for consecutive, stop_type in sorted(route):
                if stop_type not in OMITTED_TYPES:
                    mapping[consecutive] = len(mapping) + 1

            sequences[key] = mapping

        return sequences
