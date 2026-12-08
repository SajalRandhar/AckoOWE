"""Drive the SQLite monitor from read-only adapters over the simulated service."""
from collections import defaultdict
from contextlib import closing
from datetime import timedelta
from hashlib import sha256
import json
import sqlite3

from analyst_agent.monitor import store
from analyst_agent.monitor.__main__ import assess
from analyst_agent.monitor.policy import BREACH, Policy, instant, stamp


class FixtureSource:
    """Index authoritative events once, including events replayed after a restart."""
    def __init__(self, epoch):
        self.epoch = instant(epoch)
        self.position = 0
        self.by_node = defaultdict(dict)
        self.entries = defaultdict(list)

    def ingest(self, events):
        for event in events[self.position:]:
            ref = sha256(event.order_id.encode()).hexdigest()
            key = (event.name, event.source)
            if ref not in self.by_node[key]:
                at = stamp(self.epoch + timedelta(minutes=event.t))
                self.by_node[key][ref] = at
                self.entries[key].append(dict(case_ref=ref, started_at=at))
        self.position = len(events)


class FixtureNodeAPIs:
    def __init__(self, source, version, policy, now):
        self.source, self.now = source, now
        self.start_api = policy.start_node_api
        states = version['index']
        self.start_key = (policy.start, states[policy.start]['source']['name'])
        self.nodes = {api: (node, states[node]['source']['name'])
                      for node, api in {**policy.probes, **policy.closed_probes}.items()}

    def starts(self, api, cursor):
        if api != self.start_api:
            raise ValueError('Unregistered fixture intake adapter')
        entries = self.source.entries[self.start_key]
        return entries[cursor:], len(entries)

    def read(self, api, ref):
        key = self.nodes[api]
        at = self.source.by_node[key].get(ref)
        return dict(case_ref=ref, node_id=key[0], observed_at=stamp(self.now),
                    state='pending' if at is None else 'reached', reached_at=at)


def sweep(engine):
    versions = [v for v in engine.journey['versions'] if (v.get('analyst_policy') or {}).get('fixture_only')]
    if not versions:
        return
    source = engine.monitor_source
    source.ingest(engine.world.events)
    now = source.epoch + timedelta(minutes=engine.now)
    with closing(store.connect(engine.dir / 'analyst_cases.sqlite3', 'fixture')) as db:
        for version in versions:
            config = version['analyst_policy']
            policy = Policy(config)
            digest = sha256(json.dumps([config, None], sort_keys=True).encode()).hexdigest()
            store.pin(db, policy, digest)
            api = FixtureNodeAPIs(source, version, policy, now)
            for case in store.scheduled(db, policy, due_at=stamp(now)):
                assess(db, policy, case, api.read, lambda: now, expected_generation=case['generation'])
            if version['id'] != engine.journey['active']:
                continue
            key = (policy.journey, policy.version)
            row = db.execute('SELECT cursor FROM intake_cursor WHERE journey=? AND version=?', key).fetchone()
            cursor = int(row[0]) if row else 0
            cases, after = api.starts(policy.start_node_api, cursor)
            for case in cases:
                if not store.read_run(db, policy.journey, case['case_ref']):
                    assess(db, policy, case, api.read, lambda: now, expected_generation=0)
            if after != cursor:
                with db:
                    db.execute('INSERT OR REPLACE INTO intake_cursor VALUES(?,?,?)', (*key, str(after)))

def breached_transitions(engine, version):
    """Return current per-case node breaches for fixture actions the manager enabled."""
    policy = version.get('analyst_policy') or {}
    path = engine.dir / 'analyst_cases.sqlite3'
    if not policy.get('fixture_only') or not path.exists():
        return set()
    eligible = [run for run in engine.attention_runs()
                if version['index'][run['state']].get('recovery_automation') == 'ai_agent']
    if not eligible:
        return set()

    now = engine.monitor_source.epoch + timedelta(minutes=engine.now)
    breached = set()
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        for run in eligible:
            ref = sha256(run['id'].encode()).hexdigest()
            record = store.read_run(db, policy['journey_name'], ref)
            if not record or record['version'] != version['id']:
                continue
            assessment = json.loads(record['latest'])
            age = (now - instant(assessment['checked_at'])).total_seconds()
            if assessment['classification'] != BREACH or not 0 <= age <= policy['max_evidence_age_s']:
                continue
            breached.update((run['id'], edge['from_node'], edge['to_node'])
                            for edge in assessment['deadlines']
                            if edge['kind'] == 'node' and edge['label'] == BREACH
                            and edge['from_node'] == run['state'])
    return breached
