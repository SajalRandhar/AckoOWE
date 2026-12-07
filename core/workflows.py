import json
from dataclasses import dataclass
from pathlib import Path

from core.contracts import Stage


@dataclass(frozen=True)
class Workflow:
    id: str
    version: str
    entry: str
    outcome: str
    stages: tuple[Stage, ...]
    transitions: tuple[tuple[str, str], ...]


def load_workflow(path: Path) -> Workflow:
    data = json.loads(path.read_text())
    stages = tuple(Stage(**node) for node in data['stages'])
    ids = {stage.id for stage in stages}
    edges = tuple((edge['from'], edge['to']) for edge in data['transitions'])
    entry, outcome = data['entry'], data['outcome']
    if not data['id'] or not data['version'] or len(ids) != len(stages) or entry not in ids or outcome not in ids:
        raise ValueError(f'Workflow {path.name} has invalid stage IDs, entry or outcome.')
    if any(source not in ids or target not in ids for source, target in edges) or len(set(edges)) != len(edges):
        raise ValueError(f'Workflow {path.name} has invalid or duplicate transitions.')
    reachable = {entry}
    while True:
        expanded = reachable | {target for source, target in edges if source in reachable}
        if expanded == reachable:
            break
        reachable = expanded
    if ids != reachable:
        raise ValueError(f'Workflow {path.name} contains stages unreachable from its entry.')
    return Workflow(data['id'], data['version'], entry, outcome, stages, edges)
