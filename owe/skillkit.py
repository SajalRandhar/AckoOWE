"""Skill runtime: load SKILL.md contracts, enforce tool grants, record explainable decisions.

Each agent is a skill package::

    owe/skills/<name>/
        SKILL.md        contract: purpose, inputs/outputs, tools, autonomy, guardrails, abstention
        agent.py        implementation exposing run(ctx)
        evals/cases.json  behavioural checks executed by the test suite

Grants are enforced here, in code. A skill that calls a tool it did not declare gets a
ToolDenied error and the attempt is written to the audit trail.
"""
from __future__ import annotations

import importlib
import itertools
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

SKILLS_ROOT = Path(__file__).parent / 'skills'
REQUIRED = ('name', 'version', 'title', 'description', 'role', 'autonomy', 'tools', 'outputs', 'abstains_when')


class ToolDenied(PermissionError):
    pass


class SkillError(ValueError):
    pass


def parse_frontmatter(text: str) -> tuple[dict, str]:
    """Parse the YAML subset used by SKILL.md: scalars and lists of scalars."""
    m = re.match(r'^---\n(.*?)\n---\n?(.*)$', text, re.S)
    if not m:
        raise SkillError('SKILL.md must start with a --- frontmatter block')
    meta, key = {}, None
    for raw in m.group(1).splitlines():
        if not raw.strip() or raw.lstrip().startswith('#'):
            continue
        if raw.startswith('  - ') or raw.startswith('- '):
            if key is None:
                raise SkillError(f'list item without a key: {raw!r}')
            meta.setdefault(key, [])
            meta[key].append(raw.split('- ', 1)[1].strip().strip('"\''))
            continue
        k, _, v = raw.partition(':')
        key, v = k.strip(), v.strip()
        meta[key] = v.strip('"\'') if v else []
    return meta, m.group(2).strip()


@dataclass
class Skill:
    name: str
    version: str
    title: str
    description: str
    role: str
    autonomy: str
    tools: list
    outputs: list
    abstains_when: list
    guardrails: list = field(default_factory=list)
    hld_box: str = ''
    maintainers: list = field(default_factory=list)
    path: Path | None = None
    body: str = ''
    module: object = None

    @property
    def ref(self):
        return f'{self.name}@{self.version}'

    def view(self, full=False):
        d = dict(name=self.name, version=self.version, title=self.title, description=self.description,
                 role=self.role, autonomy=self.autonomy, tools=self.tools, outputs=self.outputs,
                 abstains_when=self.abstains_when, guardrails=self.guardrails, hld_box=self.hld_box, maintainers=self.maintainers,
                 path=str(self.path.relative_to(SKILLS_ROOT.parent.parent)) if self.path else None)
        if full:
            d['body'] = self.body
            evals = self.path / 'evals' / 'cases.json'
            d['evals'] = json.loads(evals.read_text()) if evals.exists() else []
        return d


def load_skill(folder: Path) -> Skill:
    meta, body = parse_frontmatter((folder / 'SKILL.md').read_text())
    missing = [k for k in REQUIRED if k not in meta]
    if missing:
        raise SkillError(f'{folder.name}: SKILL.md missing {", ".join(missing)}')
    for k in ('tools', 'outputs', 'abstains_when', 'guardrails', 'maintainers'):
        if isinstance(meta.get(k), str):
            meta[k] = [meta[k]] if meta[k] else []
    known = {k: meta[k] for k in Skill.__dataclass_fields__ if k in meta}
    skill = Skill(**known, path=folder, body=body)
    if skill.name.replace('-', '_') != folder.name:
        raise SkillError(f'{folder.name}: name {skill.name!r} does not match its folder')
    if (folder / 'agent.py').exists():
        skill.module = importlib.import_module(f'owe.skills.{folder.name}.agent')
    return skill


def load_skills(root: Path = SKILLS_ROOT) -> dict[str, Skill]:
    skills = {}
    for folder in sorted(p for p in root.iterdir() if (p / 'SKILL.md').exists()):
        s = load_skill(folder)
        skills[s.name] = s
    return skills


class Toolkit:
    """Registry of platform tools. Side-effecting tools are flagged for the audit trail."""

    def __init__(self):
        self.tools: dict[str, tuple] = {}

    def register(self, name, fn, side_effect=False, doc=''):
        self.tools[name] = (fn, side_effect, doc)

    def catalog(self):
        return [dict(name=k, side_effect=v[1], doc=v[2]) for k, v in sorted(self.tools.items())]


class Context:
    """What a skill sees when it runs: its input, granted tools and a decision recorder."""

    def __init__(self, skill: Skill, toolkit: Toolkit, ledger, now: float, input: dict):
        self.skill, self.toolkit, self.ledger, self.now, self.input = skill, toolkit, ledger, now, input
        self.calls: list[dict] = []
        self.decisions: list[dict] = []

    def tool(self, name, *args, **kw):
        if name not in self.skill.tools:
            self.calls.append(dict(tool=name, allowed=False))
            self.ledger.denied(self.skill, name, self.now)
            raise ToolDenied(f'{self.skill.ref} is not granted tool {name!r}')
        fn, side_effect, _ = self.toolkit.tools[name]
        result = fn(*args, **kw)
        if side_effect or name not in {c['tool'] for c in self.calls}:
            self.calls.append(dict(tool=name, allowed=True, side_effect=side_effect,
                                   args=[str(a)[:80] for a in args][:4]))
        return result

    def decide(self, *, kind, title, summary, subject=None, reasoning=(), evidence=(), confidence=None,
               alternatives=(), policy=(), outcome=None) -> dict:
        rec = self.ledger.record(self.skill, self.now, kind=kind, title=title, summary=summary, subject=subject,
                                 reasoning=list(reasoning), evidence=list(evidence), confidence=confidence,
                                 alternatives=list(alternatives), policy=list(policy), outcome=outcome,
                                 tool_calls=list(self.calls))
        self.decisions.append(rec)
        return rec


class Ledger:
    """Append-only decision ledger: every agent and human decision with its reasons."""

    def __init__(self, items=None):
        self.items: list[dict] = items or []
        self.ids = itertools.count(len(self.items) + 1)

    def record(self, skill, now, **rec):
        conf = rec.get('confidence')
        if isinstance(conf, (int, float)):
            rec['confidence'] = dict(score=round(conf, 2), level='high' if conf >= .8 else 'medium' if conf >= .55 else 'low')
        item = dict(id='D-%04d' % next(self.ids), t=round(now, 3), skill=skill.name if skill else 'human',
                    skill_version=skill.version if skill else None, actor=skill.title if skill else rec.pop('actor', 'Human'),
                    **rec)
        self.items.append(item)
        return item

    def human(self, now, actor, **rec):
        return self.record(None, now, actor=actor, **rec)

    def denied(self, skill, tool, now):
        self.record(skill, now, kind='guardrail', title=f'Blocked tool {tool}', subject=None,
                    summary=f'{skill.title} attempted {tool}, which its SKILL.md does not grant.',
                    reasoning=['Tool grants are enforced by the skill runtime.'], evidence=[], confidence=None,
                    alternatives=[], policy=[f'{skill.ref} tools: {", ".join(skill.tools)}'], outcome='denied',
                    tool_calls=[])

    def get(self, did):
        return next((d for d in self.items if d['id'] == did), None)
