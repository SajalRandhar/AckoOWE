from dataclasses import asdict

from core.contracts import IssueScope, JourneyReader

VERSION = 'git-mapper-4'


def map_journey(scope: IssueScope, reader: JourneyReader | None, progress=None) -> dict:
    activity = []

    def record(label, status):
        event = {'label': label, 'status': status}
        activity.append(event)
        if progress:
            progress(event)

    record('Scoped the submitted problem' if scope.intent else 'Scoped the selected Pulse problem', 'complete')
    evidence = reader.read(scope, record) if reader else None
    if evidence is None:
        record('No supported path matched in the available Git source', 'blocked')
        return {
            'status': 'needs_sources', 'mapper_version': VERSION, 'evidence_version': None,
            'workflow_id': None, 'workflow_version': None, 'transitions': [], 'sample_cases': 0, 'stages': [], 'sources': [],
            'activity': activity,
            'finding': 'Trace could not resolve a supported code path from the available repository. Its customer states are still unknown.',
        }

    cases = {obs.case_id for obs in evidence.observations}
    stages = []
    cases_by_stage = {}
    for stage in evidence.stages:
        observations = [obs for obs in evidence.observations if obs.stage_id == stage.id]
        seen = {obs.case_id for obs in observations}
        cases_by_stage[stage.id] = seen
        stages.append({
            **asdict(stage), 'observed_cases': len(seen), 'missing_cases': len(cases - seen),
            'evidence': [asdict(obs) for obs in observations],
        })
    sources = sorted({obs.source for obs in evidence.observations})
    for stage in stages:
        reach = {stage['id']}
        while True:
            more = reach | {target for source, target in evidence.transitions if source in reach}
            if reach == more:
                break
            reach = more
        excluded = set().union(*(cases_by_stage[terminal] for terminal in evidence.outcome_ids if terminal not in reach))
        excluded -= cases_by_stage[stage['id']]
        stage['eligible_cases'] = len(cases - excluded)
        stage['missing_cases'] = stage['eligible_cases'] - stage['observed_cases']
    record(f'Found {len(evidence.dependencies)} API, handler and database references', 'complete')
    evidence_label = 'Found independent synthetic examples' if evidence.standalone_examples else 'Linked to the selected problem'
    record(f'{evidence_label} · {len(cases)} runtime samples and {len(evidence.support_signals)} call signals',
           'complete' if cases else 'blocked')
    record(f'Built the diagram from {len(stages)} states declared in code', 'complete')
    return {
        'status': 'evidence_review' if cases else 'code_only', 'mapper_version': VERSION, 'evidence_version': evidence.version,
        'workflow_id': evidence.workflow_id, 'workflow_version': evidence.workflow_version,
        'entry_id': evidence.entry_id, 'outcome_id': evidence.outcome_id,
        'outcome_ids': evidence.outcome_ids, 'branches': evidence.branches,
        'transitions': [{'from': source, 'to': target, 'co_observed_cases': len(cases_by_stage[source] & cases_by_stage[target])}
                        for source, target in evidence.transitions],
        'sample_cases': len(cases), 'standalone_examples': evidence.standalone_examples, 'stages': stages,
        'sources': sources, 'activity': activity,
        'repository': evidence.repository, 'git_revision': evidence.git_revision, 'dependencies': evidence.dependencies,
        'support_signals': evidence.support_signals, 'repo_is_synthetic': evidence.repo_is_synthetic, 'limitations': evidence.limitations,
        'finding': ('The path comes from committed code. Independent synthetic examples show which states were observed.'
                    if evidence.standalone_examples and cases else
                    'The path comes from committed code. Linked records show which states were observed.' if cases else
                    'The path comes from committed code. Runtime evidence is unavailable for this selection.'),
    }
