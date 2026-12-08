"""Publisher: validate, compile and activate an approved journey version."""
from __future__ import annotations

import hashlib
import json

from owe.journey_approval import journey_digest, unapproved_nodes


def validate(draft) -> list[str]:
    """Validate the journey configuration independently of runtime readiness."""
    errors = []
    for s in draft['states']:
        v = s.get('validity') or {}
        if not v.get('valid'):
            errors.append(f'“{s["label"]}” is not an operational node: '
                          + '; '.join(v.get('missing') or
                                      ['no bound proof signal and no verification curl']))
    states = {s['id']: s for s in draft['states']}
    starts = [s for s in draft['states'] if s['kind'] == 'start']
    if len(starts) != 1:
        errors.append(f'Expected exactly one start state, found {len(starts)}.')
    if not any(s['kind'] == 'success' for s in draft['states']):
        errors.append('No success state: the customer promise has no end.')
    for s in draft['states']:
        if s['kind'] in ('start', 'step'):
            if not s.get('sla_min') or float(s['sla_min']) <= 0:
                errors.append(f'“{s["label"]}” needs a positive SLA.')
            if not s.get('owner') or s['owner'] == 'Unassigned':
                errors.append(f'“{s["label"]}” needs an owner.')
        g = s.get('guardrail') or {}
        if s['kind'] in ('start', 'step', 'exception') and g.get('tier') not in ('autonomous', 'assisted', 'restricted'):
            errors.append(f'“{s["label"]}” needs a guardrail tier (autonomous, assisted or restricted).')
        from owe.guardrail_rubric import override as rubric_override
        if g.get('tier'):
            ov = rubric_override(g['tier'], g)
            if ov and not g.get('override'):
                errors.append(f'“{s["label"]}”: {g["tier"].title()} is looser than the code-evidence floor; '
                              'record the Journey Manager override on the node first.')
        if g.get('tier') == 'autonomous' and (not g.get('action') or not g.get('evidence')):
            errors.append(f'“{s["label"]}” cannot be Autonomous without an evidenced recovery action.')
        if s['kind'] == 'exception' and (not s.get('recovery_owner') or not s.get('sla_min')):
            errors.append(f'Exception “{s["label"]}” needs a recovery owner and SLA.')
    for e in draft['edges']:
        if e['from'] not in states or e['to'] not in states:
            errors.append(f'Edge {e["id"]} references an unknown state.')
    if starts:
        seen, stack = set(), [starts[0]['id']]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack += [e['to'] for e in draft['edges'] if e['from'] == cur]
        for sid in states:
            if sid not in seen:
                errors.append(f'“{states[sid]["label"]}” is unreachable from the start.')
    return errors


def activation_errors(draft) -> list[str]:
    """Report source readiness issues that prevent publishing into monitoring."""
    if draft.get('publishable') is False:
        if draft.get('warehouse_evidence'):
            return ['BigQuery evidence is bound to this map. Configure production Analyst intake and status checks before starting monitoring.']
        if draft.get('case_binding') and any((s.get('verification_curl') or {}).get('host_tier') == 'fixture'
                                              for s in draft['states']):
            return ['This draft still uses simulator evidence. Bind current production runtime sources to its nodes '
                    'before starting production monitoring. BigQuery can supply that evidence.']
        return ['Publishing starts monitoring. Verify the journey’s runtime sources and connections for the target environment first.']
    return []


def run(ctx):
    draft, approval = ctx.input['draft'], ctx.input.get('approval')
    journey = ctx.tool('journey.read')
    errors = [] if approval and approval.get('outcome') == 'approved' else ['A named human approval is required to publish.']
    pending = unapproved_nodes(draft)
    if pending:
        errors.append(f'Node configurations still need approval: {", ".join(pending)}')
    receipt = draft.get('journey_approval') or {}
    if not receipt or receipt.get('digest') != journey_digest(draft) or receipt.get('id') != (approval or {}).get('id'):
        errors.append('Journey approval does not match the current draft.')
    errors += validate(draft)
    errors += activation_errors(draft)
    if errors:
        ctx.decide(kind='publish', title='Publish blocked', summary=f'{len(errors)} validation issue(s).',
                   subject=dict(type='journey', id=journey['id']), reasoning=errors, evidence=[],
                   confidence=1.0, policy=['Publisher validation rules (SKILL.md)'], outcome='blocked')
        return dict(ok=False, errors=errors)
    keep = ('id', 'label', 'kind', 'sla_min', 'breach_threshold_min', 'sla_value', 'sla_unit', 'sla_basis',
            'owner', 'recovery_owner', 'source', 'emitters', 'guardrail', 'approval',
            'clock_start', 'stop_condition', 'race_condition',
            'node_id', 'sla_percentile', 'escalation_node', 'escalation_reason', 'next_best_sla',
            'recovery_automation', 'verification_curl', 'recovery_curl', 'validity')
    states = [{k: s.get(k) for k in keep} for s in draft['states']]
    edges = [dict(id=e['id'], **{'from': e['from'], 'to': e['to']}) for e in draft['edges']]
    version_id = f'v{len(journey["versions"]) + 1}'
    policy = None
    if draft.get('analyst_monitor') is not None:
        from analyst_agent.monitor.handoff import compile_policy
        try:
            policy = compile_policy(draft, draft['analyst_monitor'], version_id, approval['actor'],
                                    receipt['approved_at'])
        except (KeyError, ValueError) as exc:
            return dict(ok=False, errors=[f'Analyst handoff: {exc}'])
    body = json.dumps(dict(states=states, edges=edges, analyst_policy=policy), sort_keys=True)
    prev = next((v for v in journey['versions'] if v['id'] == journey.get('active')), None)
    diff = []
    if prev:
        old = prev['index']
        for s in states:
            o = old.get(s['id'])
            if not o:
                diff.append(f'Added “{s["label"]}”')
                continue
            for k in ('sla_min', 'owner', 'recovery_owner', 'kind', 'guardrail'):
                if o.get(k) != s.get(k):
                    diff.append(f'“{s["label"]}” {k}: {o.get(k)} → {s.get(k)}')
    version = dict(id=version_id, analyst_policy=policy, hash=hashlib.sha256(body.encode()).hexdigest()[:12],
                   states=states, edges=edges, index={s['id']: s for s in states}, edge_ids=[e['id'] for e in edges],
                   start=next(s['id'] for s in states if s['kind'] == 'start'), sha=draft['sha'],
                   approved_by=approval['actor'], approval=approval['id'], published_t=round(ctx.now, 3), diff=diff)
    ctx.tool('journey.activate', version)
    ctx.decide(kind='publish', title=f'Activated {version["id"]} ({version["hash"]})',
               summary=f'{len(states)} states, {len(edges)} transitions. Approved by {approval["actor"]}.',
               subject=dict(type='journey', id=journey['id']),
               reasoning=['All validation rules passed.', 'Compiled immutable version with content hash.',
                          'State machine will replay existing source events against this version.'] + diff,
               evidence=[dict(type='decision', ref=approval['id'], label='Human approval'),
                         dict(type='decision', ref=draft.get('decision'), label='Mapping draft')],
               confidence=1.0, policy=['Activation requires approval (SKILL.md guardrail)'], outcome='active')
    return dict(ok=True, version=version)
