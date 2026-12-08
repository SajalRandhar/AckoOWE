"""Source-system world: executes the *deployed* service code from Git.

Every customer order is driven through the real handler functions of the commit that
is currently deployed. Source events are what those handlers emit. Fix the code in Git,
deploy it, and the world behaves differently — there is no hidden fault flag.
"""
from __future__ import annotations

import heapq
import io
import itertools
import random
import subprocess
import sys
import tarfile
import traceback
import types
from dataclasses import asdict, dataclass, field
from pathlib import Path

# System of record for each event family. Bindings reuse the candidate warehouse
# objects found during the earlier motor payment → policy PDF discovery.
SOURCES = [
    ('checkout.', 'Checkout events', 'segment.motor_checkout_events'),
    ('payment.', 'PayIn ledger', 'storm-wall-185017.payinservice_silver.payment_flat'),
    ('policy.', 'Policy DB', 'storm-wall-185017.Stage.ackore_policy'),
    ('document.generated', 'Document service', 'docsvc.policy_artifacts'),
    # Verified 2026-12-05 (metadata + aggregate-only queries, see owe/sql/comms_proof.sql):
    ('document.sent', 'SureOS comms history', 'storm-wall-185017.mongo_sureos_silver.communication_history'),
    ('document.', 'SES email events', 'storm-wall-185017.stream_ingestion_prod_silver.acko_central_tpd_communication_history'),
    # Fixture-labeled families from the synthetic acko-rto-vahan service: the demo
    # stand-in for the real RTO integration. Tables are fixture-prefixed so no node
    # built on them can claim a live warehouse binding.
    ('vahan.', 'Vahan RTO integration (fixture)', 'fixture.acko_rto_vahan.upload_events'),
    ('customer.', 'Customer actions (fixture)', 'fixture.acko_rto_vahan.customer_events'),
    ('support.', 'Support contacts (fixture)', 'fixture.acko_rto_vahan.support_contacts'),
    ('recovery.', 'Recovery log (fixture)', 'fixture.acko_rto_vahan.recovery_log'),
]

FIRST = ['Aarav', 'Diya', 'Kabir', 'Isha', 'Rohan', 'Meera', 'Vihaan', 'Ananya', 'Arnav', 'Saanvi',
         'Reyansh', 'Myra', 'Aditya', 'Kiara', 'Ishaan', 'Tara', 'Dhruv', 'Riya', 'Yash', 'Nisha']
LAST = 'SKMRPGNTDVBJ'
CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Pune', 'Hyderabad', 'Chennai', 'Kolkata', 'Jaipur']
APPS = ['android 8.4.1', 'android 8.4.0', 'ios 8.4.1', 'web']
METHODS = [('card', .32), ('netbanking', .12), ('upi_collect', .34), ('upi_intent', .22)]
LATENCY = {  # minutes, publish → handler
    'policy.issue_requested': (0.3, 2.0),
    'document.generate_requested': (0.2, 1.5),
    'document.send_requested': (0.2, 1.0),
    # RTO Vahan upload steps (fixture service): the external RTO round trip is the slow hop.
    'vahan.details_requested': (0.3, 2.0),
    'vahan.upload_requested': (0.5, 2.5),
    'vahan.submit_requested': (0.5, 2.0),
    'vahan.response_check': (2.0, 8.0),
    'vahan.confirm_check': (1.0, 4.0),
    'vahan.notify_customer': (0.2, 1.5),
    'vahan.support_followup': (6.0, 30.0),
}


def source_for(event: str) -> tuple[str, str]:
    for prefix, name, table in SOURCES:
        if event.startswith(prefix):
            return name, table
    return 'Unbound', 'unbound'


@dataclass
class Order:
    id: str
    customer: str
    phone: str
    premium: int
    vehicle: str
    payment_method: str
    add_ons: int
    kyc_status: str
    email_ok: bool
    city: str
    app_version: str
    created_t: float
    ticket: dict | None = None
    vahan_submitted: bool = False

    def view(self):
        return asdict(self)


@dataclass
class Event:
    id: int
    order_id: str
    name: str
    t: float
    source: str
    table: str
    handler: str
    file: str
    line: int
    sha: str
    attrs: dict = field(default_factory=dict)


class ServiceRuntime:
    """Loads one Git commit of the service and runs its handlers."""

    def __init__(self, repo: Path, deploy_root: Path,
                 modules: tuple = ('checkout', 'payments', 'issuance', 'documents')):
        self.repo = repo
        self.deploy_root = deploy_root
        self.module_names = modules
        self.sha = None
        self.handlers: dict[str, list] = {}
        self.modules: dict[str, types.ModuleType] = {}

    def deploy(self, ref: str = 'main') -> str:
        sha = subprocess.run(['git', '-C', str(self.repo), 'rev-parse', ref], capture_output=True,
                             text=True, check=True).stdout.strip()
        target = self.deploy_root / sha
        if not (target / 'service').exists():
            data = subprocess.run(['git', '-C', str(self.repo), 'archive', sha, 'service'],
                                  capture_output=True, check=True).stdout
            target.mkdir(parents=True, exist_ok=True)
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                try:
                    tar.extractall(target, filter='data')
                except TypeError:  # Python without extraction filters
                    tar.extractall(target)
        for name in [m for m in sys.modules if m == 'service' or m.startswith('service.')]:
            del sys.modules[name]
        sys.path.insert(0, str(target))
        try:
            import importlib
            runtime = importlib.import_module('service.runtime')
            for mod in self.module_names:
                try:
                    self.modules[mod] = importlib.import_module('service.' + mod)
                except ModuleNotFoundError:
                    pass
            self.runtime = runtime
            self.handlers = {k: list(v) for k, v in runtime._handlers.items()}
        finally:
            sys.path.remove(str(target))
            for name in [m for m in sys.modules if m == 'service' or m.startswith('service.')]:
                del sys.modules[name]
        self.root = target
        self.sha = sha
        return sha

    def rel(self, filename: str) -> str:
        try:
            return str(Path(filename).relative_to(self.root))
        except ValueError:
            return Path(filename).name


class World:
    """Customers, external dependencies and the deployed service, on a virtual clock."""

    def __init__(self, runtime: ServiceRuntime, seed: int = 7, on_event=None, extra_runtimes=()):
        self.rt = runtime
        self.rts = [runtime, *extra_runtimes]  # extra deployed services that subscribe to source topics
        self._fn_rt = {}  # handler -> the runtime that owns it (filled as topics are delivered)
        self._active = runtime
        self.rng = random.Random(seed)
        self.t = 0.0
        self.queue: list = []
        self.seq = itertools.count()
        self.event_ids = itertools.count(1)
        self.order_ids = itertools.count(24001)
        self.orders: dict[str, Order] = {}
        self.events: list[Event] = []
        self.errors: list[dict] = []
        self.policies: set[str] = set()
        self.captured: set[str] = set()
        self.rate = 1.1  # orders per minute
        self.on_event = on_event or (lambda e: None)
        self._handler = ('', '')
        self.runtime_ctx = types.SimpleNamespace(
            emit=self._emit, publish=self._publish,
            gateway=types.SimpleNamespace(create_payment=self._create_payment),
            ledger=types.SimpleNamespace(record_capture=lambda o: self.captured.add(o.id),
                                         already_captured=lambda o: o.id in self.captured),
            policy_store=types.SimpleNamespace(exists=lambda o: o.id in self.policies, create=self._create_policy),
            renderer=types.SimpleNamespace(render=self._render),
            comms=types.SimpleNamespace(send_policy_email=self._send_email),
        )

    # ---- dependency adapters -------------------------------------------------
    def _schedule(self, delay, topic, order_id, **kw):
        heapq.heappush(self.queue, (self.t + delay, next(self.seq), topic, order_id, kw))

    def _create_payment(self, order):
        status = 'failed' if self.rng.random() < 0.06 else 'captured'
        if order.payment_method == 'upi_intent':
            self._schedule(self.rng.uniform(1, 4), 'gateway.upi_webhook', order.id, status=status)
            if self.rng.random() < 0.12:  # gateways redeliver webhooks
                self._schedule(self.rng.uniform(4, 8), 'gateway.upi_webhook', order.id, status=status)
        else:
            self._schedule(self.rng.uniform(0.5, 2.5), 'gateway.payment_result', order.id, status=status)

    def _create_policy(self, order):
        self.policies.add(order.id)
        # The policy store notifies the bus when it creates a record (CDC): a deployed
        # service that subscribes to policy.issued reacts to the new policy — e.g. the
        # RTO Vahan fixture uploads the record to Vahan.
        self._publish('policy.issued', order)
        return 'POL' + order.id[4:] + '%03d' % self.rng.randint(100, 999)

    def _render(self, order, timeout):
        seconds = 1.0 + 1.0 * order.add_ons + self.rng.uniform(0, 1.0)
        if seconds > timeout:
            raise TimeoutError(f'PDF render took {seconds:.1f}s, client timeout is {timeout}s')

    def _send_email(self, order):
        status = 'delivered' if order.email_ok else 'hard_bounce'
        self._schedule(self.rng.uniform(1, 5), 'comms.receipt', order.id, status=status)

    # ---- runtime context -------------------------------------------------------
    def _emit(self, name, order, **attrs):
        frame = sys._getframe(2)
        source, table = source_for(name)
        ev = Event(next(self.event_ids), order.id, name, round(self.t, 3), source, table,
                   self._handler[0], self._active.rel(frame.f_code.co_filename), frame.f_lineno,
                   self._active.sha[:7], attrs)
        self.events.append(ev)
        self.on_event(ev)

    def _publish(self, topic, order, **payload):
        lo, hi = LATENCY.get(topic, (0.2, 1.0))
        self._schedule(self.rng.uniform(lo, hi), topic, order.id, **payload)

    def invoke(self, fn, order, *args, **kw):
        rt = self._fn_rt.get(fn, self.rt)
        rt.runtime.bind(self.runtime_ctx)
        self._active = rt
        code = fn.__code__
        self._handler = (fn.__name__, rt.rel(code.co_filename))
        try:
            fn(order, *args, **kw)
        except Exception as exc:  # the service crashed: keep the log line as evidence
            tb = traceback.extract_tb(exc.__traceback__)
            frame = next((f for f in reversed(tb) if str(rt.root) in f.filename), tb[-1])
            self.errors.append(dict(t=round(self.t, 3), order_id=order.id, handler=fn.__name__,
                                    file=rt.rel(frame.filename), line=frame.lineno,
                                    code=(frame.line or '').strip(), type=type(exc).__name__,
                                    message=str(exc), sha=rt.sha[:7]))
        finally:
            self._active = self.rt
            self._handler = ('', '')

    def deliver(self, topic, order_id, **kw):
        order = self.orders[order_id]
        fns = []
        for rt in self.rts:  # every deployed service that subscribed to this topic
            for fn in rt.handlers.get(topic, []):
                self._fn_rt.setdefault(fn, rt)
                fns.append(fn)
        for fn in fns:
            self.invoke(fn, order, **kw)

    # ---- customers ------------------------------------------------------------------
    def new_order(self) -> Order:
        r = self.rng
        method = r.choices([m for m, _ in METHODS], [w for _, w in METHODS])[0]
        oid = 'MTR-%d' % next(self.order_ids)
        order = Order(
            id=oid, customer=f'{r.choice(FIRST)} {r.choice(LAST)}.', phone='••••%04d' % r.randint(0, 9999),
            premium=r.choice([2140, 3890, 6420, 8999, 11250, 14780, 18600, 23450]),
            vehicle=r.choices(['car', 'bike'], [0.7, 0.3])[0], payment_method=method,
            add_ons=r.choices([0, 1, 2, 3], [0.5, 0.3, 0.13, 0.07])[0],
            kyc_status='mismatch' if r.random() < 0.03 else 'verified',
            email_ok=r.random() > 0.04, city=r.choice(CITIES), app_version=r.choice(APPS),
            created_t=round(self.t, 3))
        self.orders[oid] = order
        entry = next(fn for mod in self.rt.modules.values() for fn in vars(mod).values()
                     if callable(fn) and getattr(fn, '__route__', None) == ('POST', '/motor/checkout'))
        self.invoke(entry, order)
        return order

    def maybe_ticket(self, order: Order, waiting_since: float, stuck_label: str):
        """Customers who wait long enough contact support (Pulse signal)."""
        h = int(order.id[4:]) * 2654435761 % 1000  # deterministic per customer
        if order.ticket or h >= 300 or self.t - waiting_since < 35 + h % 150:
            return
        if True:
            text = {
                'payment.captured': 'I paid for my motor policy but have not received the policy.',
                'policy.issued': 'My policy is issued but the PDF never came.',
                'policy.issuance_blocked': 'Payment done, the app says policy is under review.',
                'document.bounced': 'I did not get any email with my policy document.',
            }.get(stuck_label, 'Still waiting for my policy document after payment.')
            order.ticket = dict(id='FD-%d' % self.rng.randint(480000, 499999), t=round(self.t, 3),
                                channel=self.rng.choice(['Call', 'Chat', 'Email']), text=text)

    def advance(self, minutes: float):
        end = self.t + minutes
        while True:
            next_arrival = self.t + self.rng.expovariate(self.rate) if self.rate else float('inf')
            next_due = self.queue[0][0] if self.queue else float('inf')
            if min(next_arrival, next_due) > end:
                break
            if next_due <= next_arrival:
                when, _, topic, oid, kw = heapq.heappop(self.queue)
                self.t = when
                self.deliver(topic, oid, **kw)
            else:
                self.t = next_arrival
                self.new_order()
        self.t = end

    # ---- operator actions (used by the Doer and human specialists) ----------------
    def republish(self, topic, order_id, **kw):
        self._schedule(self.rng.uniform(0.3, 1.5), topic, order_id, **kw)

    # ---- persistence ------------------------------------------------------------------
    def dump(self):
        return dict(t=self.t, queue=self.queue, orders={k: o.view() for k, o in self.orders.items()},
                    events=[asdict(e) for e in self.events], errors=self.errors, policies=sorted(self.policies),
                    captured=sorted(self.captured), rng=self.rng.getstate(), rate=self.rate,
                    next_event=self.events[-1].id + 1 if self.events else 1,
                    next_order=max([int(k[4:]) for k in self.orders] or [24000]) + 1)

    def load(self, d):
        self.t = d['t']
        self.queue = [tuple(q) for q in d['queue']]
        heapq.heapify(self.queue)
        self.orders = {k: Order(**v) for k, v in d['orders'].items()}
        self.events = [Event(**e) for e in d['events']]
        self.errors = d['errors']
        self.policies = set(d['policies'])
        self.captured = set(d['captured'])
        st = d['rng']
        self.rng.setstate((st[0], tuple(st[1]), st[2]))
        self.rate = d['rate']
        self.event_ids = itertools.count(d['next_event'])
        self.order_ids = itertools.count(d['next_order'])
        self.seq = itertools.count(max([q[1] for q in self.queue] or [0]) + 1)
