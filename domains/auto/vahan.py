"""Interpret a captured Auto Policy IIB status for one Vahan journey node."""
from datetime import datetime, timezone
import re


CONFIRMED_NODE = 'vahan.policy_update_confirmed'
UPLOAD_NODES = frozenset({'vahan.upload_prepared', 'vahan.upload_submitted'})
PENDING_STATUSES = frozenset({'STARTED', 'COMPARED', 'SCHEDULED', 'SUCCESS', 'FAILURE'})
KNOWN_STATUSES = PENDING_STATUSES | {'UPLOADED', 'NOT_REQUIRED', 'SUPERSEDED'}
STATUS_PATH = '/api/v2/policies/policy-event-status'


def verification_curl(expected_status, host):
    """Show the Auto Policy read for a single policy's current IIB status."""
    if not re.fullmatch(r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', host):
        raise ValueError('Set OWE_VAHAN_STATUS_HOST to the approved Auto Policy hostname.')
    command = (
        'curl --fail-with-body --silent --show-error --retry 0 --max-time 10 --get \\\n'
        f"  'https://{host}{STATUS_PATH}' \\\n"
        '  --data-urlencode "policyNumber=${POLICY_NUMBER:?Set the full policy number including its version}" \\\n'
        "  --header 'X-SOURCE-ID: agent-postman' \\\n"
        '  --header "X-REQUEST-ID: ${REQUEST_ID:?Set a unique trace ID}"'
    )
    scope = ('Check that an IIB record exists for the exact policy version and upload endpoint. '
             'Use the node’s table proof for the first recorded status.' if expected_status == 'ENTRY' else
             f'Check that the current IIB record matches the exact policy version and upload endpoint '
             f'and reports {expected_status}. Use the table proof for historical observations.')
    return dict(value=command, scope=scope, tier='runtime-verified', host_tier='production', runtime_verified=True,
                method='GET', path=STATUS_PATH, host=host, route_evidence=f'Auto Policy · GET {STATUS_PATH}',
                parameters=[dict(name='POLICY_NUMBER', location='query',
                                 source='Full policy number, including its version, from the authorized case'),
                            dict(name='REQUEST_ID', location='header', source='Generate a unique trace ID for the request')])


def assess_node(node_id, case, capture, *, now: datetime, max_age_s: int) -> dict:
    """Return an Analyst observation or evidence gap and an optional Supervisor referral."""
    if not isinstance(case.get('case_ref'), str) or not re.fullmatch('[a-f0-9]{64}', case['case_ref']):
        raise ValueError('case_ref must be the pseudonym from Analyst intake')
    policy_number = case.get('policy_number')
    if not isinstance(policy_number, str) or not re.fullmatch(r'[A-Za-z0-9]+/\d+', policy_number):
        raise ValueError('case needs the full versioned policy number')
    if not isinstance(max_age_s, int) or isinstance(max_age_s, bool) or max_age_s <= 0:
        raise ValueError('max_age_s must be a positive integer')

    started_at = _timestamp(case['started_at'])
    observed_at = _timestamp(capture['observed_at'])
    if now.tzinfo is None:
        raise ValueError('now must include a timezone')

    result = dict(schema_version='vahan.node_evidence.v1', case_ref=case['case_ref'],
                  node_id=node_id, source_status=None, observation=None,
                  evidence_gap=None, rectification=None)
    if node_id not in UPLOAD_NODES and node_id != CONFIRMED_NODE:
        return {**result, 'evidence_gap': 'This node needs its own authoritative source.'}
    if not started_at <= observed_at <= now or (now - observed_at).total_seconds() > max_age_s:
        return {**result, 'evidence_gap': 'The IIB status read is stale or outside this case.'}

    body = capture.get('response')
    record = (body.get('iib_status') or body.get('iibStatus')) if isinstance(body, dict) else None
    if not isinstance(record, dict) or (record.get('policy_number') or record.get('policyNumber')) != policy_number:
        return {**result, 'evidence_gap': 'The IIB record does not match the exact policy version.'}
    status = record.get('status')
    if not isinstance(status, str) or status not in KNOWN_STATUSES:
        return {**result, 'evidence_gap': 'The IIB record has no usable status.'}

    result['source_status'] = status
    if node_id in UPLOAD_NODES:
        result['evidence_gap'] = 'The IIB record does not establish when this upload milestone was reached.'
        if status == 'FAILURE':
            result['rectification'] = dict(binding='maverick.iib_retry', decision='supervisor_review',
                                           policy_number_source='exact policy record linked to case_ref',
                                           max_attempts=1, recheck_node=CONFIRMED_NODE)
        return result

    observation = dict(case_ref=case['case_ref'], node_id=node_id, observed_at=observed_at.isoformat(),
                       state='pending', reached_at=None)
    if status == 'UPLOADED':
        try:
            reached_at = _timestamp(capture.get('confirmed_at'))
        except ValueError:
            return {**result, 'evidence_gap': 'The original Vahan confirmation time is required.'}
        if not started_at <= reached_at <= observed_at:
            return {**result, 'evidence_gap': 'The Vahan confirmation time is outside this case.'}
        observation.update(state='reached', reached_at=reached_at.isoformat())
    elif status not in PENDING_STATUSES:
        return {**result, 'evidence_gap': 'This record does not establish the selected milestone.'}
    result['observation'] = observation
    return result


def _timestamp(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError('timestamp must be an ISO 8601 string with a timezone')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('timestamp must include a timezone')
    return parsed.astimezone(timezone.utc)


def main():
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True)
    parser.add_argument('--case', required=True, type=Path)
    parser.add_argument('--capture', required=True, type=Path)
    parser.add_argument('--max-age-seconds', required=True, type=int)
    args = parser.parse_args()
    try:
        case = json.loads(args.case.read_text(encoding='utf-8'))
        capture = json.loads(args.capture.read_text(encoding='utf-8'))
        result = assess_node(args.node, case, capture, now=datetime.now(timezone.utc),
                             max_age_s=args.max_age_seconds)
    except (OSError, AttributeError, KeyError, TypeError, ValueError):
        parser.exit(1, 'Could not read valid case and capture inputs. See domains/auto/README.md.\n')
    print(json.dumps(result))
    return 2 if result['evidence_gap'] and not result['rectification'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
