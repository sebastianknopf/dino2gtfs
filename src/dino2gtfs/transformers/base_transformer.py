"""Shared functionality for GTFS object transformers."""
import hashlib
import math
import sqlite3
from abc import ABC, abstractmethod
from collections.abc import Collection, Iterable, Iterator, Mapping
from typing import Any

from dino2gtfs.domain.diagnostics import MISSING_COLUMNS, MISSING_SOURCE, required_field
from dino2gtfs.domain.errors import ConfigurationError, InputError
from dino2gtfs.domain.id_template import IdTemplate
from dino2gtfs.transformers.intf_transformer import Transformer


Row = dict[str, object]
SourceKey = tuple[str, ...]

MAPPABLE_ENTITIES = {"agency", "stops", "routes", "trips", "notices", "stop_times", "areas", "ticketing_deep_links"}
MAPPABLE_STOP_TIME_FIELDS = {"timepoint"}
NON_KEY_ID_FIELDS = {"direction_id"}


def source_columns(
    database: sqlite3.Connection, table: str, required: tuple[str, ...], optional: bool = False
) -> set[str]:
    columns = {row[1].upper() for row in database.execute("SELECT * FROM pragma_table_info(?)", ("dino_" + table,))}
    if not columns:
        if optional:
            return set()
        
        raise InputError(MISSING_SOURCE.format(table=table))
    
    missing = set(required) - columns
    if missing:
        raise InputError(MISSING_COLUMNS.format(table=table, columns=", ".join(sorted(missing))))
    
    return columns


def source_rows(database: sqlite3.Connection, table: str) -> Iterator[tuple[int, Row]]:
    cursor = database.execute(f'SELECT rowid, * FROM "dino_{table}" ORDER BY rowid')
    names = [column[0].upper() for column in cursor.description[1:]]
    for rowid, *values in cursor:
        yield rowid, dict(zip(names, values))


def required_source_value(row: Mapping[str, object], name: str, context: str) -> str:
    value = row.get(name)
    if not isinstance(value, str) or not value.strip():
        raise InputError(required_field(context, name, row))
    
    return value


def optional_source_value(row: Mapping[str, object], name: str) -> str | None:
    value = row.get(name)
    return value if isinstance(value, str) and value.strip() else None


def source_key(row: Mapping[str, object], names: tuple[str, ...], context: str) -> SourceKey:
    return tuple(required_source_value(row, name, context) for name in names)


class TransformerBase(Transformer, ABC):
    """Provide shared template handling and canonical entity identity."""

    @abstractmethod
    def initialize(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        """Initialize transformer-specific tables before transformation."""

    @abstractmethod
    def transform(self, database: sqlite3.Connection, settings: Mapping[str, Any]) -> None:
        """Transform imported data into a GTFS object table."""

    @abstractmethod
    def fingerprint_components(
        self, sources: Mapping[str, Mapping[str, object]], context: str
    ) -> tuple[str, ...]:
        """Return canonical components using source rows and computed gtfs fields."""

    def canonical_value(
        self, sources: Mapping[str, Mapping[str, object]], context: str,
        components: tuple[str, ...] | None = None,
    ) -> str:
        if components is None:
            components = self.fingerprint_components(sources, context)
        
        if not components or any(not isinstance(component, str) for component in components):
            raise InputError(f"{context}: canonical requires canonical string components")

        return "".join(
            f"{len(component.encode('utf-8'))}:{component}" for component in components
        )

    def configured_fields(
        self, database: sqlite3.Connection, settings: Mapping[str, Any], entity: str, section: str
    ) -> dict[str, object]:
        """Validate configured defaults or overrides against the GTFS schema."""
        configured = settings.get(section, {})
        if not isinstance(configured, Mapping):
            raise ConfigurationError(f"{section} must be a mapping")

        for name, values in configured.items():
            if not isinstance(name, str) or not isinstance(values, Mapping):
                raise ConfigurationError(f"{section}.{name} must be an entity mapping")
            
            table = f"gtfs_{name}"
            exists = database.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
            ).fetchone()
            
            if not exists:
                raise ConfigurationError(f"unknown GTFS entity in {section}: {name}")

            if name not in MAPPABLE_ENTITIES:
                raise ConfigurationError(f"unsupported GTFS entity in {section}: {name}")
            
            columns = {row[1] for row in database.execute("SELECT * FROM pragma_table_info(?)", (table,))}
            for field, value in values.items():
                if not isinstance(field, str) or field not in columns:
                    raise ConfigurationError(f"unknown GTFS field in {section}.{name}: {field!r}")
                
                if ((field == "id" or field.endswith("_id") or field == "parent_station")
                        and field not in NON_KEY_ID_FIELDS
                        and (name, field) != ("stops", "zone_id")):
                    
                    raise ConfigurationError(f"id field {section}.{name}.{field} is not allowed; configure ids instead")

                if name == "stop_times" and field not in MAPPABLE_STOP_TIME_FIELDS:
                    raise ConfigurationError(f"unsupported GTFS field in {section}.{name}: {field}")
                
                if value is not None and not isinstance(value, (str, int, float)):
                    raise ConfigurationError(f"{section}.{name}.{field} must be a scalar SQLite value")
                
                if isinstance(value, int) and not -(2**63) <= value < 2**63:
                    raise ConfigurationError(f"{section}.{name}.{field} is outside the SQLite integer range")
                
                if isinstance(value, float) and not math.isfinite(value):
                    raise ConfigurationError(f"{section}.{name}.{field} must be finite")

        return dict(configured.get(entity, {}))

    def apply_configuration(
        self, values: Mapping[str, object], defaults: Mapping[str, object], overrides: Mapping[str, object]
    ) -> dict[str, object]:
        """Fill absent or blank values from defaults, then apply explicit overrides."""
        result = dict(values)
        for field, default in defaults.items():
            value = result.get(field)
            if value is None or (isinstance(value, str) and not value.strip()):
                result[field] = default
        
        return {**result, **overrides}

    def insert_with_configuration(
        self, database: sqlite3.Connection, entity: str, fields: tuple[str, ...],
        rows: Iterable[Mapping[str, object]], defaults: Mapping[str, object], overrides: Mapping[str, object]
    ) -> None:
        """Insert transformed rows with every configured default and override column."""
        columns = tuple(dict.fromkeys((*fields, *defaults, *overrides)))
        quoted_columns = ", ".join('"' + column.replace('"', '""') + '"' for column in columns)
        placeholders = ", ".join("?" for _ in columns)
        table = '"gtfs_' + entity.replace('"', '""') + '"'
        merged_rows = (self.apply_configuration(row, defaults, overrides) for row in rows)
        
        database.executemany(
            f"INSERT INTO {table} ({quoted_columns}) VALUES ({placeholders})",
            (tuple(row[column] for column in columns) for row in merged_rows),
        )

    def make_id_template(
        self, settings: Mapping[str, Any], entity: str, sources: Mapping[str, str]
    ) -> IdTemplate:
        if "gtfs" in sources:
            raise ValueError("gtfs is reserved for virtual template fields")
        
        return IdTemplate(settings, entity, {**sources, "gtfs": "GTFS context"})

    def validate_template_fields(
        self, template: IdTemplate, fields: Mapping[str, Collection[str]], virtual_fields: Collection[str] = ()
    ) -> None:
        if "gtfs" in fields:
            raise ValueError("gtfs is reserved for virtual template fields")
        
        template.validate_fields({**fields, "gtfs": ("entity", "canonical", "fingerprint", *virtual_fields)})

    def render_id(
        self, template: IdTemplate, sources: Mapping[str, Mapping[str, object]], context: str,
        virtual_fields: Mapping[str, str] | None = None,
        optional_fields: Collection[tuple[str, str]] = (),
    ) -> str:
        if "gtfs" in sources:
            raise ValueError("gtfs is reserved for virtual template fields")
        
        virtual = {"entity": template.entity}
        if virtual_fields:
            if {key.upper() for key in virtual_fields} & {"ENTITY", "CANONICAL", "FINGERPRINT"}:
                raise ValueError("shared GTFS template fields cannot be overridden")
            virtual.update(virtual_fields)
        
        needs_key = template.requires_field("gtfs", "canonical")
        needs_fingerprint = template.requires_field("gtfs", "fingerprint")
        if needs_key or needs_fingerprint:
            template_sources = {**sources, "gtfs": virtual}
            components = None
            if needs_fingerprint:
                components = self.fingerprint_components(template_sources, context)
                if not components or any(not isinstance(component, str) for component in components):
                    raise InputError(f"{context}: fingerprint requires canonical string components")
                
            if needs_key:
                virtual["canonical"] = self.canonical_value(template_sources, context, components)

            if needs_fingerprint:
                encoded = [component.encode("utf-8") for component in components]
                digest = hashlib.sha256()
                for data in encoded:
                    digest.update(len(data).to_bytes(8, "big"))
                    digest.update(data)
                
                virtual["fingerprint"] = digest.hexdigest()
        
        return template.render({**sources, "gtfs": virtual}, context, optional_fields=optional_fields)
