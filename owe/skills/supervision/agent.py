"""Supervision Agent: assign recovery, track the recovery SLA, escalate until resolved."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

PLAYBOOKS = json.loads((Path(__file__).parent / 'playbooks.json').read_text())
OPEN = ('queued', 'awaiting_inputs', 'awaiting_approval', 'awaiting_proof', 'open', 'escalated')


def playbook_for(state):
    return next((p for p in PLAYBOOKS if p['state'] == state), None)


def run(ctx):
    journey = ctx.tool('journey.read')
    versions = {v['id']: v for v in journey['versions']}
    alerts = ctx.input.get('alerts', {})
    runs, problems = ctx.tool('runs.read'), ctx.tool('problems.read')
    assignments, settings = ctx.tool('assignments.read'), ctx.tool('settings.read')
    now = ctx.now
    create, update, log = [], {}, []
    seq = len(assignments) + 1
    history = defaultdict(list)
    for a in assignments.values():
        history[(a['run'], a['state'])].append(a)
    batches = defaultdict(list)
    expired = defaultdict(int)
    esc = defaultdict(list)

    # 1. Recovery SLA: expire or escalate open assignments
    for a in assignments.values():
        if a['status'] not in OPEN:
            continue
        r = runs.get(a['run'])
        if not r or r['state'] != a['state'] or r['status'] in ('completed', 'closed'):
            update[a['id']] = dict(status='cancelled', cancelled_reason='Run moved on without this assignment.')
            continue
        alert = alerts.get(r['id'])
        same_handoff = alert and a.get('case_id') == alert['case_id'] and a.get('policy_version') == alert['version']
        if not same_handoff or a.get('escalation_rule_id') != alert['span_id'] or a.get('recovery_node_id') != r['state']:
            if a['status'] == 'awaiting_proof':
                # An action already happened. Keep listening for evidence without escalating.
                continue
            update[a['id']] = dict(status='cancelled', cancelled_reason='No current actionable escalation milestone.')
            continue
        if now <= a['due_t'] or a['status'] in ('awaiting_approval', 'awaiting_inputs'):
            continue
        if a['executor'] == 'doer':
            update[a['id']] = dict(status='failed', failed_t=round(now, 3),
                                   history=a['history'] + [dict(t=round(now, 3), what=f'No fresh evidence within {settings["doer_recovery_sla"]} min recovery SLA.')])
            history[(a['run'], a['state'])].append({**a, 'status': 'failed'})
            expired[a.get('problem')] += 1
        elif a['level'] < len(settings['escalation']) - 1:
            lvl = a['level'] + 1
            people = settings['people'].get(a['team'], ['On-call'] * 3)
            who = people[min(lvl, len(people) - 1)]
            esc[(a.get('problem'), lvl, who)].append(a)
            update[a['id']] = dict(status='escalated', level=lvl, assignee=who, due_t=round(now + settings['human_recovery_sla'], 3),
                                   history=a['history'] + [dict(t=round(now, 3), what=f'Escalated to {who} ({settings["escalation"][lvl]}): recovery SLA missed.')])

    for (pid, lvl, who), items in esc.items():
        runs_txt = ', '.join(a['run'] for a in items[:4]) + ('…' if len(items) > 4 else '')
        n = ctx.tool('notify.send', who, 'Slack DM + SMS',
                     f'Escalation L{lvl + 1}: {len(items)} customer(s){" in " + pid if pid else ""} missed the '
                     f'{settings["human_recovery_sla"]} min recovery SLA ({runs_txt}).', pid)
        rec = ctx.decide(kind='escalation', title=f'Escalated {len(items)} run(s){" of " + pid if pid else ""} to {who}',
                         subject=dict(type='problem', id=pid) if pid else dict(type='run', id=items[0]['run']),
                         summary=f'{runs_txt} not recovered within {settings["human_recovery_sla"]} min. Now with {who} ({settings["escalation"][lvl]}).',
                         reasoning=['Recovery SLA passed with no source evidence that the runs advanced.',
                                    f'Escalation ladder: {" → ".join(settings["escalation"])}.'],
                         evidence=[dict(type='notification', label=n['id'], ref=n['text'])], confidence=1.0,
                         policy=['Escalate one level per missed recovery SLA until resolved.'], outcome='escalated')
        for a in items:
            update[a['id']]['history'][-1]['ref'] = rec['id']
        log.append(dict(text=f'Escalated {len(items)} run(s){" of " + pid if pid else ""} to {who} ({settings["escalation"][lvl]}).', ref=pid))
    for pid, n in expired.items():
        log.append(dict(text=f'{n} Doer attempt(s){" for " + pid if pid else ""} produced no proof within the recovery SLA.', ref=pid))

    # 2. Route runs that need attention and have no live assignment
    live = {a['run'] for a in assignments.values() if a['status'] in OPEN and update.get(a['id'], {}).get('status') not in ('failed', 'cancelled')}
    for r in runs.values():
        if r['status'] not in ('active', 'exception') or r['id'] in live:
            continue
        if r['id'] not in alerts:
            continue
        version = versions[alerts[r['id']]['version']]
        st = version['index'].get(r['state'])
        alert = alerts[r['id']]
        progress = alert.get('progress_node')
        if st is None or (progress != r['state'] and not (
                st['kind'] == 'exception' and any(edge['from'] == progress and edge['to'] == r['state']
                                                  for edge in version['edges']))):
            continue
        play = playbook_for(r['state'])
        prior = history[(r['id'], r['state'])]
        since = (problems.get(r.get('problem')) or {}).get('fix_deployed_t', -1)  # a released fix resets the budget
        doer_tries = sum(1 for a in prior if a['executor'] == 'doer' and a['status'] in ('failed', 'awaiting_proof')
                         and a['created_t'] >= since)
        reason = 'playbook'
        if play is None:
            play = next(p for p in PLAYBOOKS if p['id'] == 'escalated_recovery')
            reason = 'no playbook for this state'
        tier = (st.get('guardrail') or {}).get('tier', 'restricted')  # locked in the published version
        mode = {'autonomous': 'auto', 'assisted': 'approve'}.get(tier, 'human') if play['executor'] == 'doer' else 'human'
        request = st.get('recovery_request') if play['executor'] == 'doer' else None
        recovery_action = play['id']
        if play['executor'] == 'doer' and (mode == 'human' or st.get('recovery_automation') != 'ai_agent' or not request):
            mode = 'human'
            reason = 'Human recovery selected in Studio' if request else 'No approved demo recovery API inputs'
            play = {**next(p for p in PLAYBOOKS if p['id'] == 'escalated_recovery'), 'topic': play.get('topic'),
                    'title': play['title'] + ' (manual)', 'from': play['id']}
        if play['executor'] == 'doer' and doer_tries >= settings['doer_max_attempts']:
            reason = f'Doer failed {doer_tries}× — handing to a person'
            play = {**next(p for p in PLAYBOOKS if p['id'] == 'escalated_recovery'), 'topic': play.get('topic'),
                    'doer_retry_after_fix': play.get('doer_retry_after_fix', False), 'from': play['id']}
            mode = 'human'
        if mode == 'human':
            prob = problems.get(r.get('problem')) or {}
            team = play.get('team') or prob.get('owner') or (st['recovery_owner'] if st['kind'] == 'exception' else st['owner'])
            who = settings['people'].get(team, ['On-call'])[0]
            executor, due = 'human', now + settings['human_recovery_sla']
            status = 'open'
        else:
            team, who = 'Doer Agent', 'Doer Agent'
            executor, due = 'doer', now + settings['doer_recovery_sla']
            status = 'queued' if mode == 'auto' else 'awaiting_approval'
        aid = f'A-{seq:04d}'
        seq += 1
        a = dict(id=aid, run=r['id'], problem=r.get('problem'), state=r['state'], state_label=st['label'],
                 executor=executor, action=play['id'], title=play['title'], playbook=play, team=team, assignee=who,
                 case_id=alert['case_id'], case_ref=alert['case_ref'], recovery_node_id=st['id'],
                 recovery_action_id=recovery_action, recovery_adapter=(request or {}).get('adapter'),
                 escalation_rule_id=alerts[r['id']]['span_id'], escalation_node_id=alerts[r['id']]['node_id'],
                 policy_version=version['id'], level=0, created_t=round(now, 3), due_t=round(due, 3), status=status,
                 attempt=sum(1 for x in prior if x['executor'] == executor) + 1, receipts=[], reason=reason,
                 history=[dict(t=round(now, 3), what=f'Assigned to {who} via {play["title"]} ({reason}).')])
        create.append(a)
        batches[(r.get('problem'), play['id'], executor, team, reason)].append(a)

    # 3. One explainable decision per routing batch
    for (pid, action, executor, team, reason), items in batches.items():
        prob = problems.get(pid) if pid else None
        play = items[0]['playbook']
        mode = 'auto' if items[0]['status'] == 'queued' else items[0]['status']
        if executor == 'human':
            n = ctx.tool('notify.send', items[0]['assignee'], 'Slack + OWE inbox',
                         f'{len(items)} customer(s) need “{play["title"]}”' + (f' ({pid})' if pid else '') +
                         f'. Recovery SLA {ctx.tool("settings.read")["human_recovery_sla"]} min.', pid)
        rec = ctx.decide(
            kind='assignment', title=f'Routed {len(items)} run(s) to {team}: {play["title"]}',
            subject=dict(type='problem', id=pid) if pid else dict(type='run', id=items[0]['run']),
            summary=(f'{", ".join(a["run"] for a in items[:4])}{"…" if len(items) > 4 else ""} → {items[0]["assignee"]}. '
                     f'Recovery SLA {round(items[0]["due_t"] - now)} min.'),
            reasoning=[f'Stuck at “{items[0]["state_label"]}”' + (f'; problem {pid} ({prob["class"].replace("_", " ")}).' if prob else '.'),
                       f'Playbook {play["id"]}: executor {play["executor"]}. Reason: {reason}.',
                       f'Approved guardrail in {items[0]["policy_version"]} permits routing to {mode}.'] + [f'Guard: {g}' for g in play.get('guards', [])]
                      + ([play['why']] if play.get('why') else []),
            evidence=[dict(type='playbook', label=play['title'], ref='owe/skills/supervision/playbooks.json')],
            confidence=0.95 if reason == 'playbook' else 0.75,
            alternatives=[dict(option='Assign to a human first', why_not='A safe, idempotent automated action exists.')] if executor == 'doer'
            else [dict(option='Let the Doer act', why_not=reason if 'Doer' in reason else 'No automated action is permitted for this state.')],
            policy=['Every stuck customer has exactly one live owner.', 'Recovery is verified by source evidence, never by the assignee.'],
            outcome='assigned')
        for a in items:
            a['decision'] = rec['id']
        log.append(dict(text=f'Supervision routed {len(items)} run(s){" of " + pid if pid else ""} to {items[0]["assignee"]}: {play["title"]}.', ref=pid))
    # 4. Assisted tier: draft a proactive customer update for paid customers kept waiting
    comms = []
    for pid, p in problems.items():
        if p.get('comms') or p['status'] == 'resolved' or p['oldest_min'] < 30:
            continue
        paid = [i for i in p['open_runs'] if i in alerts and any('captured' in h['state'] for h in runs[i]['history'])]
        if not paid:
            continue
        eta = settings.get('comms_eta_min', 90)
        text = ('Hi {first_name}, your payment of ₹{premium} for your ACKO motor policy is confirmed. '
                'Your policy document is taking longer than usual — our team is on it and you will receive it within '
                f'{eta // 60 if eta >= 60 else eta} {"hours" if eta >= 120 else "hour" if eta >= 60 else "minutes"}. No action is needed from you. — Team ACKO')
        rec = ctx.decide(kind='comms', title=f'Drafted customer update for {pid}', subject=dict(type='problem', id=pid),
                         summary=f'{len(paid)} paid customer(s) waiting up to {round(p["oldest_min"])} min. Draft awaits human sign-off.',
                         reasoning=['Customers who have paid and wait more than 30 min should hear from us before they call.',
                                    'Customer communication is Assisted tier: the agent drafts, a person approves.',
                                    'The message promises no specific outcome beyond the recovery window.'],
                         evidence=[dict(type='problem', label=pid, ref=p['headline'])], confidence=0.85,
                         policy=['Assisted tier: no customer message is sent without human sign-off.'], outcome='awaiting_signoff')
        comms.append(dict(problem=pid, customers=paid, text=text, status='awaiting_signoff', drafted_t=round(now, 3),
                          decision=rec['id'], channel='SMS + email'))
        log.append(dict(text=f'Supervision drafted a customer update for {len(paid)} customer(s) in {pid}; awaiting sign-off.', ref=pid))
    return dict(create=create, update=update, log=log, comms=comms)
