"""Resolve a supported route directly from pinned GitHub source text."""

from dataclasses import replace
from urllib.parse import quote

from agents.journey_mapping.static_source import candidates
from core.contracts import JourneyEvidence


def inspect_python(source, path, scope):
    if not path.endswith('.py'):
        return []
    try:
        return candidates(source, path, f'{scope.reason} {scope.api_hint} {scope.event_hint}',
                          allow_unscored=bool(scope.api_hint or scope.event_hint))
    except (SyntaxError, RecursionError, ValueError):
        return []


class PinnedJourneySources:
    def __init__(self, sources):
        self.sources = sources

    def read(self, scope, progress):
        matches = []
        for source in self.sources:
            if source.get('role') == 'supporting':
                continue
            for match in source.get('static_paths', ()):
                endpoints = {part for dep in match.dependencies
                             for part in (dep['label'].lower(), dep['label'].partition(' ')[2].lower())}
                if scope.api_hint and scope.api_hint.lower() not in endpoints:
                    continue
                if scope.event_hint and scope.event_hint.lower() not in {stage.id for stage in match.stages}:
                    continue
                matches.append((match, source))
        matches.sort(key=lambda item: item[0].score, reverse=True)
        if not matches or (len(matches) > 1 and matches[0][0].score == matches[1][0].score):
            progress('No unique supported route was resolved from the inspected GitHub files.', 'blocked')
            return None
        match, source = matches[0]
        base = f"https://github.com/ackotech/{source['repository']}/blob/{source['commit']}/{quote(source['path'], safe='/')}"

        def pinned(ref):
            return f"{base}#L{ref.rsplit(':', 1)[-1]}"

        stages = tuple(replace(stage, source_ref=pinned(stage.source_ref)) for stage in match.stages)
        progress(f'Resolved {match.entry} and its direct calls from pinned GitHub code.', 'complete')
        return JourneyEvidence(
            version='github-static-v1', workflow_id=match.entry, workflow_version=source['commit'],
            stages=stages, transitions=match.transitions, observations=(),
            entry_id=stages[0].id, outcome_id=match.outcomes[0], outcome_ids=match.outcomes,
            repository=source['repository'], git_revision=source['commit'], repo_is_synthetic=False,
            branches=tuple({**branch, 'ref': pinned(branch['ref'])} for branch in match.branches),
            dependencies=tuple({**dep, 'ref': pinned(dep['ref'])} for dep in match.dependencies),
            limitations=('Static Python route and direct calls. Runtime execution and customer outcomes require independent evidence.',),
        )
