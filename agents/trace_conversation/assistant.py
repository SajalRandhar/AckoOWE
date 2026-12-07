import json
from pathlib import Path


VERSION = '1.2.0'
INSTRUCTIONS = Path(__file__).with_name('instructions.md').read_text(encoding='utf-8')


class InvalidTraceReply(ValueError):
    pass


def evidence_cards(result):
    # Structured references only. Never include snippets, raw logs, support transcripts or case identifiers.
    cards = {}
    for i, stage in enumerate(result.get('stages', [])[:40], 1):
        evidence_id = f'E{i}'
        # A pinned source reference supports a code state. Aggregated observations are independent evidence.
        if stage.get('source_ref'):
            cards[evidence_id] = {'id': evidence_id, 'label': stage['label'], 'state': stage['id'],
                                  'source': stage['source_ref'], 'observed': stage.get('observed_cases', 0),
                                  'eligible': stage.get('eligible_cases', result.get('sample_cases', 0))}
    return cards


def answer(run, question, history, skill_guidance, complete, *, code_sources=(), source_note='', related=()):
    result = run.get('result') or {}
    cards = evidence_cards(result)
    excerpts = {}
    for index, source in enumerate(code_sources, 1):
        evidence_id = f'C{index}'
        cards[evidence_id] = {'id': evidence_id, 'label': source['label'], 'source': source['source'], 'kind': 'code'}
        if source.get('url'):
            cards[evidence_id]['url'] = source['url']
        excerpts[evidence_id] = source['code']
    for index, record in enumerate(related, 1):
        evidence_id = f'H{index}'
        cards[evidence_id] = {'id': evidence_id, 'label': record['title'], 'source': 'Historical Trace',
                              'kind': 'history', 'run_id': record['id'], 'reason': record['reason']}
    brief = run['scope']
    prior = [{'question': turn['question'], 'answer': turn['reply']['answer'], 'next_step': turn['reply']['next_step']}
             for turn in history if turn['state'] == 'complete']
    data = {'problem': brief.get('intent') or brief.get('cluster_label') or brief['reason'],
            'finding': result.get('finding', ''), 'synthetic': result.get('repo_is_synthetic', False),
            'warehouse_support': result.get('warehouse'),
            'evidence': list(cards.values()), 'code_excerpts': excerpts, 'source_note': source_note,
            'prior_turns': prior, 'historical_context': [{'id': f'H{index}', 'finding': record['finding'],
                'next_step': record['next_step']} for index, record in enumerate(related, 1)],
            'skills': skill_guidance, 'question': question}
    raw_reply = complete(INSTRUCTIONS, json.dumps(data, ensure_ascii=False))
    try:
        raw_reply = raw_reply.strip()
        if raw_reply.startswith('```json\n') and raw_reply.endswith('\n```'):
            raw_reply = raw_reply[8:-4]
        response = json.loads(raw_reply)
        text, step, refs = response['answer'], response['next_step'], response['evidence_ids']
        basis = response.get('basis', '')
        if (not isinstance(text, str) or not 1 <= len(text.strip()) <= 2400
                or not isinstance(step, str) or not 1 <= len(step.strip()) <= 800
                or not isinstance(basis, str) or len(basis.strip()) > 600
                or not isinstance(refs, list) or len(refs) > 5
                or any(not isinstance(ref, str) or ref not in cards for ref in refs)):
            raise ValueError
    except (ValueError, TypeError, KeyError, AttributeError):
        raise InvalidTraceReply('The reply or its references could not be validated. Try a narrower question.') from None
    return {'answer': text.strip(), 'next_step': step.strip(), 'evidence': [cards[ref] for ref in dict.fromkeys(refs)],
            'source_note': source_note, 'basis': basis.strip()}


def demo_completion(_instructions, prompt):
    data = json.loads(prompt)
    cards = [card for card in data['evidence'] if card.get('state')]
    gap = next((card for card in cards if card['observed'] < card['eligible']), None)
    if gap:
        return json.dumps({'answer': f"In the synthetic sample, {gap['label']} appears in {gap['observed']} of {gap['eligible']} eligible cases. That is an evidence gap.",
                           'next_step': 'Compare the selected stage with the previous confirmed transition.', 'evidence_ids': [gap['id']]})
    if not cards:
        return json.dumps({'answer': 'This run has no matching code evidence.', 'next_step': 'Add a registered repository, API, or event hint in Trace setup.', 'evidence_ids': []})
    card = cards[-1]
    return json.dumps({'answer': f"The synthetic trace shows a code path to {card['label']}.",
                       'next_step': 'Open the evidence card and check which runtime observations support it.', 'evidence_ids': [card['id']]})
