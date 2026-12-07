"""Basic uniqueness checks for source global IDs."""
from dino2gtfs.domain.diagnostics import (
    CONFLICTING_ROUTE_GLOBAL_ID, REPEATED_TRIP_GLOBAL_ID, global_stop_conflict, source_name,
)
from dino2gtfs.domain.identity import normalize_trip_id
from dino2gtfs.inspectors.base_inspector import InspectorBase
from dino2gtfs.inspectors.intf_inspector import InspectionFinding, InspectionResult


class UniqueIdInspector(InspectorBase):
    """Report conflicting global identifiers in a single source entity."""

    component = "UniqueIdInspector"

    def run(self) -> InspectionResult:
        warnings: list[InspectionFinding] = []
        errors: list[InspectionFinding] = []
        ids = self.settings.get("ids")
        if not isinstance(ids, dict):
            return self.result(warnings, errors)

        stops = ids.get("stops")
        if isinstance(stops, dict) and stops.get("mode") == "global":
            station_ids: dict[str, tuple[int, str]] = {}
            point_ids: dict[str, tuple[int, str]] = {}
            station_names, station_names_by_number = self.station_names()
            for table, target, fields in (
                ("stop", station_ids, ("STOP_NAME", "STOP_NR")),
                ("stop_point", point_ids, ("STOPPING_POINT_SHORTNAME", "STOP_NR", "STOP_ID")),
            ):
                for rowid, row in self.table_rows(table):
                    value = row.get("GLOBAL_ID")
                    if isinstance(value, str) and value.strip():
                        name = source_name(row, *fields)
                        shortname = row.get("STOPPING_POINT_SHORTNAME")
                        if table == "stop_point" and (not isinstance(shortname, str) or not shortname.strip()):
                            name = station_names.get(
                                (row.get("VERSION"), row.get("STOP_NR")),
                                station_names_by_number.get(row.get("STOP_NR"), name),
                            )
                        target[value.strip()] = (rowid, name)
            
            for global_id in station_ids.keys() & point_ids.keys():
                context = f"stop_point.din row {point_ids[global_id][0]}"
                errors.append(self.error(global_stop_conflict(
                    context, global_id, f"stop.din row {station_ids[global_id][0]}",
                    station_ids[global_id][1], context, point_ids[global_id][1],
                )))

        routes = ids.get("routes")
        if isinstance(routes, dict) and routes.get("mode") == "global":
            identities: dict[str, tuple[str, int, str]] = {}
            for rowid, row in self.table_rows("line"):
                global_id = row.get("GLOBAL_ID")
                branch = row.get("BRANCH_NR")
                line = row.get("LINE_NR")
                if isinstance(global_id, str) and global_id.strip():
                    identity = f"{branch or ''}:{line or ''}"
                    previous = identities.get(global_id.strip())
                    
                    if previous is not None and previous[0] != identity:
                        errors.append(self.error(CONFLICTING_ROUTE_GLOBAL_ID.format(
                            context=f"line.din row {rowid}", global_id=global_id.strip(),
                            previous_context=f"line.din row {previous[1]}", previous_name=previous[2],
                            name=source_name(row, "LINE_NAME", "LINE_NR"),
                        )))
                    else:
                        identities.setdefault(global_id.strip(), (identity, rowid, source_name(row, "LINE_NAME", "LINE_NR")))

        trips = ids.get("trips")
        if isinstance(trips, dict) and trips.get("mode") == "global":
            trip_rows: dict[str, int] = {}
            for rowid, row in self.table_rows("trip"):
                global_id = row.get("GLOBAL_ID")
                if not isinstance(global_id, str) or not global_id.strip():
                    continue
                normalized_id = normalize_trip_id(global_id)
                previous_row = trip_rows.get(normalized_id)
                if previous_row is not None:
                    errors.append(self.error(REPEATED_TRIP_GLOBAL_ID.format(
                        context=f"trip.din row {rowid}", global_id=normalized_id,
                        previous=f"trip.din row {previous_row}"
                    )))
                else:
                    trip_rows[normalized_id] = rowid

        return self.result(warnings, errors)
