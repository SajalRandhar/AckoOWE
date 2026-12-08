"""Execute the approved granular recovery through the in-process fixture adapter."""


def run(ctx):
    assignments = ctx.tool('assignments.read')
    update, log = {}, []
    for aid in ctx.input['assignments']:
        a = assignments[aid]
        if a['status'] != 'queued' or a['executor'] != 'doer':
            continue
        try:
            receipt = ctx.tool('fixture.recover', aid)
        except ValueError as exc:
            update[aid] = dict(status='awaiting_inputs', resume_status='queued', input_errors={'request': str(exc)})
            log.append(dict(text=f'Recovery held for {aid}: {exc}', ref=aid))
            continue
        rec = ctx.decide(kind='action', title=a['title'], subject=dict(type='run', id=a['run']),
                         summary=f'Demo recovery at {a["recovery_node_id"]} for checkpoint {a["escalation_node_id"]}.',
                         reasoning=[f'Bindings from {a["policy_version"]} resolved for this case.'],
                         evidence=[dict(type='receipt', label=aid, ref=receipt['receipt'])], confidence=1.0,
                         policy=['Recovery requires fresh granular state and an actionable checkpoint.'],
                         outcome='awaiting_proof')
        update[aid] = dict(status='awaiting_proof', acted_t=round(ctx.now, 3), decision_action=rec['id'],
                           history=a['history'] + [dict(t=round(ctx.now, 3), what=f'Demo receipt {receipt["receipt"]}. Waiting for {receipt["proof_node"]}.')])
        log.append(dict(text=f'{aid} awaiting {receipt["proof_node"]}', ref=aid))
    return dict(update=update, log=log)
