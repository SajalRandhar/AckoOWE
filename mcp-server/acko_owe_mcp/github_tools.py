"""Read-only GitHub tools for code discovery (repo, tree, file, search, commits).

The server implements no write endpoints at all - there is no code path that
can push, merge, comment, or change a repository, even with a write-capable
token attached. Deployments should still use a fine-grained PAT with
Contents: Read-only and Metadata: Read-only (see README).
"""
from __future__ import annotations

import base64

from .config import Config
from .guards import GuardError

API_VERSION = "2022-11-28"
MAX_FILE_CHARS = 200_000


class GitHubUnavailable(RuntimeError):
    """The request failed (missing token, rate limit, or access)."""


class GitHubTools:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._client = None

    def _http(self):
        if self._client is None:
            import httpx  # lazy: stdio-only users still get a fast server start

            headers = {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
            }
            if self.cfg.github_token:
                headers["Authorization"] = f"Bearer {self.cfg.github_token}"
            self._client = httpx.Client(
                base_url="https://api.github.com", headers=headers, timeout=30.0
            )
        return self._client

    def _check_repo(self, owner: str, repo: str) -> None:
        if self.cfg.github_repo_allowlist:
            key = f"{owner}/{repo}".lower()
            if key not in {entry.lower() for entry in self.cfg.github_repo_allowlist}:
                raise GuardError(f"{key} is outside the configured repo allowlist")

    def _get(self, path: str, params: dict | None = None) -> dict:
        if not self.cfg.github_token:
            raise GitHubUnavailable(
                "GITHUB_TOKEN is not set on this deployment - only public repos are "
                "reachable unauthenticated, and rate limits are 60/hour"
            )
        response = self._http().get(path, params=params)
        if response.status_code == 404:
            raise GitHubUnavailable(f"GitHub 404: {path} - check owner/repo/ref/path")
        if response.status_code == 403 and "rate limit" in response.text.lower():
            raise GitHubUnavailable("GitHub rate limit reached - GITHUB_TOKEN missing?")
        if response.status_code == 401:
            raise GitHubUnavailable("GitHub 401 - the configured token was rejected")
        try:
            response.raise_for_status()
        except Exception as exc:
            raise GitHubUnavailable(f"GitHub {response.status_code}: {response.text[:200]}") from exc
        return response.json()

    # ------------------------------------------------------------------- tools
    def get_contents(self, owner: str, repo: str, path: str = "/", ref: str | None = None) -> dict:
        self._check_repo(owner, repo)
        params = {"ref": ref} if ref else None
        data = self._get(f"/repos/{owner}/{repo}/contents/{path.strip('/')}", params)
        if isinstance(data, list):
            return {
                "type": "directory",
                "entries": [
                    {"name": e["name"], "type": e["type"], "size": e.get("size")}
                    for e in data
                ],
            }
        if data.get("encoding") == "base64":
            text = base64.b64decode(data["content"]).decode("utf-8", "replace")
            truncated = len(text) > MAX_FILE_CHARS
            return {
                "type": "file",
                "path": data.get("path"),
                "sha": data.get("sha"),
                "size": data.get("size"),
                "truncated": truncated,
                "content": text[:MAX_FILE_CHARS],
                "note": "cite the file path and this commit SHA as evidence" if ref else
                        "pass ref=<branch|sha> to pin the evidence to a commit",
            }
        return {"type": data.get("type"), "path": data.get("path"), "sha": data.get("sha")}

    def get_tree(
        self,
        owner: str,
        repo: str,
        ref: str = "HEAD",
        path_prefix: str | None = None,
        max_entries: int = 2000,
    ) -> dict:
        self._check_repo(owner, repo)
        data = self._get(
            f"/repos/{owner}/{repo}/git/trees/{ref}", params={"recursive": "1"}
        )
        entries = data.get("tree", [])
        if path_prefix:
            prefix = path_prefix.strip("/")
            entries = [e for e in entries if e["path"].startswith(prefix)]
        truncated = bool(data.get("truncated")) or len(entries) > max_entries
        return {
            "ref": ref,
            "truncated": truncated,
            "entries": [
                {"path": e["path"], "type": e["type"], "size": e.get("size")}
                for e in entries[:max_entries]
            ],
        }

    def search_code(self, query: str, per_page: int = 20) -> dict:
        data = self._get("/search/code", params={"q": query, "per_page": min(int(per_page), 100)})
        allowlist = {entry.lower() for entry in self.cfg.github_repo_allowlist}
        items = []
        for it in data.get("items", []):
            full_name = it["repository"]["full_name"]
            if allowlist and full_name.lower() not in allowlist:
                continue
            items.append(
                {
                    "repo": full_name,
                    "path": it["path"],
                    "sha": it.get("sha"),
                    "url": it.get("html_url"),
                }
            )
        return {
            "total_count": data.get("total_count"),
            "items": items,
            "note": "a search hit is a lead, not evidence - read the file at a pinned "
                    "commit before claiming anything about deployed behavior",
        }

    def list_commits(
        self, owner: str, repo: str, path: str | None = None, per_page: int = 20
    ) -> dict:
        self._check_repo(owner, repo)
        params: dict = {"per_page": min(int(per_page), 100)}
        if path:
            params["path"] = path
        data = self._get(f"/repos/{owner}/{repo}/commits", params)
        return {
            "commits": [
                {
                    "sha": c["sha"],
                    "date": c["commit"]["committer"]["date"],
                    "author": (c["commit"].get("author") or {}).get("name"),
                    "message": (c["commit"].get("message") or "").splitlines()[0],
                }
                for c in data
            ]
        }

    def get_commit(self, owner: str, repo: str, ref: str) -> dict:
        self._check_repo(owner, repo)
        c = self._get(f"/repos/{owner}/{repo}/commits/{ref}")
        return {
            "sha": c["sha"],
            "date": c["commit"]["committer"]["date"],
            "message": c["commit"].get("message", ""),
            "stats": c.get("stats"),
            "files": [
                {
                    "filename": f["filename"],
                    "status": f["status"],
                    "additions": f.get("additions"),
                    "deletions": f.get("deletions"),
                }
                for f in c.get("files", [])[:100]
            ],
            "note": "pin this SHA in the journey map when citing code evidence",
        }
