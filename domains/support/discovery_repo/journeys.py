"""Synthetic service source. OWE inspects this committed file without executing it."""


@routes.get('/motor/claims/status')
def motor_claim_status(case):
    emit('claim.status_requested', case)
    db.execute('SELECT status FROM motor_claims WHERE claim_id = ?', case)
    emit('claim.status_loaded', case)
    api.get('/claims/customer-timeline', case)
    emit('claim.status_visible', case)


@routes.post('/motor/renewals/quote')
def motor_renewal_quote(case):
    emit('renewal.quote_requested', case)
    db.execute('SELECT coverage FROM renewal_offers WHERE policy_id = ?', case)
    emit('renewal.coverage_loaded', case)
    api.post('/renewals/rating', case)
    emit('renewal.quote_available', case)


@routes.get('/motor/payments/refunds')
def motor_refund_status(case):
    db.execute('SELECT refund_id FROM refund_requests WHERE order_id = ?', case)
    emit('refund.requested', case)
    if case.provider_rejected:
        return record_failed_refund(case)
    api.get('/gateway/refunds/settlement', case)
    emit('refund.settlement_confirmed', case)


def record_failed_refund(case):
    db.execute('UPDATE refund_requests SET failed = 1 WHERE refund_id = ?', case)
    emit('refund.failed', case)


@routes.patch('/motor/policies/details')
def motor_policy_correction(case):
    emit('correction.request_received', case)
    api.post('/policies/endorsements', case)
    emit('correction.endorsement_recorded', case)
    db.execute('SELECT document_id FROM policy_versions WHERE policy_id = ?', case)
    emit('correction.revised_policy_available', case)


@routes.post('/health/claims/documents')
def health_claim_documents(case):
    emit('documents.received', case)
    db.execute('SELECT status FROM health_claim_documents WHERE claim_id = ?', case)
    emit('documents.matched_to_claim', case)
    api.post('/claims/document-review', case)
    emit('documents.review_accepted', case)


@routes.get('/health/claims/cashless')
def health_cashless_status(case):
    emit('cashless.request_received', case)
    api.get('/hospitals/preauthorization/status', case)
    emit('cashless.decision_received', case)
    db.execute('SELECT decision FROM cashless_authorizations WHERE claim_id = ?', case)
    emit('cashless.decision_available', case)


@routes.patch('/travel/policies/details')
def travel_policy_change(case):
    emit('travel.change_requested', case)
    api.post('/travel/endorsements', case)
    emit('travel.endorsement_issued', case)
    db.execute('SELECT document_id FROM travel_policy_versions WHERE policy_id = ?', case)
    emit('travel.amended_policy_available', case)


@routes.post('/motor/support/triage')
def motor_support_triage(ticket):
    emit('support.ticket_received', ticket)
    db.execute('SELECT category FROM support_intake WHERE ticket_id = ?', ticket)
    emit('support.reason_checked', ticket)
    api.post('/support/classification-review', ticket)
    emit('support.routed_for_review', ticket)
