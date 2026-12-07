import json
import re
from pathlib import Path
from subprocess import SubprocessError

from agents.journey_mapping.static_source import Candidate, candidates
from core.contracts import IssueScope, JourneyEvidence, Observation
from domains.support.discovery_catalog import BINDINGS
from integrations.git_discovery import GitSnapshot, demo_repository


def api_matches(candidate: Candidate, hint: str) -> bool:
    return bool(hint) and any(
        item['kind'] in {'Entry API', 'Outbound API'}
        and hint.casefold() in {item['label'].casefold(), item['label'].partition(' ')[2].casefold()}
        for item in candidate.dependencies
    )


def event_matches(candidate: Candidate, hint: str) -> bool:
    return bool(hint) and any(stage.id.casefold() == hint.casefold() for stage in candidate.stages)


class JourneySources:
    def __init__(self, runtime: Path, approved_repository: Path | None, *, use_fixtures: bool = True):
        self.runtime = runtime
        self.approved_repository = approved_repository
        self.use_fixtures = use_fixtures

    def available_source(self, scope: IssueScope) -> str | None:
        if self.approved_repository is not None:
            return 'the registered Git checkout'
        if self.use_fixtures and (scope.id in BINDINGS or scope.api_hint or scope.event_hint):
            return 'the synthetic Git fixtures and their evidence extract'
        return None

    def read(self, scope: IssueScope, progress) -> JourneyEvidence | None:
        demo = self.approved_repository is None
        binding = BINDINGS.get(scope.id) if demo else None
        if self.available_source(scope) is None:
            progress('Checked the local source catalog. No demo route matched the problem.', 'blocked')
            return None

        if not demo:
            registered = [(self.approved_repository.name, self.approved_repository)]
        else:
            base = Path(__file__).parents[1] / 'domains'
            registered = [('Motor checkout demo', base / 'payments' / 'discovery_repo'),
                          ('Support journeys demo', base / 'support' / 'discovery_repo')]
            if binding:
                registered = [registered[0 if scope.id == 'policy-document' else 1]]

        limitations = ['Static call order shows a code path. Runtime records can corroborate states independently.']
        goal = f"{scope.intent or scope.reason} {scope.api_hint} {scope.event_hint}"
        tokens = set(re.findall(r'[a-z0-9]+', goal.lower()))

        def score(item):
            match, repo_label, _ = item
            source_matches = int(api_matches(match, scope.api_hint)) + int(event_matches(match, scope.event_hint))
            return (source_matches, int(repo_label.casefold() == scope.repository_hint.casefold()), match.score)

        matches = []
        try:
            for label, source in registered:
                progress(f'Opening {label}', 'running')
                repo = demo_repository(source, self.runtime) if demo else source
                snapshot = GitSnapshot.open(repo)
                progress(f'Pinned Git commit {snapshot.commit[:12]}', 'complete')
                inventory = snapshot.inventory()
                inventory.sort(key=lambda item: (-len(tokens & set(re.findall(r'[a-z0-9]+', item[0].lower()))), item[0]))
                if len(inventory) > 24:
                    limitations.append(f'Scanned 24 of {len(inventory)} eligible Python files in {label}. Other paths may exist.')
                for path, oid in inventory[:24]:
                    try:
                        progress(f'Reading {path} for routes, events and direct calls', 'running')
                        matches.extend((match, label, snapshot) for match in candidates(
                            snapshot.text(oid), path, goal, binding,
                            allow_unscored=bool(scope.api_hint or scope.event_hint)))
                        progress(f'Inspected {path}', 'complete')
                    except (SyntaxError, UnicodeError):
                        limitations.append(f'Could not parse {path}. Its call paths are unknown.')

            if demo and binding is None:
                matches = [item for item in matches if score(item)[0]]
            else:
                matches = [item for item in matches if score(item)[0] or item[0].score]
            matches.sort(key=score, reverse=True)
            if not matches or (len(matches) > 1 and score(matches[0]) == score(matches[1])):
                progress('Could not resolve a unique route from the registered sources and hints.', 'blocked')
                return None
            selected, repo_label, snapshot = matches[0]
            if scope.repository_hint:
                matched = scope.repository_hint.casefold() == repo_label.casefold()
                message = (f'Matched the repository hint to {repo_label}' if matched else
                           f'The repository hint did not match the selected path. Used {repo_label}.')
                progress(message, 'complete' if matched else 'blocked')
                if not matched:
                    limitations.append(message)
            progress(f'Resolved entry handler {selected.entry}', 'complete')
            for name, hint, matched in (('API', scope.api_hint, api_matches(selected, scope.api_hint)),
                                        ('Event', scope.event_hint, event_matches(selected, scope.event_hint))):
                if hint:
                    message = f'{name} hint matched the code path.' if matched else f'{name} hint was not found in the resolved code path.'
                    progress(message, 'complete' if matched else 'blocked')
                    if not matched:
                        limitations.append(message)
            ids = {stage.id for stage in selected.stages}
            signals = json.loads(snapshot.text(f'{snapshot.commit}:signals.json')) if demo else {}
            if signals:
                progress('Read the synthetic event, database and support-call extract', 'complete')
        except (OSError, SubprocessError, ValueError):
            progress('The registered Git source or its evidence extract could not be read.', 'blocked')
            return None

        standalone = demo and (scope.sample_case_ids is None or (repo_label != 'Motor checkout demo' and not scope.sample_case_ids))
        observed_ids = {row[0] for row in signals.get('observations', []) if row[1] in ids}

        def included(case):
            in_selection = standalone or scope.sample_case_ids is None or case in scope.sample_case_ids
            return in_selection and case in observed_ids

        observations = tuple(Observation(*row) for row in signals.get('observations', []) if row[1] in ids and included(row[0]))
        calls = tuple({'case': row[0], 'ref': row[1], 'summary': row[2]} for row in signals.get('calls', []) if included(row[0]))
        stages = selected.stages
        if scope.id == 'unknown-motor' and demo:
            limitations.append('The support triage route is known. The underlying customer journey remains unclassified.')
        if standalone:
            limitations.append('Synthetic examples illustrate the journey independently of any selected Pulse tickets.')
        if not observations:
            limitations.append('No runtime observations are linked to this selection.')
        return JourneyEvidence(
            version=signals.get('version', 'git-only'), workflow_id=selected.entry, workflow_version=snapshot.commit[:12],
            stages=stages, transitions=selected.transitions,
            observations=observations, entry_id=stages[0].id, outcome_id=selected.outcomes[0],
            repository=repo_label, git_revision=snapshot.commit,
            dependencies=selected.dependencies, support_signals=calls, repo_is_synthetic=demo, limitations=tuple(limitations),
            outcome_ids=selected.outcomes, branches=selected.branches, standalone_examples=standalone,
        )
