"""Builds the demo service repository with a real Git history.

The repository is the motor checkout → policy PDF service. Its history contains two
regressions that OWE must find from runtime evidence and Git alone:

* #412 moved UPI intent to an async webhook and dropped the issuance request.
* #431 tightened the PDF client timeout below real render times.

Nothing in this module is read by the agents except through Git and the files it
writes, so the agents learn exactly what an engineer would see in the repository.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

RUNTIME = '''"""Runtime bindings. The platform injects real adapters at boot; tests inject fakes."""
_ctx = None
_handlers = {}


def bind(ctx):
    global _ctx
    _ctx = ctx


def subscribe(topic):
    def decorate(fn):
        _handlers.setdefault(topic, []).append(fn)
        fn.__topic__ = topic
        return fn
    return decorate


def route(method, path):
    def decorate(fn):
        fn.__route__ = (method, path)
        return fn
    return decorate


def handlers(topic):
    return list(_handlers.get(topic, []))


def emit(event, order, **attrs):
    _ctx.emit(event, order, **attrs)


def publish(topic, order, **payload):
    _ctx.publish(topic, order, **payload)


class _Adapter:
    def __init__(self, name):
        self._name = name

    def __getattr__(self, attr):
        return getattr(getattr(_ctx, self._name), attr)


gateway = _Adapter('gateway')
ledger = _Adapter('ledger')
policy_store = _Adapter('policy_store')
renderer = _Adapter('renderer')
comms = _Adapter('comms')
'''

CONTRACTS = '''"""External integration contracts: which callbacks an outbound call can produce."""
CALLBACKS = {
    'gateway.create_payment': ['gateway.payment_result', 'gateway.upi_webhook'],
    'comms.send_policy_email': ['comms.receipt'],
}
'''

CHECKOUT = '''"""Motor checkout entry point."""
from service.runtime import route, emit, gateway


@route('POST', '/motor/checkout')
def start_checkout(order):
    emit('checkout.started', order)
    gateway.create_payment(order)
    emit('payment.initiated', order)
'''

PAYMENTS_V1 = '''"""Payment outcomes from the gateway."""
from service.runtime import subscribe, emit, publish, ledger


@subscribe('gateway.payment_result')
def on_payment_result(order, status):
    """Card and netbanking return synchronously via redirect."""
    if status != 'captured':
        emit('payment.failed', order)
        return
    ledger.record_capture(order)
    emit('payment.captured', order)
    publish('policy.issue_requested', order)
'''

PAYMENTS_V2 = PAYMENTS_V1 + '''

@subscribe('gateway.upi_webhook')
def on_upi_webhook(order, status):
    """UPI payments are confirmed by the Juspay webhook."""
    if status == 'captured':
        ledger.record_capture(order)
        emit('payment.captured', order)
        publish('policy.issue_requested', order)
    else:
        emit('payment.failed', order)
'''

PAYMENTS_V3 = PAYMENTS_V1.replace('Card and netbanking return', 'Card, netbanking and UPI collect return') + '''

@subscribe('gateway.upi_webhook')
def on_upi_webhook(order, status):
    """UPI intent payments are confirmed asynchronously by the Juspay webhook."""
    if status != 'captured':
        emit('payment.failed', order)
        return
    if ledger.already_captured(order):
        return  # duplicate webhook delivery
    ledger.record_capture(order)
    emit('payment.captured', order)
'''

ISSUANCE = '''"""Policy issuance after a verified capture."""
from service.runtime import subscribe, emit, publish, policy_store


@subscribe('policy.issue_requested')
def issue_policy(order):
    if policy_store.exists(order):
        return  # idempotent: one policy per proposal
    if order.kyc_status == 'mismatch':
        emit('policy.issuance_blocked', order, reason='kyc_mismatch')
        return
    policy_number = policy_store.create(order)
    emit('policy.issued', order, policy_number=policy_number)
    publish('document.generate_requested', order)
'''

DOCUMENTS = '''"""Policy PDF generation and delivery."""
from service.runtime import subscribe, emit, publish, renderer, comms

PDF_TIMEOUT_S = {timeout}  # seconds


@subscribe('document.generate_requested')
def generate_pdf(order):
    renderer.render(order, timeout=PDF_TIMEOUT_S)
    emit('document.generated', order)
    publish('document.send_requested', order)


@subscribe('document.send_requested')
def send_document(order):
    comms.send_policy_email(order)
    emit('document.sent', order)


@subscribe('comms.receipt')
def on_delivery_receipt(order, status):
    if status == 'delivered':
        emit('document.delivered', order)
    else:
        emit('document.bounced', order, reason=status)
'''

FAKES = '''"""Test doubles for the runtime context."""
import types

from service import runtime


class Recorder:
    def __init__(self, render_seconds=1.0):
        self.events = []
        self.published = []
        self.captured = set()
        self.policies = set()
        self.render_seconds = render_seconds
        self.gateway = types.SimpleNamespace(create_payment=lambda order: None)
        self.ledger = types.SimpleNamespace(
            record_capture=lambda order: self.captured.add(order.id),
            already_captured=lambda order: order.id in self.captured,
        )
        self.policy_store = types.SimpleNamespace(
            exists=lambda order: order.id in self.policies,
            create=self._create_policy,
        )
        self.renderer = types.SimpleNamespace(render=self._render)
        self.comms = types.SimpleNamespace(send_policy_email=lambda order: None)

    def _create_policy(self, order):
        self.policies.add(order.id)
        return 'POL-' + order.id

    def _render(self, order, timeout):
        if self.render_seconds > timeout:
            raise TimeoutError('render exceeded %ss' % timeout)

    def emit(self, event, order, **attrs):
        self.events.append(event)

    def publish(self, topic, order, **payload):
        self.published.append(topic)


def order(**kw):
    base = dict(id='T1', kyc_status='verified', add_ons=0, payment_method='card')
    base.update(kw)
    return types.SimpleNamespace(**base)


def bind(**kw):
    rec = Recorder(**kw)
    runtime.bind(rec)
    return rec
'''

TEST_CHECKOUT = '''import unittest

from tests.fakes import bind, order
from service import checkout


class CheckoutTest(unittest.TestCase):
    def test_checkout_initiates_payment(self):
        rec = bind()
        checkout.start_checkout(order())
        self.assertEqual(rec.events, ['checkout.started', 'payment.initiated'])


if __name__ == '__main__':
    unittest.main()
'''

TEST_PAYMENTS = '''import unittest

from tests.fakes import bind, order
from service import payments


class PaymentsTest(unittest.TestCase):
    def test_card_capture_requests_issuance(self):
        rec = bind()
        payments.on_payment_result(order(), 'captured')
        self.assertIn('payment.captured', rec.events)
        self.assertIn('policy.issue_requested', rec.published)

    def test_failed_payment_does_not_request_issuance(self):
        rec = bind()
        payments.on_payment_result(order(), 'failed')
        self.assertEqual(rec.events, ['payment.failed'])
        self.assertEqual(rec.published, [])

    def test_upi_webhook_records_capture(self):
        rec = bind()
        payments.on_upi_webhook(order(payment_method='upi_intent'), 'captured')
        self.assertIn('payment.captured', rec.events)
{dup_test}

if __name__ == '__main__':
    unittest.main()
'''

DUP_TEST = '''
    def test_duplicate_webhook_is_ignored(self):
        rec = bind()
        o = order(payment_method='upi_intent')
        payments.on_upi_webhook(o, 'captured')
        payments.on_upi_webhook(o, 'captured')
        self.assertEqual(rec.events.count('payment.captured'), 1)
'''

TEST_DOCUMENTS = '''import unittest

from tests.fakes import bind, order
from service import documents, issuance


class DocumentsTest(unittest.TestCase):
    def test_issued_policy_requests_document(self):
        rec = bind()
        issuance.issue_policy(order())
        self.assertIn('policy.issued', rec.events)
        self.assertIn('document.generate_requested', rec.published)

    def test_kyc_mismatch_blocks_issuance(self):
        rec = bind()
        issuance.issue_policy(order(kyc_status='mismatch'))
        self.assertEqual(rec.events, ['policy.issuance_blocked'])

    def test_simple_policy_pdf_is_generated(self):
        rec = bind(render_seconds=1.5)
        documents.generate_pdf(order())
        self.assertIn('document.generated', rec.events)


if __name__ == '__main__':
    unittest.main()
'''

CODEOWNERS = '''# Service ownership
/service/checkout.py   @acko/motor-growth
/service/payments.py   @acko/payments
/service/issuance.py   @acko/policy-platform
/service/documents.py  @acko/document-services
'''

README = '''# motor-checkout-service

Motor purchase: checkout → payment → policy issuance → policy PDF → customer delivery.
Run the tests with `python -m unittest discover -s tests -t .`
'''

# (when, author, message, files)
HISTORY = [
    ('2026-11-02T11:04:00+05:30', 'Ritika Rao <ritika.rao@acko.tech>', 'feat: motor checkout with card and netbanking payments', {
        'README.md': README, '.gitignore': '__pycache__/\n*.pyc\n', 'service/__init__.py': '', 'service/runtime.py': RUNTIME,
        'service/contracts.py': CONTRACTS, 'service/checkout.py': CHECKOUT,
        'service/payments.py': PAYMENTS_V1, 'tests/__init__.py': '', 'tests/fakes.py': FAKES,
        'tests/test_checkout.py': TEST_CHECKOUT,
        'tests/test_payments.py': TEST_PAYMENTS.replace('{dup_test}', '').replace(
            "    def test_upi_webhook_records_capture(self):\n        rec = bind()\n        payments.on_upi_webhook(order(payment_method='upi_intent'), 'captured')\n        self.assertIn('payment.captured', rec.events)\n", ''),
    }),
    ('2026-11-06T16:40:00+05:30', 'Arjun Mehta <arjun.mehta@acko.tech>', 'feat: issue policy on verified capture', {
        'service/issuance.py': ISSUANCE,
    }),
    ('2026-11-12T10:15:00+05:30', 'Neha Iyer <neha.iyer@acko.tech>', 'feat: generate policy PDF and email it to the customer', {
        'service/documents.py': DOCUMENTS.format(timeout=12), 'tests/test_documents.py': TEST_DOCUMENTS,
    }),
    ('2026-11-19T14:22:00+05:30', 'Ritika Rao <ritika.rao@acko.tech>', 'feat: accept UPI via Juspay webhook', {
        'service/payments.py': PAYMENTS_V2, 'tests/test_payments.py': TEST_PAYMENTS.format(dup_test=''),
    }),
    ('2026-11-24T12:00:00+05:30', 'Platform Bot <platform-bot@acko.tech>', 'chore: add CODEOWNERS', {
        'CODEOWNERS': CODEOWNERS,
    }),
    ('2026-12-01T18:47:00+05:30', 'Karan Shah <karan.shah@acko.tech>', 'refactor: move UPI intent to async webhook with duplicate guard (#412)', {
        'service/payments.py': PAYMENTS_V3, 'tests/test_payments.py': TEST_PAYMENTS.format(dup_test=DUP_TEST),
    }),
    ('2026-12-03T09:31:00+05:30', 'Neha Iyer <neha.iyer@acko.tech>', 'perf: tighten PDF client timeout to fail fast (#431)', {
        'service/documents.py': DOCUMENTS.format(timeout=3),
    }),
]


def git(repo: Path, *args: str, env: dict | None = None, check: bool = True) -> str:
    full_env = {**os.environ, 'GIT_CONFIG_NOSYSTEM': '1', 'GIT_TERMINAL_PROMPT': '0', **(env or {})}
    proc = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, env=full_env)
    if check and proc.returncode:
        raise RuntimeError(f'git {" ".join(args)} failed: {proc.stderr.strip()}')
    return proc.stdout


def build(repo: Path) -> Path:
    """Create the repository if it is absent. Returns its path."""
    if (repo / '.git').exists():
        return repo
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, 'init', '-q', '-b', 'main')
    git(repo, 'config', 'user.name', 'OWE')
    git(repo, 'config', 'user.email', 'owe@acko.tech')
    git(repo, 'config', 'commit.gpgsign', 'false')
    for when, author, message, files in HISTORY:
        for rel, content in files.items():
            path = repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        git(repo, 'add', '-A')
        name, email = author.rsplit(' <', 1)
        env = {'GIT_AUTHOR_DATE': when, 'GIT_COMMITTER_DATE': when, 'GIT_AUTHOR_NAME': name,
               'GIT_AUTHOR_EMAIL': email.rstrip('>'), 'GIT_COMMITTER_NAME': name,
               'GIT_COMMITTER_EMAIL': email.rstrip('>')}
        git(repo, 'commit', '-q', '-m', message, env=env)
    return repo
