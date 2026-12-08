"""OWE engine: wires the HLD together.

Design & publish:  Journey Mapping skill → Journey Manager (human) → Publisher skill
Monitor & recover: source events → state machine → Analyst → Supervision → Doer | Human
                   → fresh source evidence advances the run (never an action receipt)
Fix:               Code-Fix skill learns from Git → engineer approves → Release skill deploys

The engine owns state and enforces gates; skills own judgement and explain it.
"""
from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
from contextlib import closing
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
import threading
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

from owe import fixture_monitor, fixture_recovery, fixture_repo
from owe.discovery.connectors.deployments import HostRegistry
from owe.journey_approval import journey_digest, node_digest, unapproved_nodes
from owe.skills.publisher.agent import validate as validate_journey
from owe.skills.supervision.agent import OPEN, playbook_for
from owe.skillkit import Context, Ledger, Toolkit, load_skills
from owe.storage.artifact_store import ArtifactStore
from owe.world import ServiceRuntime, World

DEFAULT_SETTINGS = dict(
    speed=1.0,                 # virtual minutes per real second
    doer_recovery_sla=10, human_recovery_sla=45, doer_max_attempts=2,
    auto_code_fix=True, analyst_every=5, demo_specialists=False,
    escalation=['Specialist', 'Team lead', 'Head of operations'],
    people={'Policy Operations': ['Pooja N.', 'Sameer K. (lead)', 'Anita V. (head)'],
            'Customer Experience': ['Farah Q.', 'Dev R. (lead)', 'Anita V. (head)'],
            'Payments Operations': ['Manish T.', 'Lata B. (lead)', 'Anita V. (head)'],
            'Payments': ['Karan S.', 'Ritika R. (lead)', 'Vikram A. (EM)'],
            'Document Services': ['Neha I.', 'Omar F. (lead)', 'Vikram A. (EM)'],
            'Policy Platform': ['Arjun M.', 'Isha P. (lead)', 'Vikram A. (EM)']},
    # Evidence arrives late from some sources. Measured in production on 2026-12-05:
    # SureOS comms history ~1-6 h behind, SES email events ~3.6 days (p50). Scaled to demo minutes.
    source_lag={'SureOS comms history': 4, 'SES email events': 12},
    journey_manager='Satya (Journey Manager)', engineer='Karan S.', comms_eta_min=90,
)
INTENT = 'Customer pays for a motor policy and receives the policy PDF.'
WARMUP_MIN = 360
EPOCH_LABEL = '2026-12-05T03:00:00+05:30'  # virtual minute 0


class Engine:
    def __init__(self, state_dir: Path, seed: int = 7, fresh: bool = False):
        self.dir = Path(state_dir).resolve()
        if fresh and self.dir.exists():
            shutil.rmtree(self.dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.artifacts = ArtifactStore(self.dir / 'agent_artifacts.sqlite3')
        self.lock = threading.RLock()
        self.monitor_source = fixture_monitor.FixtureSource(EPOCH_LABEL)
        self.repo = fixture_repo.build(self.dir / 'repos' / 'motor-checkout-service')
        self.ops_repo = fixture_repo.build_ops(self.dir / 'repos' / 'acko-ops-console')
        self.k8s_repo = fixture_repo.build_kubernetes(self.dir / 'repos' / 'acko-kubernetes')
        self.hosts = self._load_hosts()
        self.runtime = ServiceRuntime(self.repo, self.dir / 'deploy')
        self.world = World(self.runtime, seed=seed, on_event=self.on_source_event)
        self.pending = []  # (visible_t, event) for sources that land late
        self.skills = load_skills()
        self.toolkit = Toolkit()
        self._register_tools()
        self.paused = False
        self._stop = threading.Event()
        self._last_analyst = -1e9
        self._dirty = False
        if (self.dir / 'state.json').exists() and not fresh:
            self._load()
        else:
            self._init_state()

    # ------------------------------------------------------------------ state
    def _load_hosts(self):
        """Host registry: a live infrastructure scan if one is cached locally,
        else the fixture manifests. Hosts are facts read from deployment repos,
        never guessed; every fixture host is labelled so cURLs built from it
        stay candidate-tier until a live scan replaces it."""
        root = Path(__file__).resolve().parents[1]
        for path in (os.environ.get('OWE_HOST_REGISTRY'), root / '.owe' / 'host_registry.json'):
            if path and Path(path).exists():
                return HostRegistry.from_file(Path(path))
        return HostRegistry.from_fixture(self.k8s_repo)

    def _init_state(self):
        self.settings = json.loads(json.dumps(DEFAULT_SETTINGS))
        self.ledger = Ledger()
        self.journey = dict(id='motor-payment-to-policy-pdf', name='Motor payment → Policy PDF', intent=INTENT,
                            draft=None, versions=[], active=None)
        self.runs, self.problems, self.assignments, self.fixes = {}, {}, {}, {}
        self.notifications, self.feed, self.deploys = [], [], []
        self.series = defaultdict(lambda: defaultdict(int))
        sha = self.runtime.deploy('main')
        self.deploys.append(dict(sha=sha, t=0.0, by='baseline', note='Production at start of demo'))
        self.world.advance(WARMUP_MIN)  # six hours of source history before OWE is switched on
        self.log('system', f'Connected to source events: {len(self.world.events):,} events from {len(self.world.orders):,} customers in the last 6 h.')

    def _load(self):
        d = json.loads((self.dir / 'state.json').read_text())
        self._pending_ids = d.get('pending', [])
        self.settings = {**json.loads(json.dumps(DEFAULT_SETTINGS)), **d['settings']}
        self.ledger = Ledger(d['ledger'])
        self.journey, self.runs, self.problems = d['journey'], d['runs'], d['problems']
        if not self.artifacts.list('journey'):
            old_ids = {}
            for old in d.get('journeybook', []):
                new = self.artifacts.create_version(kind='journey', identity=old['journey_id'],
                    name=old['name'], status=old['status'], digest=old['digest'],
                    payload=old['snapshot'], at=old['saved_t'])
                old_ids[old['id']] = new['id']
            if self.journey.get('draft') and self.journey['draft'].get('journeybook_id') in old_ids:
                self.journey['draft']['journeybook_id'] = old_ids[self.journey['draft']['journeybook_id']]
        self._migrate_guardrails()
        self._migrate_node_properties()
        self.assignments, self.fixes = d['assignments'], d['fixes']
        self.notifications, self.feed, self.deploys = d['notifications'], d['feed'], d['deploys']
        self.series = defaultdict(lambda: defaultdict(int), {int(k): defaultdict(int, v) for k, v in d['series'].items()})
        self.runtime.deploy(self.deploys[-1]['sha'])
        self.world.load(d['world'])
        db_path = self.dir / 'analyst_cases.sqlite3'
        if db_path.exists():
            self.monitor_source.ingest(self.world.events)
            with closing(sqlite3.connect(db_path)) as db:
                db.row_factory = sqlite3.Row
                self.monitor_source.refresh_alerts(db, self.journey['id'])
        byid = {ev.id: ev for ev in self.world.events}
        self.pending = [(t, byid[i]) for t, i in self._pending_ids if i in byid]

    def _migrate_guardrails(self):
        """Drafts saved before the guardrail rubric existed get a floor; a looser tier is raised to it."""
        from owe.guardrail_rubric import assess
        draft = self.journey.get('draft')
        if not draft or draft.get('status') == 'published':
            return
        for st in draft.get('states', []):
            g = st.get('guardrail')
            if g and 'floor' not in g:
                g.setdefault('rubric', {'exception': ['exception']}.get(st.get('kind')) or
                             (['terminal'] if st.get('kind') in ('success', 'closed') else None))
                st['guardrail'] = assess(g, f"{st['id']} {st.get('label', '')}" if not g.get('rubric') else '')

    def _migrate_node_properties(self):
        """Drafts saved before node properties existed get their honest defaults.

        A backfilled node is a changed configuration: its approval (and the journey's)
        reset, because the digest the old receipt bound no longer describes the node.
        """
        from owe.skills.journey_mapping.properties import backfill_node
        draft = self.journey.get('draft')
        if not draft or draft.get('status') == 'published':
            return
        changed = False
        for st in draft.get('states', []):
            if 'recovery_automation' not in st:
                backfill_node(st, draft.get('journey_id'))
                st.update(approval=None, review_checks={}, draft_status='unsaved', saved_digest=None)
                changed = True
        if changed:
            draft['journey_approval'] = None

    def save(self):
        with self.lock:
            data = dict(settings=self.settings, ledger=self.ledger.items, journey=self.journey,
                        runs=self.runs,
                        problems=self.problems, assignments=self.assignments, fixes=self.fixes,
                        notifications=self.notifications[-300:], feed=self.feed[-400:], deploys=self.deploys,
                        series={k: dict(v) for k, v in self.series.items()}, world=self.world.dump(),
                        pending=[(t, ev.id) for t, ev in self.pending])
            tmp = self.dir / 'state.json.tmp'
            tmp.write_text(json.dumps(data))
            tmp.replace(self.dir / 'state.json')
            self._dirty = False

    @property
    def now(self):
        return self.world.t

    @property
    def journeybook(self):
        return self.artifacts.list('journey')

    def log(self, kind, text, ref=None):
        self.feed.append(dict(t=round(self.now, 3), kind=kind, text=text, ref=ref))
        self._dirty = True

    # ------------------------------------------------------------------ tools
    def _git(self, *args, cwd=None):
        p = subprocess.run(['git', '-C', str(cwd or self.repo), *args], capture_output=True, text=True,
                           env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
        if p.returncode:
            raise RuntimeError(p.stderr.strip() or p.stdout.strip())
        return p.stdout

    def _register_tools(self):
        T = self.toolkit
        T.register('git.read', lambda *a: self._git(*a), doc='Read-only git: log, show, ls-tree, diff, blame.')
        T.register('ops.read', lambda *a: self._git(*a, cwd=self.ops_repo),
                    doc='Read-only git on the internal ops console repository (recovery endpoints).')
        T.register('deployments.read', lambda: self.hosts.view(),
                    doc='Service host registry mined from infrastructure manifests, all branches. Read-only.')
        T.register('git.worktree', self._tool_worktree, True, 'Create an isolated branch worktree for a fix.')
        T.register('files.write', self._tool_write, True, 'Write a file inside an OWE worktree only.')
        T.register('tests.run', self._tool_tests, doc="Run the repository's unit tests in a worktree.")
        T.register('git.commit', self._tool_commit, True, 'Commit on an owe/* branch inside its worktree.')
        T.register('git.merge', self._tool_merge, True, 'Merge an approved owe/* branch into main.')
        T.register('service.deploy', self._tool_deploy, True, 'Deploy a commit to the running service.')
        T.register('fixture.recover', self._dispatch_doer_recovery, True, 'Resolve and execute a queued demo recovery assignment.')
        T.register('notify.send', self._tool_notify, True, 'Send an alert to a person or channel.')
        T.register('journey.read', lambda: self.journey, doc='Read draft and published journey versions.')
        T.register('journey.activate', self._tool_activate, True, 'Activate a compiled journey version.')
        T.register('runs.read', lambda: self.runs, doc='Read state-machine runs.')
        T.register('orders.read', lambda oid=None: self.world.orders if oid is None else self.world.orders[oid],
                   doc='Read customer order attributes (masked).')
        T.register('events.read', lambda: self.world.events, doc='Read proven source events.')
        T.register('errors.read', lambda: self.world.errors, doc='Read service error logs.')
        T.register('tickets.read', lambda: {k: o.ticket for k, o in self.world.orders.items() if o.ticket},
                   doc='Read customer support contacts (Pulse).')
        T.register('problems.read', lambda: self.problems, doc='Read Analyst problems.')
        T.register('fixes.read', lambda: self.fixes, doc='Read code fixes.')
        T.register('assignments.read', lambda: self.assignments, doc='Read recovery assignments.')
        T.register('deploys.read', lambda: self.deploys, doc='Read release history.')
        T.register('settings.read', lambda: self.settings, doc='Read workspace settings.')
        T.register('context.read', lambda: json.loads((Path(__file__).parent / 'context' / 'sources.json').read_text()),
                   doc='Read the source knowledge pack (tables, partitions, states they prove).')

    def _tool_worktree(self, branch):
        path = self.dir / 'worktrees' / branch.replace('/', '-')
        if path.exists():
            shutil.rmtree(path)
            self._git('worktree', 'prune')
        try:
            self._git('branch', '-D', branch)
        except RuntimeError:
            pass
        self._git('worktree', 'add', '-q', '-b', branch, str(path), 'main')
        return path

    def _tool_write(self, path: Path, content: str):
        path = Path(path).resolve()
        if not path.is_relative_to((self.dir / 'worktrees').resolve()):
            raise PermissionError('files.write is limited to OWE worktrees')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def _tool_tests(self, path: Path):
        t0 = time.time()
        p = subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests', '-t', '.', '-v'],
                           cwd=path, capture_output=True, text=True, timeout=60,
                           env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        out = p.stderr + p.stdout
        lines = [ln for ln in out.splitlines() if ' ... ' in ln]
        return dict(ok=p.returncode == 0, total=len(lines), failed=[ln.split(' ... ')[0] for ln in lines if not ln.endswith('ok')],
                    cases=[dict(name=ln.split(' ... ')[0], ok=ln.endswith('ok')) for ln in lines],
                    output=out[-2500:], seconds=round(time.time() - t0, 2))

    def _tool_commit(self, path: Path, message: str):
        self._git('add', '-A', cwd=path)
        self._git('-c', 'user.name=OWE Code-Fix Agent', '-c', 'user.email=owe-agent@acko.tech', 'commit', '-q', '-m', message, cwd=path)
        return self._git('rev-parse', 'HEAD', cwd=path).strip()

    def _tool_merge(self, branch, message):
        try:
            self._git('-c', 'user.name=OWE Release', '-c', 'user.email=owe-release@acko.tech', 'merge', '--no-ff', '-q', '-m', message, branch)
        except RuntimeError:
            self._git('merge', '--abort')
            raise
        return self._git('rev-parse', 'HEAD').strip()

    def _tool_deploy(self, sha):
        sha = self.runtime.deploy(sha)
        return sha

    def recovery_request(self, assignment, operator=None):
        """Resolve the pinned granular action against the same fixture order used for intake."""
        version = next((v for v in self.journey['versions'] if v['id'] == assignment.get('policy_version')), {})
        if (version.get('analyst_policy') or {}).get('fixture_only') is not True:
            raise ValueError('Recovery requires a published fixture policy.')
        node = version['index'].get(assignment.get('recovery_node_id'))
        if not node or not node.get('recovery_request'):
            raise ValueError('Recovery inputs need review and publication in Journey Studio.')
        run = self.runs[assignment['run']]
        if assignment['state'] != node['id'] or run['state'] != node['id'] or not self.sla_attention(run):
            raise ValueError('The case or granular node has moved on.')
        alert = self.monitor_source.alerts[run['id']]
        if any(alert[k] != assignment[key] for k, key in (
                ('case_id', 'case_id'), ('case_ref', 'case_ref'), ('version', 'policy_version'),
                ('node_id', 'escalation_node_id'), ('span_id', 'escalation_rule_id'))):
            raise ValueError('The escalation handoff has changed.')
        ref = assignment['case_ref']
        source = self.monitor_source
        source.ingest(self.world.events)
        fixture_order = source.order_ids.get(ref)
        if fixture_order != run['id'] or fixture_order not in self.world.orders:
            raise ValueError('Case identity could not be resolved.')
        observed = source.by_node[(node['id'], node['source']['name'])].get(ref)
        if not observed:
            raise ValueError('Granular state has no authoritative fixture observation.')
        downstream = [version['index'][e['to']] for e in version['edges'] if e['from'] == node['id']]
        if any(ref in source.by_node[(n['id'], n['source']['name'])] for n in downstream):
            raise ValueError('A downstream state is already proven.')
        return fixture_recovery.resolve(
            node, node['recovery_request'], order_id=fixture_order, evidence_order=fixture_order,
            key=fixture_recovery.request_key(assignment),
            operator=assignment.get('operator_inputs', {}) if operator is None else operator)

    def _dispatch_doer_recovery(self, aid):
        with self.lock:
            return self._dispatch_recovery(aid, 'doer')

    def _dispatch_recovery(self, aid, executor):
        a = self.assignments[aid]
        request = self.recovery_request(a)
        version = next(v for v in self.journey['versions'] if v['id'] == a['policy_version'])
        node = version['index'][a['recovery_node_id']]
        play = playbook_for(node['id'])
        if a['executor'] != executor or not play or play['id'] != a['recovery_action_id']:
            raise ValueError('This assignment cannot dispatch the mapped action.')
        if executor == 'doer':
            tier = node['guardrail']['tier']
            if node.get('recovery_automation') != 'ai_agent' or tier not in ('assisted', 'autonomous'):
                raise ValueError('This granular node requires human recovery.')
            if tier == 'assisted' and not a.get('approved_by'):
                raise ValueError('This action requires approval.')
        key = request['headers']['Idempotency-Key']
        for receipt in a.get('receipts', []):
            if receipt['idempotency_key'] == key:
                return receipt
        if a['status'] not in (('queued',) if executor == 'doer' else ('open', 'escalated')):
            raise ValueError('Assignment is not ready to act.')
        if request['missing']:
            raise ValueError('Recovery inputs are unresolved.')
        last_event_id = self.world.events[-1].id
        topic, order = request['body']['topic'], request['path_params']['order_id']
        self.world.republish(topic, order)
        receipt = dict(receipt='RCPT-' + key[5:17], topic=topic, order=order, request=request,
                       after_event=last_event_id, idempotency_key=key, t=round(self.now, 3), proof_node=fixture_recovery.API['actions'][node['id']]['proof_node'])
        a['receipts'].append(receipt)
        return receipt

    def refresh_recovery_inputs(self, a):
        if not a.get('recovery_adapter') or a['status'] not in ('open', 'escalated', 'queued', 'awaiting_inputs', 'awaiting_approval'):
            return
        try:
            request = self.recovery_request(a)
        except ValueError as exc:
            a['input_errors'] = {'request': str(exc)}
        else:
            a['request_preview'] = request
            a['input_errors'] = request['missing']
        if a['input_errors'] and a['status'] != 'awaiting_inputs':
            a['resume_status'], a['status'] = a['status'], 'awaiting_inputs'
        elif not a['input_errors'] and a['status'] == 'awaiting_inputs':
            a['status'] = a.pop('resume_status')
            a['due_t'] = self.now + self.settings[a['executor'] + '_recovery_sla']

    def supply_recovery_inputs(self, aid, values):
        with self.lock:
            a = self.assignments[aid]
            if a['status'] != 'awaiting_inputs':
                raise ValueError('This assignment is not waiting for inputs.')
            request = self.recovery_request(a, values)
            if request['missing']:
                raise ValueError('; '.join(f'{k}: {v}' for k, v in request['missing'].items()))
            a['operator_inputs'] = dict(values)
            self.refresh_recovery_inputs(a)
            self.save()
            return a

    def _tool_notify(self, to, channel, text, ref=None):
        n = dict(id=f'N-{len(self.notifications) + 1:04d}', t=round(self.now, 3), to=to, channel=channel, text=text, ref=ref)
        self.notifications.append(n)
        return n

    def _tool_activate(self, version):
        self.journey['versions'].append(version)
        self.journey['active'] = version['id']
        return version['id']

    # ------------------------------------------------------------------ skills
    def run_skill(self, name, **input):
        skill = self.skills[name]
        ctx = Context(skill, self.toolkit, self.ledger, self.now, input)
        out = skill.module.run(ctx)
        self._dirty = True
        return out, ctx

    # ------------------------------------------------------------------ journey
    def active_version(self):
        aid = self.journey.get('active')
        return next((v for v in self.journey['versions'] if v['id'] == aid), None)

    def discover(self, intent=None, handoff=None):
        with self.lock:
            out, ctx = self.run_skill('journey-mapping', intent=intent or self.journey['intent'],
                                      sha=self.runtime.sha, handoff=handoff,
                                      service=Path(self.repo).name)
            if handoff:
                prob = handoff.get('problem') or {}
                name = str(prob.get('journey') or '').split(':')[0].strip()
                if not name or name.lower().startswith('unknown'):
                    name = str(prob.get('title') or 'Unnamed journey').strip()
                name = name[:80]
                slug = re.sub(r'[^a-z0-9]+', '-', name.casefold()).strip('-')[:64] or 'journey'
                out['journey_id'] = f'{slug}-{hashlib.sha256(name.casefold().encode()).hexdigest()[:8]}'
                out['journey_name'] = name
            else:
                out['journey_id'] = self.journey['id']
                out['journey_name'] = self.journey['name']
            for node in out['states']:  # every node carries its identity on every property surface
                node.setdefault('node_id', node['id'])
                node['journey_id'] = out['journey_id']
            src, sctx = self.run_skill('source-discovery', states=[s['id'] for s in out['states']],
                                       sha=out['sha'])
            out['bindings'], out['source_gaps'] = src['bindings'], src['gaps']
            for st in out['states']:
                st['production_sources'] = src['bindings'].get(st['id'], [])
            out['decision'] = ctx.decisions[-1]['id']
            out['status'] = 'draft'
            out['edits'] = []
            out['journey_approval'] = None
            out['saved_digest'] = None
            out['journeybook_id'] = None
            for node in out['states']:
                node['draft_status'] = 'unsaved'
                node['saved_digest'] = None
            self.journey['draft'] = out
            self.log('mapping', f'Journey Mapping Agent drafted {len(out["states"])} states and {len(out["edges"])} transitions from {out["sha"][:7]}.', ctx.decisions[-1]['id'])
            return out

    def edit_draft(self, state_id, changes, who=None):
        with self.lock:
            draft = self.journey['draft']
            if draft is None:
                raise ValueError('Discover a journey before editing a node.')
            if 'recovery_request' in changes:
                node = next(s for s in draft['states'] if s['id'] == state_id)
                fixture_recovery.validate(node, changes['recovery_request'])
            if draft['status'] == 'published':
                draft = json.loads(json.dumps(draft))
                draft['status'] = 'draft'
                draft['journey_approval'] = None
                draft['saved_digest'] = None
                draft['journeybook_id'] = None
                for node in draft['states']:
                    node['approval'] = None
                    node['draft_status'] = 'unsaved'
                    node['saved_digest'] = None
                    node['review_checks'] = {}
                draft['edits'] = []
                self.journey['draft'] = draft
            st = next(s for s in draft['states'] if s['id'] == state_id)
            allowed = {'label', 'owner', 'recovery_owner', 'sla_min', 'kind', 'tier',
                       'clock_start', 'stop_condition', 'race_condition',
                       'sla_percentile', 'escalation_node', 'next_best_sla', 'recovery_automation', 'recovery_request'}
            diff = {}
            for k, v in changes.items():
                if k not in allowed:
                    raise ValueError(f'Node field {k!r} cannot be edited here.')
                if k == 'tier' and v not in ('autonomous', 'assisted', 'restricted'):
                    raise ValueError('Choose Autonomous, Assisted or Restricted.')
                if k == 'sla_percentile':
                    if v not in ('p50', 'p60', 'p90', 'custom'):
                        raise ValueError('SLA percentile basis must be p50, p60, p90 or custom.')
                    if v != st.get('sla_percentile'):
                        diff[k] = dict(before=st.get('sla_percentile'), after=v)
                        st['sla_percentile'] = v
                        if v == 'custom':
                            st['sla_basis'] = 'Journey Manager edit; proposed target'
                        else:
                            menu = st.get('sla_percentiles') or {}
                            measured = menu.get(v)
                            if measured is None:
                                raise ValueError(f'No observed {v} for this node '
                                                 f'(sample has n={menu.get("n") or 0} transitions); use custom.')
                            st['sla_min'] = measured
                            st['breach_threshold_min'] = measured
                            from owe.skills.journey_mapping.agent import display_duration
                            st['sla_value'], st['sla_unit'] = display_duration(measured)
                            st['sla_basis'] = f'observed {v} in the synthetic sample'
                    continue
                if k == 'escalation_node':
                    v = bool(v)
                    if v != st.get('escalation_node'):
                        diff[k] = dict(before=st.get('escalation_node'), after=v)
                        st['escalation_node'] = v
                        st['escalation_reason'] = ('Journey Manager override: marked as an escalation node; '
                                                   'the Analyst re-checks stuck runs here.'
                                                   if v else
                                                   'Journey Manager override: not an escalation node.')
                        if v and st.get('next_best_sla') is None:
                            st['next_best_sla'] = st.get('sla_min')
                        if not v:
                            st['next_best_sla'] = None
                    continue
                if k == 'next_best_sla' and not st.get('escalation_node') and v not in (None, ''):
                    raise ValueError('Next-best SLA applies to escalation nodes; mark the node as an escalation node first.')
                if k == 'next_best_sla':
                    v = None if v in (None, '') else float(v)
                    if v is not None and not 0 < v <= 525600:
                        raise ValueError('Next-best SLA must be positive and at most one year.')
                if k == 'recovery_automation':
                    if v not in ('ai_agent', 'human'):
                        raise ValueError('Recovery automation must be ai_agent or human.')
                    if v != st.get('recovery_automation'):  # a no-op edit changes nothing, not even the basis
                        if v == 'ai_agent':
                            from owe.guardrail_rubric import check as rubric_check
                            blocked = rubric_check('autonomous', st.get('guardrail') or {})
                            if blocked:
                                raise PermissionError(f'AI-agent recovery is not allowed here: {blocked}')
                            rc = st.get('recovery_curl') or {}
                            if not rc.get('value'):
                                raise PermissionError('No recovery action exists for the agent to run; leave recovery with a human.')
                            if (rc.get('method') or '').upper() in ('POST', 'PUT', 'PATCH', 'DELETE'):
                                st['recovery_automation_basis'] = (
                                    'Journey Manager override: policy v1 defaults write recoveries to a human; '
                                    'flipped per node after verifying retry-safety evidence.')
                            else:
                                st['recovery_automation_basis'] = 'Journey Manager override: the agent may run this read-only recovery.'
                        else:
                            st['recovery_automation_basis'] = 'Journey Manager override: a person runs this recovery.'
                if k == 'tier':
                    from owe.guardrail_rubric import check as rubric_check
                    blocked = rubric_check(v, st.get('guardrail') or {})
                    if blocked:
                        raise PermissionError(blocked)
                if k == 'tier' and v == 'autonomous' and (st.get('guardrail') or {}).get('recommended') != 'autonomous':
                    raise PermissionError('Autonomous recovery needs the verified idempotent, non-financial action rule.')
                if k == 'tier' and st.get('guardrail') and st['guardrail']['tier'] != v:
                    diff['tier'] = dict(before=st['guardrail']['tier'], after=v)
                    st['guardrail'] = {**st['guardrail'], 'tier': v, 'reason': f'Set by Journey Manager (agent recommended {st["guardrail"].get("recommended", st["guardrail"]["tier"])}).',
                                       'recommended': st['guardrail'].get('recommended', st['guardrail']['tier'])}
                    continue
                if k in allowed and st.get(k) != v:
                    if k == 'sla_min':
                        v = None if v in (None, '') else float(v)
                        if v is not None and (not 0 < v <= 525600):
                            raise ValueError('State target must be positive and at most one year.')
                        if v is not None:
                            from owe.skills.journey_mapping.agent import display_duration
                            st['sla_value'], st['sla_unit'] = display_duration(v)
                            st['sla_basis'] = 'Journey Manager edit; proposed target'
                            st['breach_threshold_min'] = v
                    diff[k] = dict(before=st.get(k), after=v)
                    st[k] = v
            if diff:
                if 'monitor_span_p50_s' in draft and set(diff) & {'kind', 'sla_min', 'sla_percentile',
                        'next_best_sla', 'escalation_node', 'recovery_automation'}:
                    if draft.get('monitor_customized'):
                        draft['monitor_needs_review'] = True
                    else:
                        from owe.skills.journey_mapping.monitor import fixture_proposal
                        draft['analyst_monitor'] = fixture_proposal(draft)
                st['approval'] = None
                st['review_checks'] = {}
                st['draft_status'] = 'unsaved'
                st['saved_digest'] = None
                draft['journey_approval'] = None
                draft['saved_digest'] = None
                draft['journeybook_id'] = None
                draft['edits'].append(dict(t=round(self.now, 3), by=who or self.settings['journey_manager'], state=state_id, diff=diff))
                draft['status'] = 'draft'
                self._dirty = True
            return st

    def save_node(self, state_id):
        with self.lock:
            draft = self.journey['draft']
            if not draft or draft['status'] == 'published':
                return dict(ok=False, errors=['An editable journey draft is required.'])
            st = next((s for s in draft['states'] if s['id'] == state_id), None)
            if not st:
                return dict(ok=False, errors=[f'Unknown node: {state_id}'])
            if draft['status'] == 'approved' and st.get('saved_digest') == node_digest(st, draft['sha']):
                return dict(ok=True, state=state_id, status='saved', already_saved=True)
            st['saved_digest'] = node_digest(st, draft['sha'])
            st['draft_status'] = 'saved'
            if draft.get('journeybook_id') and draft.get('saved_digest') == journey_digest(draft):
                self.artifacts.update(draft['journeybook_id'], status='saved_draft', payload=draft, at=self.now)
            self._dirty = True
            self.save()
            return dict(ok=True, state=state_id, status='saved')

    def save_journey(self, analyst_monitor=None, expected_digest=None):
        with self.lock:
            draft = self.journey['draft']
            if not draft or draft['status'] == 'published':
                return dict(ok=False, errors=['An editable journey draft is required.'])
            if expected_digest is not None and expected_digest != journey_digest(draft):
                raise ValueError('Journey changed. Reopen the current Analyst policy before saving.')
            if analyst_monitor is not None and (analyst_monitor != draft.get('analyst_monitor') or draft.get('monitor_needs_review')):
                from analyst_agent.monitor.handoff import compile_policy
                compile_policy(draft, analyst_monitor, 'preview', 'review', datetime.now(timezone.utc).isoformat())
                draft.update(analyst_monitor=analyst_monitor, monitor_customized=True, monitor_needs_review=False)
                draft['journey_approval'] = None
            hash_ = journey_digest(draft)
            if draft.get('saved_digest') == hash_ and draft.get('journeybook_id'):
                return dict(ok=True, id=draft['journeybook_id'], status=draft['status'], already_saved=True)
            draft['saved_digest'] = hash_
            record = self.artifacts.create_version(kind='journey', identity=draft['journey_id'],
                name=draft['journey_name'], status='saved_draft', digest=hash_, payload=draft, at=self.now)
            draft['journeybook_id'] = record['id']
            draft['status'] = 'saved_draft'
            self.artifacts.update(record['id'], status='saved_draft', payload=draft, at=self.now)
            self._dirty = True
            self.save()
            return dict(ok=True, id=record['id'], status=record['status'])

    REVIEW_CHECKS = (('evidence', 'Code path and production proof checked'),
                     ('timing', 'Clock start, stop condition and target are right'),
                     ('recovery', 'Owner and recovery tier confirmed'))

    def approve_node(self, state_id, who=None, note='', checks=None):
        with self.lock:
            draft = self.journey['draft']
            if not draft or draft['status'] == 'published':
                return dict(ok=False, errors=['An editable journey draft is required.'])
            st = next((s for s in draft['states'] if s['id'] == state_id), None)
            if st is None:
                return dict(ok=False, errors=[f'Unknown node: {state_id}'])
            if checks is not None:
                st['review_checks'] = {k: bool(checks.get(k)) for k, _ in self.REVIEW_CHECKS}
            missing = [label for k, label in self.REVIEW_CHECKS if not (st.get('review_checks') or {}).get(k)]
            if missing:
                return dict(ok=False, errors=['Tick every review check first: ' + '; '.join(missing)])
            if st.get('saved_digest') != node_digest(st, draft['sha']):
                st['saved_digest'] = node_digest(st, draft['sha'])   # approving saves the reviewed configuration
                st['draft_status'] = 'saved'
            errors = [e for e in validate_journey({**draft, 'states': [st], 'edges': []})
                      if 'start state' not in e and 'success state' not in e and
                      'verified deployed Git and runtime binding' not in e]
            if errors:
                return dict(ok=False, errors=errors)
            who = who or self.settings['journey_manager']
            hash_ = node_digest(st, draft['sha'])
            if (st.get('approval') or {}).get('digest') == hash_:
                return dict(ok=True, approval=st['approval'], already_approved=True)
            rec = self.ledger.human(self.now, f'{who} · Journey Manager', kind='node_config_approval',
                                    title=f'Approved node configuration: {st["label"]}',
                                    summary=note or 'Node meaning, evidence, owner, clock and recovery tier reviewed.',
                                    subject=dict(type='journey_node', id=state_id),
                                    reasoning=[f'Configuration digest {hash_}'], evidence=[dict(type='decision', ref=draft['decision'], label='Mapping draft')],
                                    confidence=None, alternatives=[], policy=['Node approval is bound to its configuration digest.'],
                                    outcome='approved', tool_calls=[])
            st['approval'] = dict(id=rec['id'], digest=hash_, actor=rec['actor'])
            draft['journey_approval'] = None
            if draft.get('journeybook_id') and draft.get('saved_digest') == journey_digest(draft):
                self.artifacts.update(draft['journeybook_id'], status='saved_draft', payload=draft, at=self.now)
            self._dirty = True
            self.save()
            return dict(ok=True, approval=st['approval'])

    def approve(self, who=None, note=''):
        with self.lock:
            who = who or self.settings['journey_manager']
            draft = self.journey['draft']
            if not draft or draft['status'] == 'published':
                return dict(ok=False, errors=['An editable journey draft is required.'])
            if draft.get('monitor_needs_review'):
                return dict(ok=False, errors=['Review and save the customized Analyst settings after editing the mapped nodes.'])
            pending = unapproved_nodes(draft)
            if pending:
                return dict(ok=False, errors=[f'Approve every node configuration first: {", ".join(pending)}'], pending_nodes=pending)
            if draft.get('saved_digest') != journey_digest(draft) or not draft.get('journeybook_id'):
                return dict(ok=False, errors=['Save the current journey draft to Journeybook before approving it.'])
            errors = validate_journey(draft)
            if errors:
                return dict(ok=False, errors=errors)
            hash_ = journey_digest(draft)
            if (draft.get('journey_approval') or {}).get('digest') == hash_:
                return dict(ok=True, approval=draft['journey_approval'], already_approved=True)
            rec = self.ledger.human(self.now, f'{who} · Journey Manager', kind='approval', title='Approved journey draft',
                                    summary=note or 'All node configurations and the complete journey reviewed.',
                                    subject=dict(type='journey', id=draft['journey_id']),
                                    reasoning=[f'{len(draft["states"])} current node approvals verified.', f'Journey digest {hash_}'],
                                    evidence=[dict(type='decision', ref=s['approval']['id'], label=s['label']) for s in draft['states']],
                                    confidence=None, alternatives=[], policy=['Journey approval requires every current node approval.'],
                                    outcome='approved', tool_calls=[])
            draft['journey_approval'] = dict(id=rec['id'], digest=hash_, actor=rec['actor'],
                                             approved_at=datetime.now(timezone.utc).isoformat())
            draft['status'] = 'approved'
            self.artifacts.update(draft['journeybook_id'], status='approved', payload=draft, at=self.now)
            self._dirty = True
            self.save()
            return dict(ok=True, approval=draft['journey_approval'])

    def publish(self):
        with self.lock:
            draft = self.journey['draft']
            if not draft or draft.get('status') != 'approved':
                return dict(ok=False, errors=['Approve the journey before publishing.'])
            approval = draft.get('journey_approval')
            if not approval or approval.get('digest') != journey_digest(draft) or unapproved_nodes(draft):
                return dict(ok=False, errors=['Journey or node configuration changed after approval.'])
            rec = self.ledger.get(approval['id'])
            out, ctx = self.run_skill('publisher', draft=draft, approval=rec)
            if not out['ok']:
                draft['problems'] = out['errors']
                return out
            draft['status'] = 'published'
            self.artifacts.update(draft['journeybook_id'], status='published', payload=draft, at=self.now)
            self.log('publish', f'Publisher activated {out["version"]["id"]} — monitoring {len(out["version"]["states"])} states.', ctx.decisions[-1]['id'])
            self._backfill()
            self.save()  # persist the activated version before pinning it in the case database
            try:
                fixture_monitor.sweep(self)
                self.check_sla()
            except (ValueError, OSError, sqlite3.Error) as exc:
                self.log('system', f'Analyst case monitor needs retry: {exc}')
                out.setdefault('warnings', []).append('SQLite monitoring needs retry on the next tick.')
            try:
                self.analyse(force=True)
            except Exception as exc:
                self.log('system', f'Post-publish analysis needs retry ({type(exc).__name__}).')
                out['warnings'] = ['Journey published; post-publish analysis needs retry.']
            if not out['version'].get('analyst_policy'):
                out.setdefault('warnings', []).append('No Analyst policy configured for this journey version.')
            return out

    def lag(self, source):
        return float(self.settings.get('source_lag', {}).get(source, 0))

    def watermark(self, source):
        """Latest event time we can trust to be complete for a source."""
        return self.now - self.lag(source)

    def on_source_event(self, ev):
        lag = self.lag(ev.source)
        if lag > 0:
            self.pending.append((ev.t + lag, ev))
        else:
            self.ingest(ev)

    def release_pending(self):
        if not self.pending:
            return
        self.pending.sort(key=lambda x: (x[0], x[1].id))
        while self.pending and self.pending[0][0] <= self.now:
            _, ev = self.pending.pop(0)
            self.ingest(ev)

    def _backfill(self):
        self.runs = {}
        self.pending = []
        for ev in sorted(self.world.events, key=lambda e: (e.t, e.id)):
            if ev.t + self.lag(ev.source) <= self.now:
                self.ingest(ev, backfill=True)
            else:
                self.pending.append((ev.t + self.lag(ev.source), ev))
        for assignment in self.assignments.values():
            run = self.runs.get(assignment['run'])
            if run and run['state'] == assignment['state'] and assignment['status'] in OPEN:
                run['assignment'] = assignment['id']

    # ------------------------------------------------------------------ state machine
    def ingest(self, ev, backfill=False):
        v = self.active_version()
        if not v:
            return
        states = v['index']
        sid = ev.name
        if sid not in states:
            return
        run = self.runs.get(ev.order_id)
        bucket = int(ev.t // 15)
        if sid == v['start']:
            if run:
                return
            run = self.runs[ev.order_id] = dict(id=ev.order_id, version=v['id'], state=sid, entered=ev.t, status='active',
                                                history=[], overdue=False, breaches=0, problem=None, assignment=None,
                                                drift=[], started=ev.t)
            self.series[bucket]['started'] += 1
        elif not run:
            return
        elif sid == run['state'] or any(h['state'] == sid for h in run['history']):
            return
        else:
            if f'{run["state"]}→{sid}' not in v['edge_ids'] and not run.get('assignment'):
                run['drift'].append(dict(t=ev.t, frm=run['state'], to=sid, event=ev.id))
            expected = states[sid]['source']['name']
            if ev.source != expected:  # only the system of record can prove a state
                run['drift'].append(dict(t=ev.t, frm=run['state'], to=sid, event=ev.id, unproven=ev.source))
                return
        prev_overdue = run['overdue']
        run['history'].append(dict(state=sid, t=ev.t, event=ev.id, source=ev.source, table=ev.table,
                                   handler=ev.handler, file=ev.file, line=ev.line, sha=ev.sha, attrs=ev.attrs))
        run['state'], run['entered'], run['overdue'], run['evidence_pending'] = sid, ev.t, False, False
        run['problem'] = None  # re-classified by the Analyst if it gets stuck again
        kind = states[sid]['kind']
        run['status'] = {'success': 'completed', 'closed': 'closed', 'exception': 'exception'}.get(kind, 'active')
        if kind == 'success':
            self.series[bucket]['completed'] += 1
            run['completed'] = ev.t
        if prev_overdue or run.get('assignment'):
            run['recovered_t'] = ev.t
            self.series[bucket]['recovered'] += 1
        if run.get('assignment') and not backfill:
            self._verify_assignment(run, ev)

    def check_sla(self):
        """Project the latest SQLite checkpoint decision into the demo run list."""
        for run in self.runs.values():
            alert = self.monitor_source.alerts.get(run['id']) if self.sla_attention(run) else None
            overdue = bool(alert and alert['classification'] == fixture_monitor.BREACH)
            if overdue and not run['overdue']:
                run['breaches'] += 1
                self.series[int(self.now // 15)]['breached'] += 1
            run['overdue'] = overdue
            if overdue:
                deadline = fixture_monitor.instant(alert['due_at'])
                run['overdue_since'] = (deadline - self.monitor_source.epoch).total_seconds() / 60
            else:
                run.pop('overdue_since', None)
            if alert:
                self.world.maybe_ticket(self.world.orders[run['id']], run['entered'], run['state'])

    def sla_attention(self, run):
        if run['status'] not in ('active', 'exception'):
            return False
        alert = self.monitor_source.alerts.get(run['id'])
        if not alert:
            return False
        # The authoritative fixture can prove progress while the console feed lags.
        version = next((v for v in self.journey['versions'] if v['id'] == alert['version']), None)
        if not version or run['state'] not in version['index']:
            return False
        milestone = version['index'][alert['node_id']]
        if alert['case_ref'] in self.monitor_source.by_node[(milestone['id'], milestone['source']['name'])]:
            return False
        checked = (fixture_monitor.instant(alert['checked_at']) - self.monitor_source.epoch).total_seconds()
        return round(run['entered'] * 60, 6) <= checked and all(
            event['state'] != alert['node_id'] for event in run['history'])

    def attention_runs(self):
        return [run for run in self.runs.values() if self.sla_attention(run)]

    # ------------------------------------------------------------------ agents
    def analyse(self, force=False):
        if not self.active_version():
            return None
        attention_runs = self.attention_runs()
        alerts = self.monitor_source.alerts
        fresh = [r for r in attention_runs if alerts[r['id']]['generation'] != r.get('analysed_generation')]
        global_due = force or self.now - self._last_analyst >= self.settings['analyst_every']
        if not global_due and not fresh:
            return None
        if global_due:
            self._last_analyst = self.now
        # Cohort diagnosis reads the current alert set. Only the SQLite worker
        # probes case state and owns next-check scheduling.
        attention = [r['id'] for r in attention_runs]
        for r in fresh:
            r['analysed_generation'] = alerts[r['id']]['generation']
        out, ctx = self.run_skill('analyst', attention=attention,
                                  next_checks={i: alerts[i]['next_check_at'] for i in attention})
        for p in out['problems']:
            existing = self.problems.get(p['id'])
            if not existing:
                self.log('problem', f'{p["id"]}: {p["headline"]}', p['id'])
                self.problems[p['id']] = p
            else:
                keep = {k: existing[k] for k in ('fix', 'first_seen', 'status_history', 'resolved_t') if k in existing}
                existing.update(p)
                existing.update(keep)
            for oid in p['open_runs']:
                self.runs[oid]['problem'] = p['id']
        for pid, update in out['updates'].items():
            prob = self.problems[pid]
            if update.get('status') and update['status'] != prob['status']:
                self.log('problem', f'{pid} → {update["status"].replace("_", " ")}: {update.get("why", "")}', pid)
            prob.update(update)
        if self.settings['auto_code_fix']:
            for p in self.problems.values():
                if (p['class'] == 'code_defect' and not p.get('fix') and p['confidence']['score'] >= .7
                        and any(self.sla_attention(self.runs[r]) for r in p['open_runs'] if r in self.runs)):
                    self.propose_fix(p['id'])
        return out

    def supervise(self):
        if not self.active_version():
            return
        alerts = {r['id']: self.monitor_source.alerts[r['id']] for r in self.attention_runs()}
        out, ctx = self.run_skill('supervision', alerts=alerts)
        for a in out['create']:
            self.assignments[a['id']] = a
            self.runs[a['run']]['assignment'] = a['id']
        for aid, change in out['update'].items():
            self.assignments[aid].update(change)
            run = self.runs.get(self.assignments[aid]['run'])
            if change.get('status') == 'cancelled' and run and run.get('assignment') == aid:
                run['assignment'] = None
        for a in out['create']:
            self.refresh_recovery_inputs(a)
        for a in self.assignments.values():
            if a['status'] == 'awaiting_inputs' and not a.get('request_preview', {}).get('operator_fields'):
                self.refresh_recovery_inputs(a)
        for c in out.get('comms', []):
            self.problems[c['problem']]['comms'] = c
        for p in self.problems.values():  # withdraw drafts nobody needs any more
            c = p.get('comms')
            if c and c['status'] == 'awaiting_signoff':
                still = [i for i in c['customers'] if i in alerts and i in p.get('open_runs', [])]
                if not still:
                    c.update(status='withdrawn', withdrawn_t=round(self.now, 3))
                    self.log('comms', f'Withdrew the customer update for {p["id"]}: no eligible cases remain.', p['id'])
                else:
                    c['customers'] = still
        for msg in out['log']:
            self.log('supervision', msg['text'], msg.get('ref'))

    def do(self):
        if not self.active_version():
            return
        queued = [a for a in self.assignments.values() if a['executor'] == 'doer' and a['status'] == 'queued'
                  and self.sla_attention(self.runs[a['run']])]
        if not queued:
            return
        out, ctx = self.run_skill('doer', assignments=[a['id'] for a in queued])
        for aid, change in out['update'].items():
            self.assignments[aid].update(change)
        for msg in out['log']:
            self.log('doer', msg['text'], msg.get('ref'))

    def _verify_assignment(self, run, ev):
        a = self.assignments.get(run['assignment'])
        if not a or a['status'] not in OPEN:
            return
        if a.get('recovery_adapter'):
            version = next(v for v in self.journey['versions'] if v['id'] == a['policy_version'])
            expected = fixture_recovery.API['actions'][a['recovery_node_id']]['proof_node']
            fresh = any(ev.id > receipt['after_event'] for receipt in a['receipts'])
            if ev.name != expected or ev.source != version['index'][expected]['source']['name'] or not fresh:
                a.update(status='cancelled', cancelled_reason='Granular state advanced without proof of this action.')
                run['assignment'] = None
                return
        a.update(status='verified', verified_t=ev.t, proof=dict(event=ev.id, state=ev.name, source=ev.source,
                                                              table=ev.table, t=ev.t))
        a['history'].append(dict(t=ev.t, what=f'Fresh evidence: {ev.name} from {ev.source} (event #{ev.id}). Run advanced.'))
        run['assignment'] = None
        run['recovered_by'] = a['executor']
        who = 'Doer Agent' if a['executor'] == 'doer' else a.get('assignee', 'specialist')
        self.log('verified', f'{run["id"]} recovered by {who}: {ev.name} proven by {ev.source}.', a['id'])

    # ------------------------------------------------------------------ human actions
    def human_complete(self, aid, who=None, note=''):
        with self.lock:
            a = self.assignments[aid]
            if a['executor'] != 'human' or a['status'] not in ('open', 'escalated'):
                raise ValueError('Assignment is not awaiting a specialist')
            run = self.runs[a['run']]
            alert = self.monitor_source.alerts.get(run['id']) or {}
            if (run['state'] != a.get('recovery_node_id') or not self.sla_attention(run)
                    or a.get('escalation_rule_id') != alert.get('span_id') or a.get('policy_version') != alert.get('version')):
                raise ValueError('Case no longer requires recovery at this granular node.')
            who = who or a.get('assignee')
            play = a['playbook']
            order = self.world.orders[a['run']]
            for k, val in (play.get('resolution', {}).get('set') or {}).items():
                setattr(order, k, val)
            topic = play.get('resolution', {}).get('topic')
            if topic == '$retry':
                topic = play.get('topic')
            if a.get('recovery_adapter'):
                self._dispatch_recovery(aid, 'human')
            elif topic and play['id'] != 'escalated_recovery':
                # Manual specialist resolutions in the fixture have their own playbook.
                self.world.republish(topic, a['run'])
            rec = self.ledger.human(self.now, f'{who} · Human Specialist', kind='recovery', title=f'{play["title"]} — done',
                                    summary=note or f'Completed “{play["title"]}” for {a["run"]}. Awaiting fresh source evidence.',
                                    subject=dict(type='assignment', id=aid), reasoning=play.get('steps', []),
                                    evidence=[], confidence=None, alternatives=[], policy=['Marked done is not proof; the run advances only on source evidence.'],
                                    outcome='awaiting_proof', tool_calls=[])
            a.update(status='awaiting_proof', done_t=self.now, done_by=who)
            a['history'].append(dict(t=round(self.now, 3), what=f'{who} marked done. Waiting for source evidence.', ref=rec['id']))
            self.log('human', f'{who} completed {play["title"]} for {a["run"]}; awaiting proof.', aid)
            return a

    def approve_action(self, aid, who=None):
        with self.lock:
            a = self.assignments[aid]
            if a['status'] != 'awaiting_approval':
                raise ValueError('Assignment is not awaiting approval')
            who = who or self.settings['journey_manager']
            if not self.sla_attention(self.runs[a['run']]):
                raise ValueError('Escalation milestone no longer needs recovery')
            a['status'] = 'queued'
            a['approved_by'] = who
            a['history'].append(dict(t=round(self.now, 3), what=f'{who} approved the Doer action.'))
            self.do()
            return a

    def sign_off_comms(self, pid, approve=True, who=None, text=None):
        with self.lock:
            p = self.problems[pid]
            c = p.get('comms')
            if not c or c['status'] != 'awaiting_signoff':
                raise ValueError('No customer update awaiting sign-off')
            who = who or self.settings['journey_manager']
            if approve:
                c['customers'] = [i for i in c['customers'] if i in self.runs and self.sla_attention(self.runs[i])]
                if not c['customers']:
                    c.update(status='withdrawn', withdrawn_t=round(self.now, 3))
                    return c
            if text:
                c['text'] = text
            rec = self.ledger.human(self.now, f'{who} · Human Owner', kind='comms', title=('Approved' if approve else 'Rejected') + f' customer update for {pid}',
                                    summary=c['text'][:160], subject=dict(type='problem', id=pid), reasoning=[], evidence=[dict(type='decision', ref=c['decision'], label='Agent draft')],
                                    confidence=None, alternatives=[], policy=['Assisted tier: human sign-off required.'], outcome='approved' if approve else 'rejected', tool_calls=[])
            if approve:
                n = self._tool_notify(f'{len(c["customers"])} customers', c['channel'], c['text'], pid)
                c.update(status='sent', sent_t=round(self.now, 3), signed_by=who, notification=n['id'], approval=rec['id'])
                self.log('comms', f'{who} approved the update; sent to {len(c["customers"])} customer(s) in {pid}.', pid)
            else:
                c.update(status='rejected', signed_by=who, approval=rec['id'])
            return c

    def propose_fix(self, pid):
        with self.lock:
            p = self.problems[pid]
            out, ctx = self.run_skill('code-fix', problem=pid)
            fix = out['fix']
            fix['decision'] = ctx.decisions[-1]['id'] if ctx.decisions else None
            self.fixes[fix['id']] = fix
            p['fix'] = fix['id']
            if fix['status'] == 'ready_for_review':
                self._tool_notify(self.settings['engineer'], 'Slack #motor-payments-eng',
                                  f'OWE opened {fix["branch"]} for {pid}: {fix["title"]}. Tests {fix["tests"]["after"]["total"]}/{fix["tests"]["after"]["total"]} passing. Review to launch.', fix['id'])
                self.log('fix', f'Code-Fix Agent prepared {fix["branch"]} for {pid}; failing test reproduced, all tests now pass.', fix['id'])
            else:
                self.log('fix', f'Code-Fix Agent abstained on {pid}: {fix.get("abstain_reason")}', fix['id'])
            return fix

    def launch_fix(self, fid, who=None, note=''):
        with self.lock:
            fix = self.fixes[fid]
            if fix['status'] != 'ready_for_review':
                raise ValueError('Fix is not ready for review')
            who = who or self.settings['engineer']
            approval = self.ledger.human(self.now, f'{who} · Engineering reviewer', kind='approval', title=f'Approved {fix["branch"]}',
                                         summary=note or 'Reviewed diff and test evidence. Approved for release.',
                                         subject=dict(type='fix', id=fid), reasoning=[], evidence=[dict(type='decision', ref=fix.get('decision'), label='Fix proposal')],
                                         confidence=None, alternatives=[], policy=['Merging and deploying needs a named human approval.'],
                                         outcome='approved', tool_calls=[])
            out, ctx = self.run_skill('release', fix=fid, approval=approval['id'])
            fix.update(out['fix'])
            self.deploys.append(out['deploy'])
            self.problems[fix['problem']]['status'] = 'fix_deployed'
            self.problems[fix['problem']]['fix_deployed_t'] = self.now
            for p in self.problems.values():  # every problem at the same step benefits from the new code
                if p['state'] == self.problems[fix['problem']]['state']:
                    p.setdefault('fix_deployed_t', self.now)
            self.log('release', f'Released {fix["branch"]} as {out["deploy"]["sha"][:7]}; post-deploy verification started.', fid)
            # escalated runs of this problem get another automated attempt now that the cause is fixed
            state = self.problems[fix['problem']]['state']
            for a in self.assignments.values():
                if a['state'] == state and a['status'] in ('open', 'escalated') and a['playbook'].get('doer_retry_after_fix'):
                    a.update(status='cancelled', cancelled_reason='Fix released; handed back to Doer.')
                    self.runs[a['run']]['assignment'] = None
            self.supervise()
            self.do()
            return fix

    def reject_fix(self, fid, who=None, note=''):
        with self.lock:
            fix = self.fixes[fid]
            who = who or self.settings['engineer']
            self.ledger.human(self.now, f'{who} · Engineering reviewer', kind='approval', title=f'Rejected {fix["branch"]}',
                              summary=note or 'Rejected by reviewer.', subject=dict(type='fix', id=fid), reasoning=[], evidence=[],
                              confidence=None, alternatives=[], policy=[], outcome='rejected', tool_calls=[])
            fix['status'] = 'rejected'
            self.log('fix', f'{who} rejected {fix["branch"]}.', fid)
            return fix

    # ------------------------------------------------------------------ loop
    def step(self, minutes):
        with self.lock:
            self.world.advance(minutes)
            self.release_pending()
            fixture_monitor.sweep(self)
            self.check_sla()
            self.analyse()
            self.supervise()
            self.do()
            if self.settings.get('demo_specialists'):
                self._demo_specialists()
            self._dirty = True

    def _demo_specialists(self):
        """Demo autopilot: specialists clear their inbox after a realistic delay."""
        for a in list(self.assignments.values()):
            if a['executor'] == 'human' and a['status'] in ('open', 'escalated'):
                delay = 6 + (hash(a['id']) % 20)
                if self.now - a['created_t'] >= delay:
                    self.human_complete(a['id'], note='Completed by demo autopilot.')

    def fast_forward(self, minutes, chunk=1.0):
        done = 0.0
        while done < minutes:
            m = min(chunk, minutes - done)
            self.step(m)
            done += m

    def start(self, tick=0.25):
        def loop():
            last_save = time.time()
            while not self._stop.is_set():
                time.sleep(tick)
                if not self.paused:
                    try:
                        self.step(self.settings['speed'] * tick)
                    except Exception as exc:  # keep the service alive; surface the error
                        self.log('system', f'Engine error: {type(exc).__name__}: {exc}')
                if self._dirty and time.time() - last_save > 3:
                    self.save()
                    last_save = time.time()
        self._thread = threading.Thread(target=loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self.save()
