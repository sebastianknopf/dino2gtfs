"""Transform DINO operators into GTFS agencies."""
import logging
import sqlite3
from collections.abc import Mapping
from typing import Any

from dino2gtfs.domain.diagnostics import MISSING_SOURCE
from dino2gtfs.domain.errors import CollisionError, ConfigurationError, InputError
from dino2gtfs.domain.field_mapping import FieldMapper, SourceLookup
from dino2gtfs.transformers.base_transformer import TransformerBase, required_source_value as _required

LOGGER = logging.getLogger(__name__)

# GTFS fields written by this transformer
GTFS_FIELDS = ("agency_id", "agency_name", "agency_url", "agency_phone")
# DINO columns identifying an operator (canonical ID components)
OPERATOR_KEY = ("VERSION", "OP_CODE")
# DINO columns providing the agency name, in order of preference
NAME_COLUMNS = ("OP_TRADING_NAME", "OP_LONG_NAME", "OP_PUBLIC_SHORT")


class AgencyTransformer(TransformerBase):
    """Create one agency per DINO operator code."""

    def initialize(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        database.execute(
            "CREATE TABLE map_operator_2_agency (VERSION TEXT, OP_CODE TEXT, gtfs_id TEXT)"
        )

    def fingerprint_components(
        self, sources: Mapping[str, Mapping[str, object]], context: str
    ) -> tuple[str, ...]:
        code = sources.get("operator", {}).get("OP_CODE")
        if not isinstance(code, str) or not code.strip():
            raise InputError(f"{context}: OP_CODE is required")
        return (code,)

    def canonical_value(
        self, sources: Mapping[str, Mapping[str, object]], context: str,
        components: tuple[str, ...] | None = None,
    ) -> str:
        operator = sources["operator"]
        return ":".join(_required(operator, field, context) for field in OPERATOR_KEY)

    def transform(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        # Step 1: read and validate the configuration
        defaults = self.configured_fields(database, settings, "agency", "defaults")
        overrides = self.configured_fields(database, settings, "agency", "overrides")
        for section, configured in (("defaults", defaults), ("overrides", overrides)):
            for field in ("agency_url", "agency_timezone", "agency_name"):
                if field in configured and (
                    not isinstance(configured[field], str) or not configured[field].strip()
                ):
                    raise ConfigurationError(f"{section}.agency.{field} must be a non-empty string")

            language = configured.get("agency_lang")
            if language is not None and (not isinstance(language, str) or not language.strip()):
                raise ConfigurationError(f"{section}.agency.agency_lang must be a non-empty string or null")

        configured_agency = self.apply_configuration({}, defaults, overrides)
        if "agency_timezone" not in configured_agency:
            raise ConfigurationError(
                "defaults.agency.agency_timezone or overrides.agency.agency_timezone must be configured"
            )

        template = self.make_id_template(settings, "agency", {"operator": "operator.din"})

        # Step 2: validate the DINO source table
        column_names = [row[1].upper() for row in database.execute('PRAGMA table_info("dino_operator")')]
        columns = set(column_names)
        if not columns:
            raise InputError(MISSING_SOURCE.format(table="operator"))

        if "OP_CODE" not in columns or ("agency_name" not in configured_agency and not columns.intersection(NAME_COLUMNS)):
            raise InputError("operator.din requires OP_CODE and at least one public name column")

        self.validate_template_fields(template, {"operator": columns})
        mapper = FieldMapper(
            database, "agency", defaults, overrides,
            {"operator": "operator", "operator_branch_office": "operator_branch_office"},
        )
        
        office_lookup = SourceLookup(database)

        # Step 3: merge operators by OP_CODE; the last operator.din entry wins
        operators: dict[str, tuple[str, str, int, dict[str, object]]] = {}
        mappings: dict[tuple[object, str], None] = {}
        for rowid, *values in database.execute('SELECT rowid, * FROM "dino_operator" ORDER BY rowid'):
            row = dict(zip(column_names, values))
            code = row["OP_CODE"]
            if not isinstance(code, str) or not code.strip():
                raise InputError(f"operator.din row {rowid}: OP_CODE is required")

            name = next((row[column] for column in NAME_COLUMNS if isinstance(row.get(column), str) and row[column].strip()), None)
            office = office_lookup.last("operator_branch_office", {
                "VERSION": row.get("VERSION"), "OP_CODE": code,
            })
            
            agency_values = {"agency_name": name, "agency_url": None, "agency_phone": None}
            if office is not None:
                for field, column in (("agency_phone", "OBO_PUBLIC_PHONE"), ("agency_url", "OBO_URL")):
                    if office.get(column) is not None:
                        agency_values[field] = office[column]
           
            values = mapper.apply(
                agency_values,
                {"operator": row, "operator_branch_office": office},
                f"operator.din row {rowid}",
            )
            
            name = values["agency_name"]
            if not isinstance(name, str) or not name.strip():
                raise InputError(f"operator.din row {rowid}: public operator name is required for {code!r}")
            
            for field in ("agency_url", "agency_timezone"):
                if not isinstance(values.get(field), str) or not str(values[field]).strip():
                    raise InputError(f"operator.din row {rowid}: {field} must be a non-empty string")

            identifier = self.render_id(template, {"operator": row}, f"operator.din row {rowid}")
            previous = operators.get(code)
            if previous is not None and previous[1] != name:
                LOGGER.warning(
                    "operator.din row %s: agency name %r differs from %r in operator.din row %s "
                    "for OP_CODE %r; using the last operator.din entry",
                    rowid, name, previous[1], previous[2], code,
                )

            operators[code] = (identifier, name, rowid, values)
            
            mappings[(row.get("VERSION"), code)] = None

        if not operators:
            raise InputError("operator.din contains no operators")

        # Step 4: reject ID collisions between the merged agencies
        existing_ids = {row[0] for row in database.execute("SELECT agency_id FROM gtfs_agency")}
        identifiers: dict[str, int] = {}
        for identifier, _, rowid, _ in operators.values():
            if identifier in existing_ids:
                raise CollisionError(
                    f"operator.din row {rowid}: identity collision in gtfs_agency: {identifier!r} "
                    f"(existing agency and operator.din row {rowid})"
                )

            if identifier in identifiers:
                raise CollisionError(
                    f"operator.din row {rowid}: identity collision in gtfs_agency: {identifier!r} "
                    f"(operator.din rows {identifiers[identifier]} and {rowid})"
                )
            
            identifiers[identifier] = rowid

        # Step 5: write agencies and the operator mapping table
        self.insert_with_configuration(
            database, "agency", tuple(dict.fromkeys((*GTFS_FIELDS, *defaults, *overrides))),
            (
                {**values, "agency_id": identifier}
                for identifier, _, _, values in operators.values()
            ),
            {}, {},
        )

        database.executemany(
            "INSERT INTO map_operator_2_agency (VERSION, OP_CODE, gtfs_id) VALUES (?, ?, ?)",
            ((version, code, operators[code][0]) for version, code in mappings),
        )

        LOGGER.info("transformed %d DINO operators into GTFS agencies", len(operators))
