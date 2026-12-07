import json
import re
import sqlite3
from contextlib import closing


COMMON = set('about after again before check could customer customers does evidence explain find from happened have issue next problem should show that their them them there these this trace what when where which with would'.split())
SCAN_LIMIT = 200


def problem_text(scope):
    return scope.get('intent') or scope.get('cluster_label') or scope['reason']


def keywords(text):
    return {word.rstrip('s') for word in re.findall(r'[a-z0-9]{4,}', text.casefold()) if word not in COMMON}


def find_related(path, owner_id, run, question, provider, *, repo_scope=None, demo=False):
    """Search recent finished Traces for this employee using issue IDs and keyword overlap."""
    scope = run['scope']
    target = keywords(problem_text(scope) + ' ' + question)
    with closing(sqlite3.connect(path)) as db:
        rows = db.execute('''
            SELECT runs.id, runs.scope, json_extract(runs.result, '$.repo_is_synthetic'),
                   (SELECT json_object('reply', json(turns.reply), 'repo_scope', json_extract(turns.configuration, '$.repo_scope')) FROM trace_turns turns
                    WHERE turns.run_id=runs.id AND turns.owner_id=runs.owner_id AND turns.state='complete'
                      AND json_extract(turns.configuration, '$.provider')=?
                      AND json_array_length(turns.reply, '$.evidence') > 0
                    ORDER BY turns.sequence DESC LIMIT 1)
            FROM trace_runs runs WHERE runs.owner_id=? AND runs.id<>? AND runs.status='succeeded'
            ORDER BY runs.created_at DESC, runs.id DESC LIMIT ?
        ''', (provider, owner_id, run['id'], SCAN_LIMIT)).fetchall()

    matches = []
    for run_id, raw_scope, synthetic, raw_reply in rows:
        prior = json.loads(raw_scope)
        if bool(synthetic) and not demo:
            continue
        if scope['lob'] != 'Unspecified' and prior['lob'] not in {scope['lob'], 'Unspecified'}:
            continue
        title = problem_text(prior)
        words = keywords(title)
        overlap = words & target
        same_issue = scope['id'] != 'custom-discovery' and scope['id'] == prior['id']
        if not same_issue and (len(overlap) < 2 or len(overlap) * 2 < len(words)):
            continue
        reason = 'Same Pulse issue' if same_issue else 'Shared terms: ' + ', '.join(sorted(overlap)[:6])
        saved = json.loads(raw_reply) if raw_reply else {}
        reply = saved.get('reply', {})
        citations = reply.get('evidence', [])
        has_attachment = any(card.get('kind') == 'code' and ' · attachment ' in card['source'] for card in citations)
        has_repo = any(card.get('state') or ' @ ' in card['source'] for card in citations)
        same_repo = bool(repo_scope and repo_scope == saved.get('repo_scope'))
        reusable = bool(citations) and (demo or (has_attachment and not has_repo and not saved.get('repo_scope'))
                                       or (has_repo and same_repo))
        record = {'id': run_id, 'title': title[:150], 'reason': reason, 'reused': reusable}
        if reusable:
            record['finding'] = reply['answer'][:600]
            record['next_step'] = reply['next_step'][:300]
        matches.append(((reusable, same_issue, len(overlap)), record))

    matches.sort(key=lambda item: item[0], reverse=True)
    return {'scanned': len(rows), 'matches': [record for _, record in matches[:3]]}
