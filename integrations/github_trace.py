"""Read-only, bounded source discovery for the ACKO GitHub organization."""

import base64
import json
import re
from pathlib import PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPSHandler, Request, build_opener

from integrations.bifrost import NoRedirect
from integrations.github_mcp import GitHubMCP, GitHubMCPError
from integrations.https import verified_tls_context
from integrations.trace_code import SECRET, SOURCE_TYPES, terms


ORG = 'ackotech'
REPOSITORY = re.compile(r'[A-Za-z0-9_.-]{1,100}')
SYMPTOM_TERMS = {'missing', 'pending', 'never', 'still', 'waiting', 'issue', 'problem', 'failed', 'failure', 'error'}
COMMIT = re.compile(r'[a-f0-9]{40}')


class GitHubSourceError(ValueError):
    pass


def github_request(path, token, payload=None):
    headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/vnd.github+json',
               'X-GitHub-Api-Version': '2026-03-10'}
    body = json.dumps(payload).encode() if payload is not None else None
    if body:
        headers['Content-Type'] = 'application/json'
    request = Request('https://api.github.com' + path, data=body, headers=headers)
    try:
        with build_opener(NoRedirect(), HTTPSHandler(context=verified_tls_context())).open(request, timeout=5) as response:
            return json.loads(response.read(600_000))
    except HTTPError as error:
        code = error.code
        rate_limited = bool(error.headers and error.headers.get('X-RateLimit-Remaining') == '0')
        error.close()
        if code == 429 or (code == 403 and rate_limited):
            raise GitHubSourceError('GitHub rate-limited this request. Retry after the search limit resets.') from None
        if code in {401, 403, 404, 422}:
            raise GitHubSourceError(f'GitHub returned {code}. Check that the app is installed on ackotech and can read the selected repositories.') from None
        raise GitHubSourceError(f'GitHub returned {code}. Retry the trace when GitHub is available.') from None
    except (URLError, TimeoutError, UnicodeError, ValueError):
        raise GitHubSourceError('The GitHub request timed out or returned an unreadable response.') from None


def repo_hint(hint):
    value = hint.strip().removeprefix('https://github.com/').removesuffix('.git').rstrip('/')
    if '/' in value:
        owner, _, value = value.partition('/')
        if owner.casefold() != ORG:
            return None
    return value if REPOSITORY.fullmatch(value) and value not in {'.', '..'} else None


SUPPORTING_PATHS = {'constant', 'constants', 'types', 'schemas', 'models', 'fixtures', 'tests', 'test', 'docs'}


def source_role(path):
    parts = PurePosixPath(path.lower()).parts
    stem = PurePosixPath(path.lower()).stem
    if SUPPORTING_PATHS.intersection(parts[:-1]) or stem.startswith(('test_', 'types.', 'constants.')):
        return 'supporting'
    return 'implementation_candidate'


def valid_path(path):
    if not isinstance(path, str) or len(path) > 400 or not path.endswith(SOURCE_TYPES):
        return False
    parts = PurePosixPath(path).parts
    return bool(parts) and all(not part.startswith('.') and part not in {'/', 'vendor', 'node_modules', 'secrets', 'credentials', 'dist'}
                               for part in parts)


class GitHubTrace:
    def __init__(self, token_factory, repository_access, mcp: GitHubMCP | None = None, *, request=None, inspect_code=None):
        self.token_factory = token_factory
        self.repository_access = repository_access
        self.mcp = mcp
        self.request = request
        self.inspect_code = inspect_code

    def read(self, path, token):
        return (self.request or github_request)(path, token)

    def inspect(self, scope, progress):
        def emit(label, status='complete'):
            progress({'label': label, 'status': status})

        emit('Checking your linked GitHub access for ACKO', 'running')
        try:
            token = self.token_factory(scope.github_principal)
            allowed, truncated = self.repository_access(token)
            if not allowed:
                emit('GitHub reported zero ACKO repositories available to this connection.', 'blocked')
                return []
            emit(f'GitHub confirmed read scope across {len(allowed)} approved ACKO repositories')
            if truncated:
                emit('Repository enumeration reached its limit. Search coverage may be partial.', 'blocked')
            return self.search(scope, token, emit, allowed)
        except (GitHubSourceError, GitHubMCPError) as error:
            emit(str(error), 'blocked')
            return []

    def search(self, scope, token, emit, allowed):
        hint = repo_hint(scope.repository_hint) if scope.repository_hint else None
        if scope.repository_hint and not hint:
            emit('Provide an ackotech repository name or its GitHub repository URL.', 'blocked')
            return []
        if hint and f'{ORG}/{hint}'.casefold() not in allowed:
            emit('This GitHub repository is outside the verified read scope for this account.', 'blocked')
            return []
        brief = ' '.join((scope.cluster_label or scope.reason, scope.journey, scope.api_hint, scope.event_hint))
        keywords = terms(re.sub(r'\S+@\S+', '', brief))
        # GitHub search receives source terms, never full customer text, IDs or email addresses.
        keywords = {item for item in keywords if item.isascii() and item.isalpha() and len(item) <= 25}
        if not keywords:
            emit('Add a service, handler, or event name so GitHub can search for the implementation.', 'blocked')
            return []
        qualifier = f'repo:{ORG}/{hint}' if hint else f'org:{ORG}'
        focus = (terms(scope.cluster_label or scope.reason) & keywords) - SYMPTOM_TERMS
        journey_context = (terms(scope.journey) & keywords) - focus - SYMPTOM_TERMS
        context = ((terms(scope.lob) & keywords) - focus - SYMPTOM_TERMS) | journey_context
        ordered = (sorted(focus, key=lambda word: (-len(word), word)) + sorted(journey_context)
                   + sorted(context - journey_context) + sorted(keywords - focus - context - SYMPTOM_TERMS)) or sorted(keywords)
        queries = list(dict.fromkeys((' '.join(ordered[:3]), ' '.join(ordered[:2]), ordered[0])))
        candidates = {}
        for query in queries:
            scoped_query = f'{qualifier} {query}'
            if self.mcp:
                emit(f'Searching {qualifier} for {query} via GitHub MCP', 'running')
                data = self.mcp.search_code(scoped_query, token)
            else:
                emit(f'Searching {qualifier} for {query}', 'running')
                data = self.read('/search/code?' + urlencode({'q': scoped_query, 'per_page': 10}), token)
            if data.get('incomplete_results'):
                emit('GitHub returned an incomplete search index result.', 'blocked')
            for item in data.get('items', []):
                full_name = item.get('repository', {}).get('full_name', '')
                owner, _, name = full_name.partition('/')
                path = item.get('path', '')
                if (full_name.casefold() in allowed and owner.casefold() == ORG and REPOSITORY.fullmatch(name)
                        and name not in {'.', '..'} and valid_path(path) and (not hint or hint.casefold() == name.casefold())):
                    candidates.setdefault((name, path), None)
            emit(f'GitHub returned {len(candidates)} eligible source paths so far')
            if len(candidates) >= 12:
                break
        if not candidates:
            emit('No matching source paths in the GitHub search index. Share a repository or a handler name to narrow the search.', 'blocked')
            return []

        sources = []
        commits = {}
        def path_score(item):
            path_terms = terms(' '.join(item))
            return 3 * len(path_terms & focus) + 2 * len(path_terms & context)

        for repository, path in sorted(candidates, key=path_score, reverse=True)[:8]:
            try:
                if repository not in commits:
                    revisions = self.read(f'/repos/{ORG}/{repository}/commits?per_page=1', token)
                    commits[repository] = revisions[0].get('sha', '') if revisions else ''
                sha = commits[repository]
                if not COMMIT.fullmatch(sha):
                    continue
                result = self.read_source(token, repository, path, sha, keywords, scope=scope)
                if result:
                    matched = terms(f"{repository} {path} {result['code']}")
                    if not hint and focus and len(matched & focus) < min(2, len(focus)):
                        continue
                    required_context = journey_context or context
                    if not hint and not scope.intent and required_context and not matched & required_context:
                        continue
                    result['role'] = source_role(path)
                    relevance = 3 * len(matched & focus) + len(matched & context) + path_score((repository, path))
                    sources.append(((result['role'] == 'implementation_candidate', relevance), result))
                    emit(f'Inspected {ORG}/{repository}/{path} at {sha[:12]}')
            except GitHubSourceError as error:
                emit(f'{ORG}/{repository}/{path}: {error}', 'blocked')
        if not sources:
            emit('No eligible matches could be confirmed at a pinned Git revision.', 'blocked')
        return [result for _, result in sorted(sources, key=lambda item: item[0], reverse=True)[:4]]

    def reopen(self, references, scope):
        token = self.token_factory(scope.github_principal)
        allowed, _ = self.repository_access(token)
        keywords = terms(scope.cluster_label or scope.reason)
        sources = []
        for reference in references[:4]:
            if f"{ORG}/{reference['repository']}".casefold() not in allowed:
                continue
            source = self.read_source(token, reference['repository'], reference['path'], reference['commit'], keywords)
            if source:
                sources.append(source)
        return sources

    def read_source(self, token, repository, path, sha, keywords, *, scope=None):
        if not repo_hint(repository) or '/' in repository or not valid_path(path) or not COMMIT.fullmatch(sha):
            return None
        response = self.read(f'/repos/{ORG}/{repository}/contents/{quote(path, safe="/")}?ref={sha}', token)
        if response.get('type') != 'file' or response.get('encoding') != 'base64' or not 0 < response.get('size', 0) <= 120_000:
            return None
        try:
            code = base64.b64decode(''.join(response['content'].split()), validate=True).decode('utf-8')
        except (ValueError, KeyError):
            return None
        if SECRET.search(code):
            return None
        lines = code.splitlines()
        scores = [len(terms(line) & keywords) for line in lines]
        if not scores or not (max(scores) or terms(path) & keywords):
            return None
        center = scores.index(max(scores))
        start, end = max(0, center - 8), min(len(lines), center + 15)
        static_paths = self.inspect_code(code, path, scope) if self.inspect_code and scope else []
        return {'static_paths': static_paths, 'repository': repository, 'path': path, 'commit': sha, 'label': f'{repository}/{path}',
                'source': f'{ORG}/{repository}/{path}:{start + 1}–{end} @ {sha}',
                'url': f'https://github.com/{ORG}/{repository}/blob/{sha}/{quote(path, safe="/")}#L{start + 1}-L{end}',
                'code': '\n'.join(f'{i}: {line}' for i, line in enumerate(lines[start:end], start + 1))[:3000]}
