# Integration toolkit

OWE Engineering owns the integration boundary. Git readers use approved checkout paths and pinned revisions. Model adapters verify and use per-employee keys against configured provider endpoints. The default adapter speaks the OpenAI-compatible protocol used by Bifrost. The Anthropic adapter uses Messages. Provider selection comes from the deployment allowlist. See [Settings and access](../docs/SETTINGS_AND_ACCESS.md) for vendor references and pending live connector bindings.

## ACKO GitHub source discovery

OWE Engineering owns `github_identity.py` and `github_trace.py`. The worker starts on **Start Trace**. It uses an encrypted grant from the current employee's GitHub App authorization, enumerates the repository intersection, then searches the `ackotech` default-branch index. It reads matched source files at immutable commits and emits findings as file and line references. This is static source evidence. The worker never runs repository code or changes a repository. See the [deployment and authorization instructions](../docs/DEPLOYMENT_CONFIGURATION.md#acko-github-access-for-trace).

`github_mcp.py` adapts the optional GitHub MCP backend to the same bounded search result contract. It allows scoped `ackotech` queries and only calls `search_code` over local stdio using the employee's GitHub grant. Each search times out after 10 seconds. Tool failures are shown in Trace activity without persisting raw MCP responses or credentials. The worker checks each returned repository against its verified scope before fetching files from GitHub.


### Local GitHub CLI

OWE Engineering also owns `github_cli.py`. For a loopback instance with Google sign-in, set `OWE_GITHUB_CLI_BINARY` to the absolute path to `gh`, `OWE_GITHUB_CLI_EMAIL` to the operator's verified Google email, and `OWE_GITHUB_CLI_LOGIN` to their GitHub login. The operator signs in using `gh auth login --hostname github.com --web`; ACKO SSO and repository permissions are enforced by GitHub. This mode takes precedence over GitHub App and MCP search settings. It uses GET requests through the CLI, checks the active login before discovery and source reopens, and keeps GitHub credentials in the CLI's credential store. Connection errors appear in Trace activity.

### Trace warehouse support receipt

OWE Engineering owns the support adapter in `bigquery_access.py`. For the registered support view, Trace uses a managed query identity, a bounded reporting window and a fixed parameterized aggregate. The result includes the matching count, period, taxonomy terms and BigQuery job ID. It carries no ticket rows. A custom problem or subgroup without approved taxonomy bindings receives a source gap.
