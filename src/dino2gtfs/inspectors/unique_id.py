"""Basic uniqueness checks for source global IDs."""
from dino2gtfs.domain.diagnostics import (
    REPEATED_TRIP_GLOBAL_ID, ROUTE_GLOBAL_ID_COLLISION, ROUTE_GLOBAL_ID_MISSING,
    ROUTE_GLOBAL_NAME_DIFFERS, global_stop_conflict, source_name,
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
            station_ids: dict[str, tuple[int, str, bool]] = {}
            station_names, station_names_by_number = self.station_names()
            for rowid, row in self.table_rows("stop"):
                value = row.get("GLOBAL_ID")
                if isinstance(value, str) and value.strip():
                    responsible = row.get("IS_RESPONSIBLE_STOP") == "1"
                    previous = station_ids.get(value)
                    if previous is None or responsible or not previous[2]:
                        station_ids[value] = (rowid, source_name(row, "STOP_NAME", "STOP_NR"), responsible)

            for rowid, row in self.table_rows("stop_point"):
                value = row.get("GLOBAL_ID")
                if not isinstance(value, str):
                    continue
                
                station = station_ids.get(value)
                if station is None:
                    continue
                
                name = source_name(row, "STOPPING_POINT_SHORTNAME")
                if name == "<unnamed>":
                    name = station_names.get(
                        (row.get("VERSION"), row.get("STOP_NR")),
                        station_names_by_number.get(row.get("STOP_NR"), source_name(row, "STOP_NR", "STOP_ID")),
                    )
                
                context = f"stop_point.din row {rowid}"
                warnings.append(self.warning(global_stop_conflict(
                    context, value, f"stop.din row {station[0]}", station[1], context, name,
                )))

        routes = ids.get("routes")
        if isinstance(routes, dict) and routes.get("mode") in ("global", "template"):
            mode = routes["mode"]
            global_routes: dict[str, tuple[str | None, str]] = {}
            template_ids: dict[str, tuple[tuple[str, str], str, str]] = {}
            for rowid, row in self.table_rows("line"):
                context = f"line.din row {rowid}"
                global_id = row.get("GLOBAL_ID")
                if mode == "global":
                    if not isinstance(global_id, str) or not global_id.strip():
                        continue
                    
                    name_value = row.get("LINE_NAME")
                    name = name_value if isinstance(name_value, str) and name_value.strip() else None
                    previous = global_routes.get(global_id)
                    if previous is not None and previous[0] != name:
                        warnings.append(self.warning(ROUTE_GLOBAL_NAME_DIFFERS.format(
                            context=context, name=name, previous_name=previous[0],
                            previous_context=previous[1], global_id=global_id,
                        )))
                    
                    global_routes[global_id] = (name, context)
                else:
                    branch, line = row.get("BRANCH_NR"), row.get("LINE_NR")
                    if not isinstance(branch, str) or not branch.strip() or not isinstance(line, str) or not line.strip():
                        continue
                    
                    if not isinstance(global_id, str) or not global_id.strip():
                        warnings.append(self.warning(ROUTE_GLOBAL_ID_MISSING.format(context=context)))
                        continue
                    
                    identity = (branch, line)
                    previous_id = template_ids.get(global_id)
                    name = source_name(row, "LINE_NAME", "LINE_NR")
                    if previous_id is not None and previous_id[0] != identity:
                        warnings.append(self.warning(ROUTE_GLOBAL_ID_COLLISION.format(
                            context=context, global_id=global_id, previous_context=previous_id[1],
                            previous_name=previous_id[2], name=name,
                        )))
                    
                    template_ids.setdefault(global_id, (identity, context, name))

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
