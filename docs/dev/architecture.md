# Architecture

The repository uses a `src/` layout and clean architectural boundaries.

- `application`: `Protocol` ports.
- `domain`: calendar, identity and field-mapping logic, including template parsing and template-mode ID rendering.
- `infrastructure`: configuration, ZIP, CSV, SQLite and generic DINO import adapters.
- `gtfs`: profile-independent GTFS ZIP export.
- `transformers`: reusable GTFS object transformers inheriting `TransformerBase` and implementing the `Transformer` protocol.
- `profiles`: profile-specific converter implementations.

The selected profile is mandatory for conversion, but DINO import is profile-independent. The CLI creates an isolated `.db3`, imports the archive, and passes the database directly to the profile converter. Each root-level `.din` file is imported into a `dino_` table named after the file without its extension. Its headers define `TEXT` columns; no indices are created. Import is streamed in batches of 500 rows. By default the database is temporary and removed on both success and failure; `--database` replaces the specified file and retains the new database. Successful conversion changes are committed, while uncommitted changes are rolled back on failure.

`TransformerBase` supplies the `gtfs.entity`, `gtfs.canonical` and `gtfs.fingerprint` template fields. Each transformer implements `fingerprint_components` for its canonical entity identity; the base class computes the key or hash only when requested. The agency transformer uses the operator code, and transformers remain responsible for detecting identity collisions.

The base transformer validates `defaults.<entity>` and `overrides.<entity>` against the exact GTFS table and column names and rejects ID fields in both. Defaults fill absent, null or blank transformed values without replacing numeric zero or false. Overrides are applied last, including explicit nulls. Transformers resolve this configuration before validating required fields, checking collisions or computing identities that depend on configured fields; insertion includes every configured column.

The database adapter initializes the shared `gtfs_` tables as soon as the connection opens. The packaged `gtfs_static_schema.sql` covers the GTFS Schedule reference, the notice, notice assignment and trip segment fields in [google/transit#638](https://github.com/google/transit/pull/638), and the [Google Transit ticketing extension](https://developers.google.com/transit/gtfs/reference/google-transit-ticketing-extension). When enabled, the fares transformer generates ticketing deep links and assigns them to routes; other ticketing fields are not populated. The GTFS tables have no indexes or foreign keys; primary-key uniqueness and references are not enforced by SQLite.

GTFS times and dates are stored as text, as are fare amounts to preserve decimal precision. Blank values should be stored as `NULL` where the specification permits them, including the few required fields that accept blank values. Each `locations.geojson` feature is stored in `gtfs_locations` with its `id` and `type` and its `properties` and `geometry` objects serialized as JSON; the enclosing `FeatureCollection` is reconstructed when exporting.

After conversion, the CLI exports every enabled `gtfs_` table, including empty tables, and atomically replaces the destination ZIP on success. The export validates serialization but is not a full GTFS validator; including all files can conflict with conditional file rules.
