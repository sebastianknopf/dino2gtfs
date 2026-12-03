"""Basic uniqueness checks for source global IDs."""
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
            station_ids: dict[str, int] = {}
            point_ids: dict[str, int] = {}
            for table, kind, target in (
                ("stop", "station", station_ids),
                ("stop_point", "platform", point_ids),
            ):
                for rowid, row in self.table_rows(table):
                    value = row.get("GLOBAL_ID")
                    if isinstance(value, str) and value.strip():
                        target[value.strip()] = rowid
            
            for global_id in station_ids.keys() & point_ids.keys():
                errors.append(self.error(
                    f"GLOBAL_ID {global_id!r} identifies both a station "
                    f"(stop.din row {station_ids[global_id]}) and a platform "
                    f"(stop_point.din row {point_ids[global_id]})"
                ))

        routes = ids.get("routes")
        if isinstance(routes, dict) and routes.get("mode") == "global":
            identities: dict[str, tuple[str, int]] = {}
            for rowid, row in self.table_rows("line"):
                global_id = row.get("GLOBAL_ID")
                branch = row.get("BRANCH_NR")
                line = row.get("LINE_NR")
                if isinstance(global_id, str) and global_id.strip():
                    identity = f"{branch or ''}:{line or ''}"
                    previous = identities.get(global_id.strip())
                    
                    if previous is not None and previous[0] != identity:
                        errors.append(self.error(
                            f"line.din: GLOBAL_ID {global_id.strip()!r} has conflicting "
                            f"route identities ({previous[1]} and {rowid})"
                        ))
                    else:
                        identities.setdefault(global_id.strip(), (identity, rowid))

        trips = ids.get("trips")
        if isinstance(trips, dict) and trips.get("mode") == "global":
            trip_rows: dict[str, int] = {}
            for rowid, row in self.table_rows("trip"):
                global_id = row.get("GLOBAL_ID")
                if not isinstance(global_id, str) or not global_id.strip():
                    continue
                normalized_id = global_id.strip()
                previous_row = trip_rows.get(normalized_id)
                if previous_row is not None:
                    errors.append(self.error(
                        f"trip.din: GLOBAL_ID {normalized_id!r} is repeated "
                        f"(trip.din rows {previous_row} and {rowid})"
                    ))
                else:
                    trip_rows[normalized_id] = rowid

        return self.result(warnings, errors)
