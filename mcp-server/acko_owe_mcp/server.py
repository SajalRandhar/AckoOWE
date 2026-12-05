"""FastMCP wiring for the acko-owe-data server.

The tool docstrings below are the agent-facing contract: they state what is
enforced, what must be cited, and what an agent must never infer. Keep them in
sync with .cursor/skills/product-journey-mapper/reference/evidence-rules.md.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

try:  # MCP Python SDK v2: FastMCP was renamed to MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:  # MCP Python SDK v1.9+: original location
    from mcp.server.fastmcp import FastMCP

from .bigquery_tools import BigQueryTools
from .config import Config
from .github_tools import GitHubTools

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_VALIDATOR = (
    REPO_ROOT / ".cursor" / "skills" / "product-journey-mapper" / "scripts" / "validate_outputs.py"
)

cfg = Config()

INSTRUCTIONS = f"""Shared, read-only data access for ACKO OWE journey mapping.
Discipline encoded in these tools - follow it, never work around it:
- BigQuery: exactly one SELECT/WITH statement (DML/DDL/CALL/scripts refused);
  a dry run must fit the {cfg.bq_max_bytes:,}-byte budget before anything executes;
  results are capped at {cfg.bq_max_rows:,} rows; PII-named columns only pass inside
  SHA256(...), ideally TO_HEX(SHA256(CONCAT(@case_salt, col))) so the salt stays
  server-side; always cite job_id and console_url as evidence.
- Evidence rules: a name match is a candidate, not evidence; n=0 means no
  evidence, never zero duration; null means unknown; missing is not failure;
  observed percentiles are descriptive statistics, never SLAs; run the
  fulfilment-middle discovery pass before calling any graph complete
  (.cursor/skills/product-journey-mapper/reference/middle-layer-discovery.md).
- GitHub: strictly read-only; cite the file path and a pinned commit SHA;
  source code alone never proves deployed behavior.
- Every journey output must pass validate_journey_outputs before it ships."""

mcp = FastMCP("acko-owe-data", instructions=INSTRUCTIONS)
bq = BigQueryTools(cfg)
gh = GitHubTools(cfg)


def _dump(payload: dict) -> str:
    return json.dumps(payload, indent=1, default=str)


@mcp.tool()
def bq_query(sql: str, max_rows: int | None = None) -> str:
    """Run exactly ONE read-only BigQuery SELECT/WITH statement (project and
    location: see server_info). Refuses DML/DDL/CALL/scripts and multi-statement
    requests; a dry run must fit the byte budget before anything executes;
    results are row-capped; PII-named columns only pass inside SHA256(...).
    Returns job_id + console_url - cite them as evidence. n=0 / null mean no
    evidence, never zero."""
    return _dump(bq.query(sql, max_rows))


@mcp.tool()
def bq_list_datasets() -> str:
    """List datasets in the configured BigQuery project (metadata read)."""
    return _dump(bq.list_datasets())


@mcp.tool()
def bq_list_tables(dataset: str, max_results: int = 200) -> str:
    """List tables in one dataset (metadata read; no scan). A name match is a
    candidate, not evidence - classify before use."""
    return _dump(bq.list_tables(dataset, max_results))


@mcp.tool()
def bq_describe_table(dataset: str, table: str) -> str:
    """Describe one table: schema, partitioning, clustering, size, type, and a
    console URL. Unpartitioned tables must always be filtered (see journey maps)."""
    return _dump(bq.describe_table(dataset, table))


@mcp.tool()
def bq_search_catalog(term: str, max_rows: int = 500) -> str:
    """Name-match search for tables/views across the region's INFORMATION_SCHEMA.
    A hit is a candidate, not evidence. Always run a second pass with operational
    vocabulary (underwriting, KYC, medical evaluation, scheduling) - the
    fulfilment middle lives outside the money-path vocabulary."""
    return _dump(bq.search_catalog(term, max_rows))


@mcp.tool()
def bq_get_query_job(job_id: str) -> str:
    """Fetch a past BigQuery job (statement type, bytes, timing, query text) to
    verify or re-cite evidence for a number already published in a journey map."""
    return _dump(bq.get_query_job(job_id))


@mcp.tool()
def gh_get_file_contents(owner: str, repo: str, path: str = "/", ref: str | None = None) -> str:
    """Read a file (or list a directory) from GitHub. Read-only. Pass ref=<branch
    or SHA> to pin evidence; cite the path and SHA. No write endpoints exist."""
    return _dump(gh.get_contents(owner, repo, path, ref))


@mcp.tool()
def gh_list_repo_tree(
    owner: str, repo: str, ref: str = "HEAD", path_prefix: str | None = None, max_entries: int = 2000
) -> str:
    """List a repository's file tree (optionally under a prefix, at a ref).
    Read-only; use it to locate handlers, entities, and migrations."""
    return _dump(gh.get_tree(owner, repo, ref, path_prefix, max_entries))


@mcp.tool()
def gh_search_code(query: str, per_page: int = 20) -> str:
    """GitHub code search (add repo:/org: qualifiers). A hit is a lead, not
    evidence - read the file at a pinned commit before claiming anything."""
    return _dump(gh.search_code(query, per_page))


@mcp.tool()
def gh_list_commits(owner: str, repo: str, path: str | None = None, per_page: int = 20) -> str:
    """List commits (optionally for one file) to pin code evidence to a SHA."""
    return _dump(gh.list_commits(owner, repo, path, per_page))


@mcp.tool()
def gh_get_commit(owner: str, repo: str, ref: str) -> str:
    """Get one commit's message, stats, and changed files. Pin the SHA in the
    journey map when citing code evidence."""
    return _dump(gh.get_commit(owner, repo, ref))


@mcp.tool()
def server_info() -> str:
    """Report this server's enforced configuration (budgets, caps, allowlists,
    auth bindings). No secrets are ever included. Check this first in a new
    session to learn what is available and what is gated."""
    return _dump(cfg.summary())


@mcp.tool()
def validate_journey_outputs(output_dir: str) -> str:
    """Run the product-journey-mapper artifact validator against an output
    directory (absolute, or relative to the repo root). Every journey must pass
    before it ships; a red validator means the output is wrong, not the tool.
    Exemplars that must stay green: the repo root (motor) and
    journey-maps/health_payment_policy."""
    validator = Path(cfg.validator_path) if cfg.validator_path else DEFAULT_VALIDATOR
    if not validator.is_file():
        return _dump(
            {"error": f"validator not found at {validator}", "hint": "set VALIDATOR_PATH"}
        )
    target = Path(output_dir)
    if not target.is_absolute():
        target = REPO_ROOT / target
    if not target.is_dir():
        return _dump({"error": f"output directory not found: {target}"})
    proc = subprocess.run(
        [sys.executable, str(validator), str(target)],
        capture_output=True,
        text=True,
        timeout=900,
    )
    return _dump(
        {
            "exit_code": proc.returncode,
            "passed": proc.returncode == 0,
            "validator": str(validator),
            "output_dir": str(target),
            "stdout": proc.stdout[-6000:],
            "stderr": proc.stderr[-1500:],
        }
    )


class _BearerAuth:
    """Minimal ASGI middleware: when MCP_AUTH_TOKEN is set, HTTP requests must
    present 'Authorization: Bearer <token>' or receive 401."""

    def __init__(self, app, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        if headers.get("authorization") != f"Bearer {self.token}":
            body = b'{"error": "unauthorized: set Authorization: Bearer <token>"}'
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


def main() -> None:
    if cfg.transport in ("http", "streamable-http", "streamable_http"):
        try:
            import uvicorn
        except ImportError as exc:  # pragma: no cover
            raise SystemExit(
                "HTTP transport needs uvicorn: uv sync --extra http (or pip install '.[http]')"
            ) from exc
        if hasattr(mcp, "streamable_http_app"):
            app = mcp.streamable_http_app()
            if cfg.auth_token:
                app = _BearerAuth(app, cfg.auth_token)
            print(
                f"acko-owe-data serving streamable-http on {cfg.host}:{cfg.port}/mcp "
                f"(auth {'required' if cfg.auth_token else 'NOT set - do not expose publicly'})",
                file=sys.stderr,
            )
            uvicorn.run(app, host=cfg.host, port=cfg.port)
        else:  # pragma: no cover - older SDK
            print(
                "mcp SDK lacks streamable_http_app(); serving without custom auth - "
                "set MCP_AUTH_TOKEN and upgrade mcp>=1.9 for bearer enforcement",
                file=sys.stderr,
            )
            mcp.run(transport="streamable-http")
    else:
        mcp.run()  # stdio: for a local, single-user client


if __name__ == "__main__":
    main()
