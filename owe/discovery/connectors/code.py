"""Code search for reverse-engineering where journey states are produced.

Two backends, used together when both are configured:
  * local clones (OWE_CODE_DIRS=/path/a:/path/b) searched with `git grep`/`grep` (fast, no rate limit)
  * GitHub REST code search (GITHUB_TOKEN or `gh auth token`, OWE_GITHUB_ORG)
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from ..config import settings
from ..guards import Denied

SKIP_DIRS = {"node_modules", ".git", "dist", "build", "vendor", "__pycache__", ".next", "coverage", "target"}
SECRET_LINE = re.compile(r"(password|secret|api[_-]?key|token|private[_-]?key)\s*[:=]\s*['\"][^'\"]{6,}", re.I)


def _redact(line: str) -> str:
    return SECRET_LINE.sub(lambda m: m.group(1) + "=<redacted>", line)


def github_token() -> str:
    """Your own GitHub credentials: env token, else the GitHub CLI login, else the github.com login git keeps
    (macOS Keychain / credential helper). Read-only use; never stored by OWE."""
    if settings.github_token:
        return settings.github_token
    import os
    import shutil
    gh = shutil.which("gh") or next((p for p in (str(Path(__file__).resolve().parents[3] / ".owe" / "tools" / "gh" / "bin" / "gh"), "/opt/homebrew/bin/gh", "/usr/local/bin/gh") if os.path.exists(p)), None)
    if gh:
        try:
            out = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, timeout=10)
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        out = subprocess.run(["git", "credential", "fill"], input="protocol=https\nhost=github.com\n\n",
                             capture_output=True, text=True, timeout=10,
                             env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"})
        if out.returncode == 0:
            for line in out.stdout.splitlines():
                if line.startswith("password="):
                    return line.split("=", 1)[1].strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


class Code:
    def __init__(self):
        self.dirs = [Path(d).expanduser() for d in settings.code_dirs if Path(d).expanduser().exists()]
        self._token = None
        self._last_search = 0.0

    @property
    def token(self) -> str:
        if self._token is None:
            self._token = github_token()
        return self._token

    def configured(self) -> dict:
        return {"local_dirs": [str(d) for d in self.dirs],
                "github": bool(self.token and settings.github_org), "github_org": settings.github_org}

    # -- search -------------------------------------------------------------------------
    def search(self, query: str, repo: str | None = None, limit: int = 25) -> dict:
        query = (query or "").strip()
        if not query or len(query) > 200:
            raise Denied("code query must be 1-200 characters")
        hits, sources, notes = [], [], []
        if self.dirs:
            sources.append("local clones")
            hits += self._grep(query, repo, limit)
        if self.token and settings.github_org and len(hits) < limit:
            sources.append(f"GitHub org:{settings.github_org}")
            try:
                hits += self._github(query, repo, limit - len(hits))
            except Denied as exc:
                notes.append(str(exc))
        if not sources:
            raise Denied("no code source configured: set OWE_CODE_DIRS (local clones) and/or "
                         "GITHUB_TOKEN + OWE_GITHUB_ORG in .env")
        return {"hits": hits[:limit], "searched": sources, "notes": notes}

    def _grep(self, query: str, repo: str | None, limit: int) -> list[dict]:
        hits = []
        roots = []
        for d in self.dirs:
            if (d / ".git").exists():
                roots.append(d)
            else:
                roots += [c for c in sorted(d.iterdir()) if c.is_dir() and not c.name.startswith(".")]
        if repo:
            roots = [r for r in roots if r.name == repo] or roots
        for root in roots:
            if (root / ".git").exists():
                cmd = ["git", "-C", str(root), "grep", "-n", "-I", "-i", "-E", "--max-count=5", query]
            else:
                cmd = ["grep", "-rnIiE", "--max-count=5", *[f"--exclude-dir={s}" for s in SKIP_DIRS], query, str(root)]
            try:
                out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            except subprocess.TimeoutExpired:
                continue
            for line in out.stdout.splitlines():
                path, _, rest = line.partition(":")
                lineno, _, text = rest.partition(":")
                path = os.path.relpath(path, root) if os.path.isabs(path) else path
                if any(part in SKIP_DIRS for part in Path(path).parts) or not lineno.isdigit():
                    continue
                hits.append({"repo": root.name, "path": path, "line": int(lineno),
                             "text": _redact(text.strip())[:240], "source": "local"})
                if len(hits) >= limit:
                    return hits
        return hits

    def _gh(self, url: str, accept: str = "application/vnd.github+json") -> dict:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.token}", "Accept": accept,
                                                   "X-GitHub-Api-Version": "2022-11-28"})
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            raise Denied(f"GitHub {exc.code}: {exc.read().decode(errors='replace')[:300]}") from exc
        except urllib.error.URLError as exc:
            raise Denied(f"GitHub unreachable: {exc.reason}") from exc

    def _github(self, query: str, repo: str | None, limit: int) -> list[dict]:
        # GitHub code search allows ~10 requests/minute; keep a gap between calls.
        wait = 6.5 - (time.time() - self._last_search)
        if wait > 0:
            time.sleep(wait)
        self._last_search = time.time()
        terms = re.sub(r"[\\^$()|\[\]{}*+?]", " ", query).strip()  # GitHub search is not regex
        scope = f"repo:{settings.github_org}/{repo}" if repo else f"org:{settings.github_org}"
        q = urllib.parse.quote(f"{terms} {scope}")
        data = self._gh(f"https://api.github.com/search/code?q={q}&per_page={min(limit, 30)}",
                        accept="application/vnd.github.text-match+json")
        hits = []
        for item in data.get("items", []):
            frag = " … ".join(m.get("fragment", "") for m in item.get("text_matches", [])[:2])
            hits.append({"repo": item["repository"]["name"], "path": item["path"], "line": None,
                         "text": _redact(" ".join(frag.split()))[:300], "source": "github",
                         "url": item.get("html_url")})
        return hits

    # -- read ---------------------------------------------------------------------------
    def read(self, repo: str, path: str, start: int = 1, end: int | None = None) -> dict:
        if ".." in Path(path).parts:
            raise Denied("path may not contain '..'")
        start = max(1, int(start or 1))
        end = int(end or start + 80)
        end = min(end, start + 200)
        text = None
        for d in self.dirs:
            for root in ([d] if (d / ".git").exists() else [d / repo]):
                if root.name == repo and (root / path).is_file():
                    text = (root / path).read_text(errors="replace")
                    src = "local"
                    break
        if text is None:
            if not (self.token and settings.github_org):
                raise Denied(f"{repo}/{path} not found locally and GitHub is not configured")
            data = self._gh(f"https://api.github.com/repos/{settings.github_org}/{repo}/contents/"
                            f"{urllib.parse.quote(path)}")
            text = base64.b64decode(data.get("content", "")).decode(errors="replace")
            src = "github"
        lines = text.splitlines()
        snippet = [{"n": i, "text": _redact(lines[i - 1])} for i in range(start, min(end, len(lines)) + 1)]
        return {"repo": repo, "path": path, "start": start, "end": min(end, len(lines)),
                "total_lines": len(lines), "lines": snippet, "source": src}


TRACK_CALL = re.compile(
    r"""(?:analytics|segment|amplitude|track(?:Event)?|logEvent|sendEvent|trackEvent)\s*[\.(]\s*"""
    r"""(?:track\s*\()?\s*['"`]([A-Za-z0-9_ .:\-/]{3,80})['"`]""")


def extract_event_names(text: str) -> list[str]:
    return sorted({m.group(1) for m in TRACK_CALL.finditer(text)})
