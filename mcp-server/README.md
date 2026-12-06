# acko-owe-data — shared, guarded MCP server

**The problem this solves:** journey discovery worked so far because one person
hand-wired personal `gh` and BigQuery credentials on one machine. That cannot be
the onboarding path for every product user — and every journey-mapping agent
re-implementing the evidence rules by memory is how rules get broken.

This server centralizes both connections **once** and enforces the evidence
rules **in code**. Product users connect a single MCP endpoint (URL + one
bearer token for shared deployments, or one local command) — they never touch
warehouse credentials, service-account keys, or `gcloud`/`gh` logins.

- **BigQuery**: read-only discovery for journey mapping (the same queries the
  motor/health maps used), guarded.
- **GitHub**: read-only code discovery (tree, file, search, commits) — no write
  endpoints exist anywhere in this server.
- **Validator**: the product-journey-mapper artifact validator as a tool, so
  "keep it green" is one call from any agent.

Credentials live **only** in the environment of the machine or deployment that
runs the server — never in this repo, never in tool responses.

## What is mechanically enforced

| Rule | Enforcement |
|---|---|
| Read-only queries | Exactly one statement, must start with `SELECT`/`WITH`. DML, DDL, `CALL`, scripting, and multi-statement requests are refused; comments and string literals cannot hide keywords (they are blanked before the scan). |
| Cost guard | A **dry run** must report bytes within `BQ_MAX_BYTES_BILLED` (default 15 GB, the same cap discovery used) before anything executes; the job itself runs with `maximum_bytes_billed` set. No override path exists. |
| Result size | Rows capped at `BQ_MAX_ROWS` (default 5,000); responses report `truncated` and `total_rows`. |
| PII never projected | Column names matching the blocklist (phone, email, pan, aadhaar, dob, address, IMEI, …) only pass **inside `SHA256(...)`**. Use `TO_HEX(SHA256(CONCAT(@case_salt, col)))` — with `CASE_SALT` configured the salt is bound server-side and never appears in queries, agent context, or artifacts. |
| Scoping (optional) | `BQ_DATASET_ALLOWLIST` bounds reachable datasets; `GITHUB_REPO_ALLOWLIST` bounds reachable repos. |
| Evidence discipline | Every query response carries `job_id` + `console_url` to cite; catalog hits are labeled candidates-not-evidence; the server instructions restate the journey-mapper rules (n=0, no mean, percentiles ≠ SLAs). |

## Tools

`bq_query`, `bq_list_datasets`, `bq_list_tables`, `bq_describe_table`,
`bq_search_catalog` (remember the mandatory second pass with operational
vocabulary — see the skill's `reference/middle-layer-discovery.md`),
`bq_get_query_job`, `gh_get_file_contents`, `gh_list_repo_tree`,
`gh_search_code`, `gh_list_commits`, `gh_get_commit`, `server_info`,
`validate_journey_outputs`.

## Run locally (single user, stdio)

```bash
cd mcp-server
uv sync                      # creates .venv with all dependencies
uv run python scripts/smoke_test.py        # guards + live checks if creds exist
uv run acko-owe-mcp                        # stdio server
```

BigQuery: `gcloud auth application-default login` (ADC). GitHub: fine-grained
PAT with **Contents: Read-only + Metadata: Read-only** in `GITHUB_TOKEN`.
Optional `CASE_SALT` to enable `@case_salt` binding. All variables: see
[`.env.example`](.env.example).

Register the local server in an OpenCode V2 config (project `opencode.json(c)`
or global `~/.config/opencode/opencode.json(c)`):

```jsonc
{ "$schema": "https://opencode.ai/config.json",
  "mcp": { "servers": { "acko-owe-data": {
      "type": "local",
      "command": ["uv", "run", "--directory", "mcp-server", "acko-owe-mcp"],
      "environment": { "GITHUB_TOKEN": "{env:GITHUB_TOKEN}" }
  } } } }
```

`{env:NAME}` pulls the value from your environment — never inline a token.
Equivalent CLI: `opencode mcp add acko-owe-data --env GITHUB_TOKEN='{env:GITHUB_TOKEN}' -- uv run --directory mcp-server acko-owe-mcp`.

If you already have the GitHub CLI, you can feed its token instead of minting
a PAT — put `export GITHUB_TOKEN="$(gh auth token)"` in your shell profile.

## Deploy once, everyone connects (streamable-http)

**Current status (owner decision, 2026-12-06): the team runs local stdio (above); this deployment is deferred.** The guide stays ready for when the team wants zero-setup onboarding — until then, nothing below is required.

1. **BigQuery service account** (least privilege, no key files in the repo):
   ```bash
   gcloud iam service-accounts create acko-owe-data-mcp
   gcloud projects add-iam-policy-binding storm-wall-185017 \
     --member "serviceAccount:acko-owe-data-mcp@storm-wall-185017.iam.gserviceaccount.com" \
     --role roles/bigquery.metadataViewer
   # repeat for roles/bigquery.dataViewer and roles/bigquery.jobUser
   ```
2. **GitHub token**: fine-grained PAT, Contents/Metadata read-only, scoped to
   the repos discovery needs (e.g. the `ackotech` services).
3. **Deploy** (Cloud Run example, region near the warehouse):
   ```bash
   gcloud run deploy acko-owe-data-mcp --source mcp-server \
     --region asia-south1 --service-account acko-owe-data-mcp \
     --set-env-vars BQ_PROJECT=storm-wall-185017,BQ_LOCATION=asia-south1 \
     --set-secrets GITHUB_TOKEN=acko-owe-data-github:latest
   ```
   Set `MCP_AUTH_TOKEN` (from Secret Manager) so the endpoint requires
   `Authorization: Bearer <token>`; distribute only that token. Stricter
   alternative: `--no-allow-unauthenticated` and grant
   `roles/run.invoker` to the team's Google group.
4. **Teammates connect** (one URL, one token — no credentials on their machines):
   - **OpenCode (V2 config)** — remote server with a bearer header:
     ```jsonc
     { "$schema": "https://opencode.ai/config.json",
       "mcp": { "servers": { "acko-owe-data": {
           "type": "remote",
           "url": "https://acko-owe-data-mcp-<hash>-asia-south1.a.run.app/mcp",
           "oauth": false,
           "headers": { "Authorization": "Bearer {env:ACKO_OWE_MCP_TOKEN}" }
     } } } }
     ```
     or via CLI:
     `opencode mcp add acko-owe-data --url <url>/mcp --header 'Authorization=Bearer {env:ACKO_OWE_MCP_TOKEN}'`
     (export `ACKO_OWE_MCP_TOKEN` in your shell; `{env:...}` keeps the token out of
     config files). Under Code Mode the tools appear as
     `tools.acko_owe_data.<tool>(...)`, and the server's evidence-rules
     instructions are added to the agent's system prompt automatically.
   - **Cursor** (`.cursor/mcp.json`): `{ "mcpServers": { "acko-owe-data": { "url": "<url>/mcp", "headers": { "Authorization": "Bearer <token>" } } } }`
   - **Claude Desktop**: `npx mcp-remote <url>/mcp --header "Authorization: Bearer <token>"`.

## Guard tests

```bash
uv run python tests/test_guards.py   # or: uv run pytest tests
```

Covers: read-only acceptance, every write/script/multi-statement refusal,
comment and string camouflage, PII projection refusals, `SHA256` carve-outs,
alias handling, and dataset allowlist scoping. No credentials needed.

## Deliberately not exposed

No application-API calls, no webhook replay, no DML/DDL, no write endpoints of
any kind, no credential echo, no salt echo. If a rule blocks legitimate work,
change the rule via review — never work around it.
