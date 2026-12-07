"""Adapt the installed Product Journey Mapper to a saved Trace review."""

from hashlib import sha256
from pathlib import Path


SKILL = Path(__file__).resolve().parents[2] / '.cursor/skills/product-journey-mapper'
VERSION = 'product-journey-review-v1'


def build_review(scope, result, diagnosis):
    files = ('SKILL.md', 'reference/output-contract.md', 'reference/evidence-rules.md')
    try:
        digest = sha256(b'\0'.join((SKILL / filename).read_bytes() for filename in files)).hexdigest()
    except OSError:
        return None

    labels = {stage['id']: stage['label'] for stage in result.get('stages', [])}
    stages = [{
        'id': stage['id'],
        'label': stage['label'],
        'source': stage.get('source_ref'),
        'check': stage['proof'],
        'observed_cases': stage.get('observed_cases') if result.get('sample_cases') else None,
    } for stage in result.get('stages', [])]
    return {
        'version': VERSION, 'skill': 'product-journey-mapper', 'skill_digest': digest,
        'activate': False, 'approval': None,
        'journey': scope.journey, 'problem': diagnosis['problem'],
        'diagnosis': {key: diagnosis.get(key) for key in ('status', 'location', 'next_step', 'basis', 'evidence')},
        'start': labels.get(result.get('entry_id')),
        'outcomes': [labels[end] for end in result.get('outcome_ids', ()) if end in labels],
        'stages': stages, 'transitions': result.get('transitions', []), 'branches': result.get('branches', []),
        'handoffs': result.get('dependencies', []),
        'warehouse': diagnosis['warehouse'],
        'measurements': {'interval_pairs': None, 'customer_deadline': None,
                         'detail': 'No validated transition timings or approved customer deadline are available.'},
        'readiness': [
            'Confirm the customer outcome and any compensation branch with the journey owner.',
            'Verify the deployed code and link authoritative runtime observations to each transition.',
            'Review timing evidence and approve the journey before activating monitoring.',
        ],
    }
