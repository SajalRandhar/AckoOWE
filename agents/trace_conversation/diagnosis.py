"""Build a diagnosis from bounded source receipts and an optional approved model."""

import re

from agents.trace_conversation.assistant import answer


QUESTION = 'Summarize the reported problem, the most relevant code handoff, and the next fix or verification step.'


def diagnose(scope, sources, warehouse, *, complete=None, guidance=()):
    problem = scope.intent or scope.cluster_label or scope.reason
    implementation = next((source for source in sources if source.get('role') != 'supporting'), None)
    symbol = next((match[1] for line in implementation['code'].splitlines()
                   if (match := re.match(r'^\d+:\s*(?:(?:async\s+)?def|function|func|class)\s+([A-Za-z_]\w*)', line))), '') if implementation else ''
    location = ('Closest code candidate: ' + implementation['label'] + (f' ({symbol})' if symbol else '') + '. The failing handoff is still unverified.'
                if implementation else 'No matching implementation was pinned. Available references can help narrow the search.')
    next_step = ('Correlate a verified occurrence with the input and output of the candidate handoff. Add a test for the missing transition before changing the handler.'
                 if implementation else 'Add the owning repository, route, or event to narrow discovery.')
    result = {'version': 'trace-diagnosis-v1', 'problem': problem, 'location': location, 'next_step': next_step,
              'status': 'Candidate located' if implementation else 'Needs source evidence',
              'warehouse': warehouse, 'basis': '', 'evidence': [
                  {'kind': 'code', 'label': source['label'], 'source': source['source'], 'url': source.get('url')}
                  for source in sources[:2]]}
    if complete and implementation:
        reply = answer({'scope': {'reason': problem}, 'result': {'warehouse': warehouse}}, QUESTION, [],
                       guidance, complete, code_sources=sources)
        if any(card['kind'] == 'code' for card in reply['evidence']):
            result.update(location=reply['answer'], next_step=reply['next_step'],
                          evidence=reply['evidence'], basis=reply['basis'],
                          status='Code hypothesis')
    return result
