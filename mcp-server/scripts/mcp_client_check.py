"""End-to-end MCP check: spawn the server over stdio, initialize a real
client session, list the tools, and call server_info. Proves the transport
and registration work, not just the modules. Run from mcp-server/:

    uv run python scripts/mcp_client_check.py
"""
from __future__ import annotations

import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

EXPECTED = [
    "bq_query", "bq_list_datasets", "bq_list_tables", "bq_describe_table",
    "bq_search_catalog", "bq_get_query_job", "gh_get_file_contents",
    "gh_list_repo_tree", "gh_search_code", "gh_list_commits", "gh_get_commit",
    "server_info", "validate_journey_outputs",
]


async def main() -> int:
    params = StdioServerParameters(command=sys.executable, args=["-m", "acko_owe_mcp"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = sorted(t.name for t in (await session.list_tools()).tools)
            print(f"tools registered ({len(tools)}):", ", ".join(tools))
            missing = [name for name in EXPECTED if name not in tools]
            if missing:
                print("MISSING TOOLS:", missing)
                return 1
            result = await session.call_tool("server_info", {})
            text = result.content[0].text if result.content else ""
            print("--- server_info ---")
            print(text[:600])
            failed = getattr(result, "is_error", None)
            if failed is None:
                failed = getattr(result, "isError", False)  # SDK v1 name
            if failed or '"bq_project"' not in text:
                print("MCP CLIENT CHECK FAILED")
                return 1

            import json

            result = await session.call_tool("validate_journey_outputs", {"output_dir": "."})
            payload = json.loads(result.content[0].text if result.content else "{}")
            print("--- validate_journey_outputs('.') ---")
            print("passed:", payload.get("passed"), "exit_code:", payload.get("exit_code"))
            if payload.get("passed") is not True:
                print("MCP CLIENT CHECK FAILED (validator did not pass)")
                return 1
            print("MCP CLIENT CHECK PASSED")
            return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
