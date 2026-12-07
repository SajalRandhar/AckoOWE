# Shared agent artifact store

The local demo uses SQLite at `.owe/studio/agent_artifacts.sqlite3`. `artifact_names` gives each kind and
identity a unique, case-insensitive name. `artifact_versions` gives that identity monotonic versions, a status,
content digest, timestamp and JSON payload. JSON can contain graphs, typed evidence, prose or other unstructured
agent outputs. The store uses WAL and `BEGIN IMMEDIATE` for atomic version allocation; this is a local demo
database with one writer at a time.

The production target is PostgreSQL: preserve the same artifact API, use indexed identity/status columns and
`jsonb` payloads, and apply tenant/portfolio authorization before every read and write. Use native full-text
search for reviewed prose when needed; keep large binary files in an approved object store with versioned refs.
Vector search is optional and must not replace source authority or permissions. No production connector is
configured here. Do not place customer PII, raw payment data, credentials or secrets in artifact payloads.
