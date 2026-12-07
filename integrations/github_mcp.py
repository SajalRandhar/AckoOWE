"""Run the approved GitHub MCP server as a read-only code search adapter."""

import asyncio
import json
import re
from os import devnull
from pathlib import Path
from typing import TypedDict


class GitHubMCPError(ValueError):
    """A safe failure to display in Trace activity."""


class SearchRepository(TypedDict):
    full_name: str


class SearchItem(TypedDict):
    repository: SearchRepository
    path: str


class SearchResult(TypedDict):
    items: list[SearchItem]
    incomplete_results: bool


class GitHubMCP:
    def __init__(self, binary: Path):
        self.binary = binary

    def search_code(self, query: str, token: str) -> SearchResult:
        # This adapter accepts only ACKO qualifiers followed by the bounded terms built by Trace.
        if not re.fullmatch(r'(?:org:ackotech|repo:ackotech/[A-Za-z0-9_.-]{1,100})(?: [a-zA-Z]{1,25}){1,3}', query):
            raise GitHubMCPError('GitHub MCP requires an ACKO code search with scoped terms.')
        try:
            return asyncio.run(self._search_code(query, token))
        except GitHubMCPError:
            raise
        except (OSError, ImportError, ExceptionGroup, ValueError, RuntimeError):
            raise GitHubMCPError('GitHub MCP could not complete the search. Check the configured server and retry.') from None

    async def _search_code(self, query: str, token: str) -> SearchResult:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        server = StdioServerParameters(
            command=str(self.binary),
            args=['stdio', '--read-only', '--toolsets=', '--tools=search_code', '--gh-host=https://github.com'],
            env={'GITHUB_PERSONAL_ACCESS_TOKEN': token},
        )
        # SDK subprocesses use pipes. The grant is scoped to this child process.
        with open(devnull, 'w') as stderr:
            async with asyncio.timeout(10), stdio_client(server, errlog=stderr) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool(
                        'search_code', {'query': query, 'perPage': 10, 'fields': ['repository', 'path']},
                    )
        if result.isError:
            raise GitHubMCPError('GitHub MCP rejected the search. Check GitHub access or retry after rate limits reset.')
        data = result.structuredContent
        if data is None and len(result.content) == 1 and result.content[0].type == 'text':
            data = json.loads(result.content[0].text)
        if not isinstance(data, dict) or not isinstance(data.get('items'), list):
            raise GitHubMCPError('GitHub MCP returned an unreadable code search result.')
        items = [
            {'repository': {'full_name': item['repository']}, 'path': item['path']}
            for item in data['items'][:10]
            if isinstance(item, dict) and isinstance(item.get('repository'), str) and isinstance(item.get('path'), str)
        ]
        return {'items': items, 'incomplete_results': data.get('incomplete_results') is True}
