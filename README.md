# dino2gtfs

Converter for DINO schedule data to GTFS static.

## Usage

To convert DINO data into GTFS static, use:

```bash
dino2gtfs convert --profile dino212_default --config config/default.yaml --input input/dino.zip --output output/gtfs.zip [--database output/database.db3]
```

Use `--database output/database.db3` to retain the SQLite database for inspection. Without this option, the database is temporary.

Inspect imported DINO data and profile validation findings without creating GTFS output:

```bash
dino2gtfs inspect --profile dino212_default --config config/default.yaml --input input/dino.zip [--database output/database.db3] [--level warning|error]
```

This command is especially useful, if you want to find all errors and mistakes in the data before converting a dataset. `--level warning` reports warnings and errors. `--level error` reports only errors. INFO messages about import and inspection progress are always retained.

Warnings and errors include source file and row context where available. Route, stop, and link diagnostics include source names when available, falling back to identifiers for unnamed records.
When inspection and conversion report the same issue, they use the same message text. Some inspection findings describe potential issues or fallbacks that conversion can only confirm after merging and applying configuration.

The profile and YAML configuration are mandatory. See a sample configuration in [config/default.yaml](config/default.yaml).
For more information, see the [user manual](docs/manual/index.md).

After profile conversion, all enabled `gtfs_` tables are exported into a UTF-8 ZIP, including header-only files for empty tables. Locations are exported as `locations.geojson`. Different features can be enabled or disabled by `features.featureName` in the configuration file.

The export does not validate the complete feed. Including empty tables can violate GTFS file-level conditions; the exporter logs a warning where applicable.

## License

This project is licensed unter the Apache 2.0 license. See [LICENSE](LICENSE.md) for more information.
