"""Map the production upload-status evidence for exact policy versions."""
import os
import re
from hashlib import sha256
from pathlib import Path

from domains.auto.vahan import verification_curl

LOCATION = 'asia-south1'
MAPPING_SQL = Path(__file__).with_suffix('.sql').read_text()
STATES = {
    'ENTRY': ('vahan.upload_status_recorded', 'First upload status recorded', 'start'),
    'SCHEDULED': ('vahan.upload_scheduled', 'Upload scheduled', 'step'),
    'STARTED': ('vahan.upload_started', 'Upload started', 'step'),
    'FAILURE': ('vahan.upload_failed', 'Upload failed', 'exception'),
    'SUCCESS': ('vahan.upload_success_recorded', 'Upload success recorded', 'step'),
    'UPLOADED': ('vahan.policy_update_confirmed', 'Vahan upload confirmed', 'success'),
    'SUPERSEDED': ('vahan.upload_superseded', 'Upload superseded', 'closed'),
    'NOT_REQUIRED': ('vahan.upload_not_required', 'Upload not required', 'closed'),
}
TERMINAL = {'success', 'closed'}


def render_warehouse_sql(template, table):
    if not re.fullmatch(r'[a-z][a-z0-9-]+\.[A-Za-z_][A-Za-z_0-9]*\.[A-Za-z_][A-Za-z_0-9]*', table):
        raise ValueError('Set OWE_VAHAN_UPLOAD_TABLE to the approved project.dataset.table.')
    return template.replace('__VAHAN_UPLOAD_TABLE__', table)


def _percentiles(row):
    return {**{key: row.get(key) for key in ('p50', 'p60', 'p90', 'p95')}, 'n': row.get('timed', 0)}


def draft_from_observations(rows, *, job_id, billing_project, table, status_host, intent):
    if not rows or not job_id:
        raise ValueError('BigQuery returned no versioned evidence for the Vahan upload map.')
    timing = {r['from_status']: r for r in rows if r['node_rollup']}
    edges = sorted((r for r in rows if not r['node_rollup'] and r['observations'] > 0
                    and r['from_status'] in STATES and r['to_status'] in STATES
                    and STATES[r['from_status']][2] not in TERMINAL),
                   key=lambda r: (r['from_status'], r['to_status']))
    reachable = {'ENTRY'}
    for _ in STATES:
        reachable.update(r['to_status'] for r in edges if r['from_status'] in reachable)
    if 'UPLOADED' not in reachable:
        raise ValueError('No reachable UPLOADED status was observed in the production sample.')

    evidence = dict(table=table, project=table.split('.')[0], billing_project=billing_project,
                    location=LOCATION, job_id=job_id, observed_at=rows[0]['observed_at'], window_days=7,
                    latest_at=max(r['latest_at'] for r in rows),
                    query_hash=sha256(render_warehouse_sql(MAPPING_SQL, table).encode()).hexdigest())
    transitions = []
    for row in edges:
        if row['from_status'] not in reachable:
            continue
        a, b = STATES[row['from_status']][0], STATES[row['to_status']][0]
        transitions.append(dict(id=f'{a}→{b}', **{'from': a, 'to': b}, observed=row['observations'],
                                stats=_percentiles(row), evidence=[dict(type='table', ref=table, job_id=job_id,
                                label=f"{row['from_status']} → {row['to_status']} in recorded timestamp order")]))

    states = []
    for status, (node_id, label, kind) in STATES.items():
        if status not in reachable:
            continue
        stat = _percentiles(timing.get(status, {}))
        target = stat['p50'] if kind not in TERMINAL and (stat['p50'] or 0) > 0 else None
        basis = ('Observed p50 between BigQuery status records' if target is not None else
                 'Terminal status' if kind in TERMINAL else 'No measured target')
        criterion = ('First unambiguous recorded status for the exact policy version and upload endpoint'
                     if status == 'ENTRY' else f'status = {status} for the exact policy version and upload endpoint')
        proof = dict(table=table, proof=criterion, trust='Observed in production BigQuery', job_id=job_id)
        states.append(dict(id=node_id, node_id=node_id, label=label, kind=kind, owner='Unassigned',
                           recovery_owner=None, sla_min=target, breach_threshold_min=target, sla_basis=basis,
                           sla_percentile='p50', sla_percentiles=stat, stats=stat, confidence='high',
                           source=dict(name='Auto Policy upload statuses', table=table), production_sources=[proof],
                           live_sources=[dict(kind='table', ref=table, job_id=job_id)], emitters=[], approval=None,
                           evidence_tiers=dict(proof='observed production BigQuery', sla=basis),
                           guardrail=dict(tier='restricted', floor='restricted', rubric=[],
                                          reason='Production recovery needs separate authorization and verification.'),
                           verification_curl=verification_curl(status, status_host), recovery_curl=None,
                           recovery_automation='human', retry_safety={}, escalation_node=False,
                           escalation_reason='No production escalation policy is configured.', next_best_sla=None,
                           clock_start='Recorded status update time, with row creation time as a fallback',
                           stop_condition='Next observed status for the same policy version and endpoint',
                           race_condition='Conflicting statuses with the same timestamp are excluded from transitions.',
                           lineage=dict(incoming=[e['from'] for e in transitions if e['to'] == node_id],
                                        outgoing=[e['to'] for e in transitions if e['from'] == node_id], summary=criterion)))

    return dict(intent=intent, sha=evidence['query_hash'], warehouse_evidence=evidence, states=states,
                edges=transitions, findings=[], publishable=False, sample=dict(cases=timing['ENTRY']['cases'],
                window_min=7 * 1440), source_gaps=[
                    'Customer initiation, support contact, customer visibility and recovery outcomes need separate production sources.',
                    'Rows without an explicit policy version and ambiguous same-time observations cannot establish transitions.',
                ])


if __name__ == '__main__':
    replay = Path(__file__).with_name('vahan_upload_failure_replay.sql').read_text()
    try:
        print(render_warehouse_sql(replay, os.environ.get('OWE_VAHAN_UPLOAD_TABLE', '')), end='')
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
