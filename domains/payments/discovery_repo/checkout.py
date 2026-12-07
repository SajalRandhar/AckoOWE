"""Synthetic service source for the read-only discovery evaluation."""


@routes.post('/motor/policy/checkout')
def purchase_motor_policy(proposal):
    emit('payment.initiated', proposal)
    if proposal.payment_rejected:
        return decline_payment(proposal)
    capture_payment(proposal)
    issue_policy(proposal)
    publish_document(proposal)


def decline_payment(proposal):
    emit('payment.failed', proposal)


def capture_payment(proposal):
    api.post('/gateway/payments/capture', proposal)
    db.execute('INSERT INTO payment_ledger (proposal_id) VALUES (?)', proposal)
    emit('payment.captured', proposal)


def issue_policy(proposal):
    db.execute('INSERT INTO motor_policy (proposal_id) VALUES (?)', proposal)
    emit('policy.issued', proposal)


def publish_document(proposal):
    api.post('/documents/publish', proposal)
    db.execute('INSERT INTO document_access (proposal_id) VALUES (?)', proposal)
    emit('document.accessible', proposal)
