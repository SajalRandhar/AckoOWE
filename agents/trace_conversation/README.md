# Trace conversation

OWE Engineering owns this capability. It helps an employee reason about an existing Trace, ask follow-up questions, and propose a next check or candidate fix. It uses the model and provider selected with OWE's shared selector. Settings controls which employee credentials are available. A turn records the resolved pair, skill IDs, catalog and prompt versions, and the evidence version.

## Contract

`POST /api/trace/conversation` takes the run ID, question, provider, model, and up to five catalog IDs. Omit the skill list to use routing guidance based on the question. An optional `code_filename` and `code` pair provides up to 24 KB of text for that turn. When a Git checkout and an approved provider are configured, Trace also searches relevant committed files and selects up to four excerpts with commit, path, and line references. The model uses this evidence to analyze code and suggest a candidate fix. Model access does not authorize executing repository code. Signed-in Trace reports a source gap when no applicable source is connected. The local demo uses a deterministic preview with synthetic fixtures.

A reply has an `answer`, a `next_step`, and expandable `evidence` cards. OWE validates the model's evidence IDs against the run before storing or displaying them. Invalid output leaves a saved failed turn. A question uses up to eight preceding turns of the same run as context. The conversation endpoint shows up to 100 recent turns. The local database retains earlier turns.

The investigation activity shows the steps recorded by OWE and their results. The model supplies a separate concise `basis` grounded in the evidence it received. The local history lookup can surface up to three related investigations and include eligible findings as historical context. Runnable actions, model waiting, blocked source reads, and citation validation have their own recorded statuses. `GET /api/trace/conversation/{id}?latest=1` returns only the newest turn and its live activity.

Run `python3 -m unittest discover -s tests`. The platform test exercises user isolation, provider and model validation, skill selection, follow-up context, citation validation, and turn persistence through the API.

### Automatic Trace diagnosis

The Trace worker saves a `trace-diagnosis-v1` result when discovery finishes. Its inputs are the current problem, ranked pinned code excerpts, and a typed warehouse support receipt. Its output contains the problem, candidate location, proposed fix or next check, cited sources, and evidence limits. GitHub Code Intelligence ranks and reads files via the registered GitHub reader. The standalone product journey mapper remains a reference workflow and is not invoked by the app.

Model analysis uses the employee's connected model on the configured source approved provider. When the provider, model, evidence, or validated reply is unavailable, Trace preserves source candidates and the check needed to move forward. The BigQuery support receipt is a bounded aggregate of exact taxonomy term matches under the configured managed query identity. It supports a demand signal and cannot prove deployment, a failed transition, or customer recovery.
