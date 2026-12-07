# OWE workspace app

OWE Engineering owns the browser app and HTTP composition. From the repository root run `python3 -m apps.workspace.server`. The default workspace serves synthetic records on `127.0.0.1:8775`. It stores investigation records, employee sessions, and Pulse snapshots in `.owe/platform.sqlite3`. To set a test port or database, use `OWE_PORT` and `OWE_STATE_DB` or pass `--env-file`. See [deployment configuration](../../docs/DEPLOYMENT_CONFIGURATION.md).

Settings uses `static/model-selection.js` to render the Provider and Model fields from the signed-in employee's model-access response. Agent creation screens must reuse `modelSelection.fields` and `modelSelection.updateModels`. Use `ModelAccess.validate_selection` on the server before persisting a pair. See the [agent model selection contract](../../docs/REPOSITORY_ARCHITECTURE.md#agent-model-selection).
