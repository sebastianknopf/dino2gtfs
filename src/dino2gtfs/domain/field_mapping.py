"""Configuration-driven mapping of GTFS fields from DINO source rows."""
import math
import sqlite3
from collections.abc import Mapping
from string import Formatter

from dino2gtfs.domain.errors import ConfigurationError, InputError


def parse_template(template: str, config_key: str) -> list[tuple[str, str | None, str | None, str | None]]:
    """Parse template text while reporting the configuration key on errors."""
    try:
        return list(Formatter().parse(template))
    except ValueError as exc:
        raise ConfigurationError(f"invalid {config_key}: {exc}") from exc


class SourceLookup:
    """Resolve the last imported row matching a set of source columns."""

    def __init__(self, database: sqlite3.Connection) -> None:
        self.database = database
        self._indexes: dict[tuple[str, tuple[str, ...], tuple[str, ...]], dict[tuple[object, ...], dict[str, object]]] = {}

    def last(
        self, table: str, keys: Mapping[str, object], nullable: tuple[str, ...] = (),
    ) -> dict[str, object] | None:
        if not keys or any((value is None or value == "") and name not in nullable for name, value in keys.items()):
            return None
        
        columns = tuple(keys)
        index_key = (table, columns, nullable)
        if index_key not in self._indexes:
            names = [row[1].upper() for row in self.database.execute(
                "SELECT * FROM pragma_table_info(?)", ("dino_" + table,)
            )]
            
            index: dict[tuple[object, ...], dict[str, object]] = {}
            if names and not set(columns).issubset(names):
                raise InputError(f"{table}.din is missing columns for mapping: {', '.join(sorted(set(columns) - set(names)))}")
            
            if names:
                for values in self.database.execute(f'SELECT * FROM "dino_{table}" ORDER BY rowid'):
                    row = dict(zip(names, values))
                    index[tuple((row[name] or None) if name in nullable else row[name] for name in columns)] = row
            
            self._indexes[index_key] = index
        
        return self._indexes[index_key].get(
            tuple((value or None) if name in nullable else value for name, value in keys.items())
        )

class FieldMapper:
    """Compile and apply the same source templates for defaults and overrides."""

    def __init__(
        self, database: sqlite3.Connection, entity: str, defaults: Mapping[str, object],
        overrides: Mapping[str, object], sources: Mapping[str, str],
    ) -> None:
        self.entity = entity
        self._types = {row[1]: row[2].upper() for row in database.execute(
            "SELECT * FROM pragma_table_info(?)", ("gtfs_" + entity,)
        )}
        
        self._sources = dict(sources)
        self._templates: dict[tuple[str, str], list[tuple[str, str | None]]] = {}
        
        self.defaults = dict(defaults)
        self.overrides = dict(overrides)
        self.required_sources: set[str] = set()
        for section, configured in (("defaults", self.defaults), ("overrides", self.overrides)):
            for field, value in configured.items():
                if not isinstance(value, str):
                    continue
                
                parts = parse_template(value, f"{section}.{entity}.{field}")
                
                template: list[tuple[str, str | None]] = []
                for literal, placeholder, format_spec, conversion in parts:
                    if placeholder is not None:
                        source, separator, column = placeholder.partition(".")
                        if (source not in self._sources or not separator or not column
                                or not column.replace("_", "").isalnum() or format_spec or conversion):
                            raise ConfigurationError(
                                f"{section}.{entity}.{field}: unsupported placeholder {{{placeholder}}}"
                            )
                        
                        table = self._sources[source]
                        columns = {row[1].upper() for row in database.execute(
                            "SELECT * FROM pragma_table_info(?)", ("dino_" + table,)
                        )}
                        
                        if columns and column.upper() not in columns:
                            raise ConfigurationError(
                                f"{section}.{entity}.{field}: {table}.din is missing column {column}"
                            )
                        
                        if section == "overrides" or field not in self.overrides:
                            self.required_sources.add(source)
                    
                    template.append((literal, placeholder))
                
                self._templates[(section, field)] = template

    def apply(
        self, values: Mapping[str, object], sources: Mapping[str, Mapping[str, object] | None], context: str,
    ) -> dict[str, object]:
        result = dict(values)
        for field, value in self.defaults.items():
            if field in self.overrides:
                continue
            
            current = result.get(field)
            if current is None or (isinstance(current, str) and not current.strip()):
                result[field] = self._render("defaults", field, value, sources, context)
        
        for field, value in self.overrides.items():
            result[field] = self._render("overrides", field, value, sources, context)
        
        return result

    def _render(
        self, section: str, field: str, value: object,
        sources: Mapping[str, Mapping[str, object] | None], context: str,
    ) -> object:
        parts = self._templates.get((section, field))
        if parts is None:
            result = value
        else:
            rendered: list[str] = []
            for literal, placeholder in parts:
                rendered.append(literal)
                if placeholder is not None:
                    source, _, column = placeholder.partition(".")
                    row = sources.get(source) or {}
                    item = row.get(column.upper())
                    if item is None or (isinstance(item, str) and not item.strip()):
                        return None
                    
                    rendered.append(str(item).strip())
            result = "".join(rendered)
        if result is None:
            return None
        
        field_type = self._types.get(field, "")
        try:
            if field_type in ("INTEGER", "REAL") and not isinstance(result, (str, int, float)):
                raise ValueError("not a numeric value")
            
            if field_type == "INTEGER":
                assert isinstance(result, (str, int, float))
                number = int(result)
                if isinstance(result, float) and number != result:
                    raise ValueError("not an integer")
                if not -(2**63) <= number < 2**63:
                    raise ValueError("outside SQLite integer range")
                
                return number
            if field_type == "REAL":
                assert isinstance(result, (str, int, float))
                number = float(result)
                if not math.isfinite(number):
                    raise ValueError("non-finite number")
                
                return number
        except (ValueError, TypeError, OverflowError) as exc:
            raise InputError(f"{context}: invalid mapped value for {section}.{self.entity}.{field}: {result!r}") from exc
        
        return result
