"""Plan bounded skill use from the workflow and available runtime capabilities."""

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from core.contracts import IssueScope


CATALOG = Path(__file__).parents[1] / 'agents' / 'enterprise_skills' / 'release' / 'catalog.json'
ROUTER_VERSION = '1.0.0'


@dataclass(frozen=True)
class SkillStep:
    skill: str
    version: str
    label: str
    status: str
    reason: str
    handler: str | None = None


# These checks identify evidence gaps. They cannot add a handler to a run.
TRACE_SPECIALISTS = (
    ('owe-bigquery-lineage', 'Warehouse lineage', r'\b(?:bigquery|warehouse|sql|table) (?:lineage|dependencies)\b',
     'This request asks about warehouse dependencies. A scoped metadata reader is required.'),
    ('owe-payments-state-reconciliation', 'Payment reconciliation', r'\b(?:reconcil\w*|settlement|ledger)\b',
     'This request points to settlement or reconciliation. Gateway and ledger evidence is required.'),
    ('owe-telemetry-coverage-audit', 'Telemetry coverage', r'\b(?:telemetry coverage|missing instrumentation|instrumentation gaps?)\b',
     'This request asks about telemetry coverage. An approved event inventory and observations are required.'),
    ('owe-outcome-evidence-verification', 'Outcome verification', r'\b(?:verify (?:the )?(?:fix|recovery|remediation)|proof of recovery)\b',
     'Verifying recovery requires an approved outcome definition and fresh, authoritative evidence.'),
)

HANDLERS = {
    'owe-journey-discovery': 'trace.map_journey',
    'owe-github-code-intelligence': 'trace.inspect_pinned_sources',
    'owe-issue-taxonomy': 'pulse.classify',
}


class SkillCatalog:
    def __init__(self):
        manifest = json.loads(CATALOG.read_text(encoding='utf-8'))
        self.version = manifest['release_version']
        self.skills = {entry['name']: entry for entry in manifest['skills']}
        routed = set(HANDLERS) | {skill for skill, *_ in TRACE_SPECIALISTS}
        if len(self.skills) != manifest['total_skills'] or not routed.issubset(self.skills):
            raise ValueError('OWE skill catalog is inconsistent with the runtime registry.')
        for name, item in self.skills.items():
            if (not re.fullmatch(r'owe-[a-z0-9-]+', name) or item['path'] != f'skills/{name}/SKILL.md'
                    or not (CATALOG.parent / item['path']).is_file()):
                raise ValueError(f'OWE skill {name} has an invalid reference path.')

    def inventory(self) -> dict:
        return {'catalog_version': self.version, 'router_version': ROUTER_VERSION, 'skills': [
            {**item, 'runtime_handler': HANDLERS.get(item['name'])} for item in self.skills.values()
        ]}

    def reference(self, name: str) -> dict | None:
        item = self.skills.get(name)
        if item is None:
            return None
        return {'name': name, 'version': item['version'], 'reference_only': True,
                'markdown': (CATALOG.parent / item['path']).read_text(encoding='utf-8')}

    def step(self, skill: str, label: str, reason: str, *, ready: bool = False) -> SkillStep:
        handler = HANDLERS[skill] if ready else None
        return SkillStep(skill, self.skills[skill]['version'], label, 'selected' if ready else 'blocked', reason, handler)

    def trace(self, scope: IssueScope, source: str | None, *, github=False) -> dict:
        target = scope.intent or scope.cluster_label or scope.reason
        steps = [self.step('owe-journey-discovery', 'Journey discovery',
                           f'Uses {source} to look for the relevant code path and evidence.' if source else
                           'Connect a Git source for automated discovery, or supply code in the conversation.', ready=bool(source))]
        if github:
            steps.append(self.step('owe-github-code-intelligence', 'GitHub code intelligence',
                                   'Ranks matching files and inspects them at pinned commits.', ready=True))
        for skill, title, pattern, reason in TRACE_SPECIALISTS:
            if re.search(pattern, target, re.IGNORECASE):
                steps.append(self.step(skill, title, reason))
        return self.plan('trace', steps)

    def pulse(self, *, classify: bool, fixture: bool) -> dict:
        steps = []
        if classify:
            reason = ('Fixture assignments classify examples into the approved issue taxonomy.' if fixture else
                      'The selected model assigns examples to approved issue categories. Source records determine the counts.')
            steps.append(self.step('owe-issue-taxonomy', 'Issue taxonomy', reason, ready=True))
        return self.plan('pulse', steps)

    def plan(self, workflow: str, steps: list[SkillStep]) -> dict:
        return {'workflow': workflow, 'catalog_version': self.version, 'router_version': ROUTER_VERSION,
                'steps': [asdict(step) for step in steps]}
