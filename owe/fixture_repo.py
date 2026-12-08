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

STATUS_API = '''"""Read-only status probes for support and OWE. Never writes, never triggers side effects."""
from service.runtime import route

# BigQuery tables read by these probes: journey state -> project.dataset.table.
# This mapping is the code-first warehouse binding: the platform reads these refs
# from Git (with file:line evidence) before it scans any warehouse catalog.
STATE_TABLES = {
    'checkout.started': 'storm-wall-185017.segment.motor_checkout_events',
    'payment.initiated': 'storm-wall-185017.payinservice_silver.payment_flat',
    'payment.captured': 'storm-wall-185017.payinservice_silver.payment_flat',
    'payment.failed': 'storm-wall-185017.payinservice_silver.payment_flat',
    'policy.issued': 'storm-wall-185017.Stage.ackore_policy',
    'policy.issuance_blocked': 'storm-wall-185017.Stage.ackore_policy',
    'document.generated': 'storm-wall-185017.docsvc.policy_artifacts',
    'document.sent': 'storm-wall-185017.mongo_sureos_silver.communication_history',
    'document.delivered': 'storm-wall-185017.stream_ingestion_prod_silver.acko_central_tpd_communication_history',
    'document.bounced': 'storm-wall-185017.stream_ingestion_prod_silver.acko_central_tpd_communication_history',
}


@route('GET', '/motor/orders/{order_id}/status')
def order_status(order_id):
    """Read-only: the order's current state, joined from the systems of record above."""
    return {'order_id': order_id, 'state': 'derived from the tables above'}
'''

SUPPORT_TOOLS = '''"""Support tools that mutate: a GET here is NOT a passive probe.

This file proves the composer's dangerous-GET filter: order_recheck is named like
a read, but it reconciles with the payment provider and re-fires their webhook —
so it must never be offered as a verification curl, even though it is convenient.
"""
from service.runtime import route, publish


@route('GET', '/motor/orders/{order_id}/recheck')
def order_recheck(order_id):
    """Reconciles with the payment provider and re-fires their webhook: NOT read-only."""
    publish('payment.result_polled', order_id=order_id)
    return {'order_id': order_id, 'rechecked': True}
'''

OPS_CONSOLE = '''"""Internal operations console: re-send internal commands that were lost in flight.

Recovery endpoints live here on purpose — the public service never exposes a
write that re-triggers a customer step. Every handler is idempotent by contract:
the receiving service ignores duplicate deliveries.
"""
from service.runtime import route, publish

REPUBLISHABLE = ('policy.issue_requested', 'document.generate_requested', 'document.send_requested')

_SENT = set()


def already_sent(order_id, topic):
    """Duplicate re-sends are ignored: the service handlers are idempotent."""
    key = (order_id, topic)
    if key in _SENT:
        return True
    _SENT.add(key)
    return False


@route('POST', '/ops/orders/{order_id}/republish')
def republish(order_id, topic):
    """Re-send one internal command (issuance request, document generate/send).

    No second payment, policy or email is ever created: the service handlers
    ignore duplicates (idempotency guards in payments.py, issuance.py, documents.py).
    """
    if topic not in REPUBLISHABLE:
        return {'error': f'{topic} is not republishable'}
    if already_sent(order_id, topic):
        return {'republished': topic, 'duplicate': True}
    publish(topic, order_id=order_id)
    return {'republished': topic}
'''

OPS_README = '''# acko-ops-console

Internal operations console. Recovery endpoints that re-send internal commands.
Never exposed on the public gateway; reachable from the ops network only.
'''

K8S_README = '''# acko-kubernetes (fixture)

Deployment manifests for the demo services, one branch per environment.
Ingress hosts in `ingress/*.yaml` are the hostname bindings the platform scans
to compose verification and recovery cURLs. Hosts are synthetic demo values.
'''


def _ingress(service: str, host: str) -> str:
    return f'''apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: {service}
  namespace: acko
spec:
  rules:
    - host: {host}
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: {service}
                port:
                  number: 443
'''


K8S_BRANCHES = {
    'master': {'motor-checkout-service': 'api.motor.acko.tech',
               'acko-ops-console': 'ops-console.internal.acko.tech',
               'acko-rto-vahan': 'rto-vahan.internal.acko.tech'},
    'deploy-uat': {'motor-checkout-service': 'api.motor.uat.ackodev.com',
                   'acko-ops-console': 'ops-console.uat.ackodev.com',
                   'acko-rto-vahan': 'rto-vahan.uat.ackodev.com'},
    'PE-12500-staging-cutover': {'motor-checkout-service': 'api.motor.stg.ackodev.com',
                                 'acko-ops-console': 'ops-console.stg.ackodev.com',
                                 'acko-rto-vahan': 'rto-vahan.stg.ackodev.com'},
}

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
    ('2026-12-05T10:05:00+05:30', 'Platform Bot <platform-bot@acko.tech>', 'feat: read-only status API with pinned warehouse bindings', {
        'service/status_api.py': STATUS_API,
    }),
    ('2026-12-06T11:20:00+05:30', 'Karan Shah <karan.shah@acko.tech>', 'feat: support recheck tool that re-fires the provider webhook', {
        'service/support_tools.py': SUPPORT_TOOLS,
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


def build_ops(repo: Path) -> Path:
    """Internal operations console: the recovery endpoints the curl composer hunts for."""
    if (repo / '.git').exists():
        return repo
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, 'init', '-q', '-b', 'main')
    git(repo, 'config', 'user.name', 'OWE')
    git(repo, 'config', 'user.email', 'owe@acko.tech')
    git(repo, 'config', 'commit.gpgsign', 'false')
    for rel, content in {'README.md': OPS_README, '.gitignore': '__pycache__/\n*.pyc\n',
                         'service/__init__.py': '', 'service/runtime.py': RUNTIME,
                         'service/ops_console.py': OPS_CONSOLE}.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(content)
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'feat: idempotent republish endpoint for internal commands')
    return repo


def build_kubernetes(repo: Path) -> Path:
    """Infrastructure manifests, one branch per environment: the hostname registry source."""
    if (repo / '.git').exists():
        return repo
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, 'init', '-q', '-b', 'master')
    git(repo, 'config', 'user.name', 'OWE')
    git(repo, 'config', 'user.email', 'owe@acko.tech')
    git(repo, 'config', 'commit.gpgsign', 'false')
    for branch, services in K8S_BRANCHES.items():
        if branch != 'master':
            git(repo, 'checkout', '-q', '-b', branch)
        (repo / 'ingress').mkdir(parents=True, exist_ok=True)
        (repo / 'README.md').write_text(K8S_README)
        for service, host in services.items():
            (repo / 'ingress' / f'{service}.yaml').write_text(_ingress(service, host))
        git(repo, 'add', '-A')
        git(repo, 'commit', '-q', '-m', f'deploy: ingress hosts for {branch}')
    git(repo, 'checkout', '-q', 'master')
    return repo


# ---------------------------------------------------------------------------
# Synthetic, labeled fixture service: the RTO Vahan upload integration.
#
# It stands in for the real RTO integration so the platform can bind journey
# nodes and compose cURLs against real code, without claiming live ACKO or
# Parivahan access. Its events land in fixture-labeled tables and every host
# it deploys on is fixture-tier, so nothing built from it can claim a
# code-verified or live binding.
# ---------------------------------------------------------------------------
VAHAN_README = '''# acko-rto-vahan (fixture)

RTO Vahan upload: issued policy → Vahan (Parivahan) policy record update →
customer visibility, with a support fallback when the RTO acknowledgement is
late.

Synthetic, labeled fixture service. Its events land in fixture-labeled tables
(`fixture.acko_rto_vahan.*`) and the hosts it deploys on are fixture-tier.
'''

VAHAN_CODEOWNERS = '''# Service ownership
/service/vahan_flow.py     @acko/rto-integration
/service/status_api.py     @acko/rto-integration
/service/support_tools.py  @acko/rto-integration
/service/auth.py           @acko/rto-integration
'''

VAHAN_FLOW = '''"""RTO Vahan upload: policy details → Vahan (Parivahan) record update → customer visibility.

Fixture service (synthetic, labeled). One case runs the mainline path; when the
RTO acknowledgement is late the customer contacts support and the case recovers
through the fallback branch.
"""
from service.runtime import emit, publish, subscribe, route


@route('POST', '/vahan/cases/{order_id}/begin')
@subscribe('policy.issued')
def start_rto_upload(order):
    """Entry: the RTO Vahan upload begins when the policy is issued (event- or API-triggered).

    The customer's action is initiated by the request; assembling the upload
    details can be re-queued by re-sending vahan.details_requested.
    """
    emit('customer.action_initiated', order, channel='app')
    publish('vahan.details_requested', order)


@subscribe('vahan.details_requested')
def assemble_policy_details(order):
    """Collect the policy and vehicle details the RTO upload requires."""
    emit('policy.details_ready', order)
    publish('vahan.upload_requested', order)


@subscribe('vahan.upload_requested')
def queue_upload(order):
    """Create the Vahan upload job for this policy."""
    emit('vahan.upload_prepared', order)
    publish('vahan.submit_requested', order)


@subscribe('vahan.submit_requested')
def submit_to_vahan(order):
    """Submit the policy record to the Vahan (Parivahan) endpoint."""
    already_submitted = order.vahan_submitted
    if already_submitted:
        return
    emit('vahan.upload_submitted', order, attempt=1)
    order.vahan_submitted = True
    publish('vahan.response_check', order)


@subscribe('vahan.response_check')
def record_vahan_response(order):
    """Record the RTO acknowledgement; a late one opens the support path."""
    acknowledged = int(order.id[4:]) % 8 != 0  # fixture: one case in eight is not acknowledged in time
    emit('vahan.response_received', order, acknowledged=acknowledged)
    if not acknowledged:
        emit('support.contact_created', order, channel='in_app')
        publish('vahan.support_followup', order)
    else:
        publish('vahan.confirm_check', order)


@subscribe('vahan.confirm_check')
def confirm_policy_update(order):
    """Confirm the Vahan policy update from the authoritative read-back."""
    emit('vahan.policy_update_confirmed', order)
    publish('vahan.notify_customer', order)


@subscribe('vahan.notify_customer')
def surface_customer_status(order):
    """Make the updated Vahan status visible to the customer."""
    emit('customer.status_visible', order, surface='policy_app')


@subscribe('vahan.support_followup')
def recover_after_support(order):
    """After support intervention, the update is confirmed and the customer is told."""
    emit('recovery.confirmed', order, by='support')
'''

VAHAN_STATUS_API = '''"""Read-only status probes for support and OWE. Never writes, never triggers side effects."""
from service.runtime import route

# Systems of record read by this probe: journey state -> fixture-labeled source.
# The platform reads these refs from Git (with file:line evidence) before it
# composes any verification curl from this route.
STATE_TABLES = {
    'customer.action_initiated': 'fixture.acko_rto_vahan.customer_events',
    'policy.details_ready': 'storm-wall-185017.Stage.ackore_policy',
    'vahan.upload_prepared': 'fixture.acko_rto_vahan.upload_events',
    'vahan.upload_submitted': 'fixture.acko_rto_vahan.upload_events',
    'vahan.response_received': 'fixture.acko_rto_vahan.upload_events',
    'vahan.policy_update_confirmed': 'fixture.acko_rto_vahan.upload_events',
    'customer.status_visible': 'fixture.acko_rto_vahan.customer_events',
    'support.contact_created': 'fixture.acko_rto_vahan.support_contacts',
    'recovery.confirmed': 'fixture.acko_rto_vahan.recovery_log',
}


@route('GET', '/vahan/cases/{order_id}/status')
def vahan_case_status(order_id):
    """Passive probe: the Vahan upload status for one case — current step, RTO
    reference and the state timestamps, joined from the systems of record above.

    Read-only by contract: never writes, never re-fires an integration call.
    """
    return {'order_id': order_id, 'state': 'derived from the systems of record above'}
'''

VAHAN_SUPPORT_TOOLS = '''"""Support tools that mutate: the re-drive that un-sticks a Vahan case.

A GET here would NOT be a passive probe; this endpoint is a POST on purpose.
Idempotent per case and step: duplicate re-drives are recorded and ignored.
"""
from service.runtime import route, publish

_REDRIVEN = set()


def already_redriven(order_id, step):
    """Duplicate re-drives are ignored: the receiving handler treats them as replays."""
    key = (order_id, step)
    if key in _REDRIVEN:
        return True
    _REDRIVEN.add(key)
    return False


@route('POST', '/vahan/cases/{order_id}/redrive')
def redrive_step(order_id, step):
    """Re-drive one Vahan step for a case.

    Re-sends one internal command: vahan.details_requested, vahan.upload_requested,
    vahan.submit_requested, vahan.response_check, vahan.confirm_check,
    vahan.notify_customer or vahan.support_followup. Idempotent per case and
    step; the receiving handler ignores duplicate deliveries.
    """
    if already_redriven(order_id, step):
        return {'order_id': order_id, 'step': step, 'redriven': False, 'duplicate': True}
    publish(step, order_id)
    return {'order_id': order_id, 'step': step, 'redriven': True}
'''

VAHAN_AUTH = '''"""Scoped bearer-token issuance for the case status probe and the support re-drive.

Fixture service (synthetic, labeled). This route is documentation for the
$OWE_TOKEN placeholder the platform puts in every composed cURL: a real
deployment issues the token from its internal identity provider, and that
binding is unverified until the deployed Git and runtime binding is. The
platform names this route; it never calls it.
"""
from service.runtime import route


@route('POST', '/vahan/auth/token')
def issue_support_token(subject, scopes):
    """Issue a short-lived bearer token for read-only case status and the support re-drive.

    Scoped to the subject (a support operator or the platform's read-only
    identity) and the requested scopes; expires in 15 minutes; re-issue freely.
    Grants no access beyond the case status fields — never customer PII.
    """
    return {'token': 'fixture-support-token', 'token_type': 'Bearer',
            'expires_in': 900, 'scopes': list(scopes)}
'''

# (when, author, message, files)
VAHAN_HISTORY = [
    ('2026-12-04T15:10:00+05:30', 'Devika Nair <devika.nair@acko.tech>',
     'feat: RTO Vahan upload flow with customer status and support fallback', {
         'README.md': VAHAN_README, '.gitignore': '__pycache__/\n*.pyc\n', 'service/__init__.py': '',
         'service/runtime.py': RUNTIME, 'service/vahan_flow.py': VAHAN_FLOW,
     }),
    ('2026-12-05T11:35:00+05:30', 'Devika Nair <devika.nair@acko.tech>',
     'feat: read-only case status probe for support and OWE', {
         'service/status_api.py': VAHAN_STATUS_API,
     }),
    ('2026-12-07T09:20:00+05:30', 'Imran Qureshi <imran.qureshi@acko.tech>',
     'feat: idempotent step re-drive for support recovery', {
         'service/support_tools.py': VAHAN_SUPPORT_TOOLS,
     }),
    ('2026-12-08T10:05:00+05:30', 'Devika Nair <devika.nair@acko.tech>',
     'feat: scoped bearer token issuance for status and re-drive access', {
         'service/auth.py': VAHAN_AUTH,
     }),
    ('2026-12-07T09:45:00+05:30', 'Platform Bot <platform-bot@acko.tech>',
     'chore: add CODEOWNERS', {
         'CODEOWNERS': VAHAN_CODEOWNERS,
     }),
]


def build_vahan(repo: Path) -> Path:
    """Case-scoped source repository: the synthetic RTO Vahan upload service."""
    if (repo / '.git').exists():
        return repo
    repo.mkdir(parents=True, exist_ok=True)
    git(repo, 'init', '-q', '-b', 'main')
    git(repo, 'config', 'user.name', 'OWE')
    git(repo, 'config', 'user.email', 'owe@acko.tech')
    git(repo, 'config', 'commit.gpgsign', 'false')
    for when, author, message, files in VAHAN_HISTORY:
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
