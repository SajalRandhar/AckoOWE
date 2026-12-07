"""Bindings for the synthetic demo. State and edge facts come from committed code."""

import re

BINDINGS = {
    'policy-document': ('purchase_motor_policy', '/motor/policy/checkout'),
    'claim-status': ('motor_claim_status', '/motor/claims/status'),
    'renewal-change': ('motor_renewal_quote', '/motor/renewals/quote'),
    'refund-pending': ('motor_refund_status', '/motor/payments/refunds'),
    'policy-correction': ('motor_policy_correction', '/motor/policies/details'),
    'health-documents': ('health_claim_documents', '/health/claims/documents'),
    'health-cashless': ('health_cashless_status', '/health/claims/cashless'),
    'travel-change': ('travel_policy_change', '/travel/policies/details'),
    'unknown-motor': ('motor_support_triage', '/motor/support/triage'),
}

# Require distinguishing terms and leave ambiguous custom requests unbound.
ALIASES = {
    'policy-document': ({'motor', 'car', 'payment', 'paid', 'checkout'}, {'policy', 'document', 'issuance'}),
    'claim-status': ({'motor', 'car'}, {'claim', 'claims'}, {'status', 'update', 'updates'}),
    'renewal-change': ({'renewal', 'renewals', 'renewing'}, {'motor', 'car', 'price', 'quote', 'coverage'}),
    'refund-pending': ({'refund', 'refunds', 'refunded'},),
    'policy-correction': ({'motor', 'car'}, {'policy'}, {'correct', 'correction', 'wrong', 'edit', 'details'}),
    'health-documents': ({'health', 'medical'}, {'documents', 'document'}, {'claim', 'claims', 'again'}),
    'health-cashless': ({'cashless', 'preauthorization'},),
    'travel-change': ({'travel'}, {'policy', 'endorsement'}, {'change', 'update', 'edit', 'correction'}),
    'unknown-motor': ({'motor', 'car'}, {'unclassified', 'triage'}),
}


def match_api(hint: str) -> str | None:
    route = hint.strip().split()[-1] if hint.strip() else ''
    return next((issue_id for issue_id, (_, path) in BINDINGS.items() if route == path), None)


def match_intent(intent: str) -> str | None:
    words = set(re.findall(r'[a-z0-9]+', intent.lower()))
    matches = [(len(criteria), issue_id) for issue_id, criteria in ALIASES.items()
               if all(words & alternatives for alternatives in criteria)]
    if not matches:
        return None
    strength = max(score for score, _ in matches)
    strongest = [issue_id for score, issue_id in matches if score == strength]
    return strongest[0] if len(strongest) == 1 else None
