# OWE deployment configuration

Use [the environment template](../.env.example) for the complete list of current settings. The server loads a project-root `.env` by default. Use `--env-file` for a different file. Process environment values take precedence. The file uses one `KEY=value` per line and accepts `#` comment lines. The application does not log secret values.

## Local fixture mode

```sh
cp .env.example .env
python3 -m apps.workspace.server --env-file .env
```

OWE serves the UI and API together on fixed port `8775`. Helix’s registered local OAuth callback uses `8765`. Demo sign-in is available on local loopback. Open the app to land on Home. Pulse uses the local classifier on explicit updates. **Update Pulse** queues a background job for the selected portfolio. The app keeps snapshots, update results, and investigation records in the configured SQLite database.

## Google Workspace sign-in

Install the platform dependencies in an isolated virtual environment. Set `OWE_AUTH_MODE=google`, `OWE_WORKSPACE_DOMAIN`, and the client ID and client secret for a dedicated OAuth web application. Configure `OWE_PUBLIC_ORIGIN` and register the exact callback `{OWE_PUBLIC_ORIGIN}{OWE_GOOGLE_CALLBACK_PATH}` with Google. The default callback path is `/auth/callback`. Use HTTPS for staging or production. Production ingress should terminate TLS and forward to an approved app server. Google's ID token signature, audience, issuer, expiry, nonce, and hosted domain must pass validation for a session to be created. Launch starts Google sign-in when there is no OWE session. Safe deep links return to the requested OWE view. Google may show the account picker or consent. No employee has to register an OAuth client or set up a model key to open OWE.

For an employee rollout, configure the one Web client with an OAuth audience that covers the approved workforce. Use the Internal audience when all intended users belong to the project's Google Workspace organization. `OWE_WORKSPACE_DOMAINS` accepts a comma-separated list of exact verified Google-hosted domains and takes precedence over the single-domain setting. An email alias can differ from its account's hosted domain. Confirm the hosted domains and organizational boundary with the client owner before enabling a second domain. [Google OAuth audience settings](https://support.google.com/cloud/answer/15549945) · [Google ID token domain validation](https://developers.google.com/identity/openid-connect/openid-connect)

### Activate the current localhost app

In the ACKO-owned project, choose an OAuth **Web application** client for OWE and add the exact redirect URI `http://127.0.0.1:8775/auth/callback`. Download the Web client JSON and keep it outside the repository. Point the project-root `.env` at that file:

```dotenv
OWE_AUTH_MODE=google
OWE_WORKSPACE_DOMAIN=your-verified-workspace-domain
OWE_PORT=8775
OWE_PUBLIC_ORIGIN=http://127.0.0.1:8775
OWE_GOOGLE_CLIENT_FILE=/absolute/path/to/owe-web-client.json
```

Restart OWE. The server banner reports Google Workspace SSO when activated. Settings → Profile and the sidebar show the verified employee identity and a **Sign out** control. The startup check rejects a Desktop client JSON or a Web client missing the exact callback. The Google client ID and secret settings remain available for secret-managed deployments. [Google OAuth client setup](https://developers.google.com/identity/protocols/oauth2/web-server#creatingcred)

### Standalone Helix AI reference

Helix's standalone `AUTH_MODE=google` uses a registered Google Web application client, the `/api/auth/callback` route, a verified ACKO Workspace identity, and a server-side sign-in session. Its `AUTH_MODE=dev` reads the configured developer email. It can show the employee's name and email locally without authenticating them. The local Helix process inspected on 5 December reported `auth_mode=dev`. The standalone Google sign-in implementation was verified in the checkout, independently of that running dev process. [Helix sign-in implementation](https://github.com/ackotech/helix-ai/blob/e4635489002b2a9f9b239a2701a114908deaced8/backend/app/identity.py#L569) · [Helix local setup change](https://github.com/ackotech/helix-ai/commit/759ca639974bd7fd2897c38a43aab603c3664797)

OWE uses standalone Google Workspace sign-in. Set `OWE_GOOGLE_CALLBACK_PATH=/api/auth/callback` only when that path is registered on the OWE client at the configured OWE origin. Use the exact registered origin and callback. Use a dedicated OWE client unless the client owner has explicitly approved sharing the existing client with OWE. A Helix session, Google grant, or developer identity cannot sign in to OWE.

Helix can retain encrypted per-user Google refresh grants for scheduled reads. OWE currently checks BigQuery access during sign-in and retains the check result. Scheduled live reads would require a separately consented, encrypted and revocable data grant.

## Inherited BigQuery access

Set `OWE_BIGQUERY_PROJECT` to the execution project, `OWE_BIGQUERY_APPROVED_VIEW` to the reviewed fully qualified view, and `OWE_BIGQUERY_LOCATION` if the binding requires it. Include `https://www.googleapis.com/auth/bigquery.readonly` in the Workspace OAuth application's permitted scopes. The login callback queues a dry-run query under the employee's Google OAuth token. The token is kept in memory for the check and discarded. The app displays the recent result for that employee and binding. A missing scope, denied grant, or unavailable check leaves Home, Pulse, and Trace available.

This check verifies query permission without reading customer rows. Connecting live Pulse and Trace to BigQuery separately requires approved templates, source bindings, and identity-scoped caching. [BigQuery query API](https://docs.cloud.google.com/bigquery/docs/reference/rest/v2/jobs/query) · [BigQuery authorized views](https://docs.cloud.google.com/bigquery/docs/authorized-views)

### Workspace-managed BigQuery option

Set `OWE_BIGQUERY_SERVICE_ACCOUNT` to the approved runtime identity together with an approved view and query project. When this is configured, employees sign in to OWE without granting a personal BigQuery scope. OWE checks one approved view with a short-lived credential for the configured service account. Bind that identity to the deployed workload, or use ADC impersonation for local development. The app never substitutes an employee token if the managed identity fails. Shared runtime access is suited to approved aggregates that may be shown to the intended audience. Data exports and raw customer text require separate authorization and source rules.

For local loopback development with an approved service account key, set `OWE_BIGQUERY_SERVICE_ACCOUNT_FILE` to the absolute path of the JSON. Keep the file outside the repository in a private directory with mode `0700`. The file must be owned by the OWE process user with mode `0600`. The JSON's service account must match `OWE_BIGQUERY_SERVICE_ACCOUNT`. Staging and production use the workload identity or ADC configuration. [BigQuery authentication](https://docs.cloud.google.com/bigquery/docs/authentication) · [Service account key management](https://docs.cloud.google.com/iam/docs/best-practices-for-managing-service-account-keys)

## One Google authorization for enabled data connections

Optionally set `OWE_GOOGLE_DRIVE_FILE_ID` and `OWE_GOOGLE_SHEETS_FILE_ID` to admin-approved evidence resources. Enable the corresponding Google Drive and Sheets APIs in the OAuth client's project. OWE combines the configured BigQuery, Drive metadata, and Sheets read-only scopes with sign-in in a single request. Google can present an account picker or consent screen. OWE reuses its signed-in session for later navigation. Drive and Sheets checks verify access to the configured resource with field masks that return identifiers and status only. The connection worker discards the token after the checks.

Each source shows its result in Connections. Missing consent or file permission leaves the OWE session usable. When a source is added after login or a scope was skipped, **Authorize Google data** in Connections requests the configured Google scopes together for the same employee account. GitHub, Jira, Slack and messaging remain separate capabilities with their own credentials. [Google authorization scopes](https://developers.google.com/identity/protocols/oauth2/web-server#identify-access-scopes) · [Drive file access](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/get) · [Sheets access](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets/get)

## Model provider credentials

### ACKO GitHub access for Trace

For a single operator running OWE on localhost, the GitHub CLI connection is the shortest setup. Sign in with `gh auth login --hostname github.com --web` and complete ACKO SSO if prompted. Set `OWE_GITHUB_CLI_BINARY` to the absolute executable path, `OWE_GITHUB_CLI_EMAIL` to the operator's verified Workspace email, and `OWE_GITHUB_CLI_LOGIN` to the matching GitHub login. Restart OWE. Trace checks the active CLI account and uses its existing repository permissions for read requests. The CLI manages its own credential. This mode requires Google sign-in and a local loopback server.

For shared or deployed environments, use the GitHub App integration below.

Register a GitHub App with **Contents: Read-only** and install it on approved repositories in `ackotech`. Use `http://127.0.0.1:8775/auth/github/callback` as the local user authorization callback. Set `OWE_GITHUB_CLIENT_ID`, `OWE_GITHUB_CLIENT_SECRET`, and `OWE_GITHUB_INSTALLATION_ID` in the protected deployment environment and enable expiring user access tokens. OWE uses the existing credential encryption key for the GitHub grants. The GitHub client ID differs from its app ID. [GitHub App user authorization](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-user-access-token-for-a-github-app)

Google Workspace authenticates the employee. GitHub user authorization follows on first sign-in and returns them to the original OWE page. Existing employees can connect GitHub from Settings or retry a blocked Trace after connecting. GitHub grants each user the intersection of their repository access and the app installation. If the organization requires SAML SSO, authorize the app while that GitHub session is active. [GitHub App SAML SSO](https://docs.github.com/en/enterprise-cloud@latest/apps/maintaining-github-apps/saml-and-github-apps)

**Start Trace** searches `ackotech` automatically for linked accounts. OWE verifies the employee and installation repository scope, reads matching files at pinned commits, and records file and line links. Search uses GitHub’s default-branch index and has bounded coverage. Source references and activity are saved. The raw excerpts stay in memory for an authorized provider when `OWE_TRACE_REPO_MODEL_PROVIDER` is set. That setting governs model access separately from GitHub authorization. [GitHub Code Search](https://docs.github.com/en/rest/search/search#search-code)

For MCP-backed search, install the platform requirements and place [GitHub MCP Server v2.3.0](https://github.com/github/github-mcp-server/releases/tag/v2.3.0) on the OWE host after verifying the release artifact against GitHub's published checksum. Set `OWE_GITHUB_MCP_BINARY` to the absolute executable path. OWE starts it over local stdio with only `search_code` enabled, supplies the signed-in employee's existing GitHub App grant for that process, and records the MCP search in Trace activity. Scope confirmation and pinned file reads use the GitHub API. With no binary configured, OWE uses the direct GitHub search API. With MCP configured, a failed MCP search is surfaced in Trace for retry. Codex and OWE each have their own GitHub connection.

Signed-in Trace uses a registered local checkout when `OWE_DISCOVERY_REPO` is set. Set `OWE_TRACE_REPO_MODEL_PROVIDER` only for a provider approved to process source excerpts from that checkout. A Trace question sent through that provider searches relevant committed code at a pinned revision. Employees can separately attach a code file or paste an excerpt for their selected model. OWE stores source references with replies. The attachment itself stays in request memory.

Set `OWE_MODEL_PROVIDERS` to the approved comma-separated provider IDs. The default is `bifrost`. Set `OWE_BIFROST_ENABLED=true` and point `OWE_BIFROST_BASE_URL` at the approved gateway. The Ackathon example uses `https://lpu-hack.ackodev.com/openai`. To enable additional options, add `openai`, `anthropic`, `gemini`, or `compatible`. For `compatible`, set the trusted HTTPS base in `OWE_COMPATIBLE_MODEL_BASE_URL`. User input cannot change provider URLs.

Provision a Fernet key via the deployment secret store as `OWE_CREDENTIAL_ENCRYPTION_KEY` and preserve it across restarts. Employees add their own keys in **Settings → API keys** and pick an available default model. Verification lists models under that key and does not submit a classification prompt. The Pulse worker uses the provider and model chosen when an update was queued. Enable direct providers only after approving the workspace's model data paths. See [Settings and access](SETTINGS_AND_ACCESS.md) for integration boundaries and acceptance checks.

## Operational config

Keep environment-specific non-secret values in deployment config and inject the Google client secret and credential-encryption key at runtime. Use separate Google clients, origins, keys, and state stores across environments. The configurable `OWE_STATE_DB` is local to this prototype. A managed database, workspace entitlements, audit retention, and a supported app process are prerequisites for deploying with live customer data. `OWE_ENV=production` enforces the external-origin and sign-in rules. It does not change the synthetic source adapter to a live reader.

References: [Ackathon OpenCode setup](https://docs.google.com/document/d/1ukD6oDoFhLZNXW1KuDpI5RcWRQayHZMH/edit), [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect), [Google token verification](https://google-auth.readthedocs.io/en/latest/reference/google.oauth2.id_token.html), and [Fernet](https://cryptography.io/en/latest/fernet/).
