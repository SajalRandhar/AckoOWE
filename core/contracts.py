from dataclasses import dataclass
from collections.abc import Callable
from typing import Protocol


@dataclass(frozen=True)
class IssueScope:
    id: str
    lob: str
    journey: str
    reason: str
    start: str
    end: str
    source_version: str
    taxonomy_version: str
    cluster_path: tuple[str, ...] = ()
    cluster_label: str | None = None
    sample_case_ids: tuple[str, ...] | None = None
    snapshot_at: str | None = None
    ticket_count: int | None = None
    intent: str | None = None
    repository_hint: str = ''
    api_hint: str = ''
    event_hint: str = ''
    draft_suggestion: dict[str, str] | None = None
    github_principal: str = ''


@dataclass(frozen=True)
class Stage:
    id: str
    label: str
    proof: str
    source_ref: str | None = None
    function: str | None = None


@dataclass(frozen=True)
class Observation:
    case_id: str
    stage_id: str
    source: str
    reference: str


@dataclass(frozen=True)
class JourneyEvidence:
    version: str
    workflow_id: str
    workflow_version: str
    stages: tuple[Stage, ...]
    transitions: tuple[tuple[str, str], ...]
    observations: tuple[Observation, ...]
    entry_id: str
    outcome_id: str
    repository: str = ''
    git_revision: str = ''
    dependencies: tuple[dict, ...] = ()
    support_signals: tuple[dict, ...] = ()
    repo_is_synthetic: bool = True
    limitations: tuple[str, ...] = ()
    outcome_ids: tuple[str, ...] = ()
    branches: tuple[dict, ...] = ()
    standalone_examples: bool = False


class JourneyReader(Protocol):
    def read(self, scope: IssueScope, progress: Callable[[str, str], None]) -> JourneyEvidence | None: ...
