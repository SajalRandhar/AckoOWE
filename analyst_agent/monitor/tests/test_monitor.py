import copy
import json
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest

from analyst_agent.monitor import store
from analyst_agent.monitor.__main__ import assess
from analyst_agent.monitor.policy import BREACH, RISK, TRACK, Policy, instant, stamp
from analyst_agent.monitor.probes import NodeAPIs

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((EXAMPLES / "policy.json").read_text())
        self.policy = Policy(self.config)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / "cases.sqlite")
        self.db = store.connect(self.path, "fixture")
        self.addCleanup(self.db.close)
        self.start = instant("2026-12-01T12:00:00Z")
        self.ref = "a" * 64
        self.reached = {}
        self.stale = False

    def assess_at(self, elapsed):
        now = self.start + timedelta(seconds=elapsed)
        def probe(key, ref):
            node = {"issue_status": "issued", "capture_status": "captured"}[key]
            t = self.reached.get(node)
            observed = self.start if self.stale else now
            return dict(case_ref=ref, node_id=node, observed_at=stamp(observed),
                        state="reached" if t is not None else "pending",
                        reached_at=stamp(self.start + timedelta(seconds=t)) if t is not None else None)
        return assess(self.db, self.policy, dict(case_ref=self.ref, started_at=stamp(self.start)),
                      probe, lambda: now)

    def test_boundaries_delivery_and_restart(self):
        early = self.assess_at(89)
        self.assertEqual(early["classification"], TRACK)
        self.assertEqual(early["next_check_at"], stamp(self.start + timedelta(seconds=90)))
        self.assertEqual(list(store.inbox(self.db)), [])
        risk = self.assess_at(90)
        self.assertEqual(risk["classification"], RISK)
        store.acknowledge(self.db, risk["case_id"], risk["revision"])
        self.assess_at(91)
        self.assertEqual(list(store.inbox(self.db)), [])
        overdue = self.assess_at(120)
        self.assertEqual(overdue["classification"], BREACH)
        self.assertEqual(overdue["case_id"], risk["case_id"])
        self.assertEqual(overdue["next_check_at"], stamp(self.start + timedelta(seconds=165)))
        with self.assertRaises(ValueError):
            store.acknowledge(self.db, risk["case_id"], risk["revision"])
        other = store.connect(self.path, "fixture")
        try:
            self.assertEqual([x["case_id"] for x in store.inbox(other)], [risk["case_id"]])
        finally:
            other.close()

    def test_progress_withdraws_pending_then_terminal(self):
        self.assess_at(121)
        self.reached["captured"] = 121
        updated = self.assess_at(125)
        self.assertEqual(updated["classification"], TRACK)
        self.assertIn("captured", updated["completed_late_rules"])
        self.assertEqual(list(store.inbox(self.db)), [])
        self.reached["issued"] = 602
        closed = self.assess_at(605)
        self.assertEqual(closed["state"], "fulfilled_late")
        self.assertIn("customer", closed["completed_late_rules"])
        self.assertIsNone(closed["next_check_at"])

    def test_span_can_trigger_independently(self):
        self.config["node_info"][1]["approved_sla_s"] = 550
        self.policy = Policy(self.config)
        self.reached["captured"] = 10
        result = self.assess_at(420)
        self.assertEqual(result["deadlines"][0]["rule_id"], "issuance_escalation")
        self.assertEqual(result["deadlines"][0]["owner"], "Doer + Human Ticket")
        self.assertEqual(result["classification"], BREACH)

    def test_stale_evidence_holds_delivery(self):
        first = self.assess_at(125)
        self.stale = True
        gap = self.assess_at(127)
        self.assertEqual(gap["state"], "evidence_gap")
        self.assertEqual(gap["next_check_at"], stamp(self.start + timedelta(seconds=157)))
        self.assertEqual(list(store.inbox(self.db)), [])
        self.stale = False
        resumed = self.assess_at(157)
        self.assertEqual(resumed["case_id"], first["case_id"])

    def test_approval_pin_and_probe_boundary(self):
        other = copy.deepcopy(self.config)
        other["activate"] = False
        with self.assertRaises(ValueError):
            Policy(other)
        store.pin(self.db, self.policy, "original")
        with self.assertRaises(ValueError):
            store.pin(self.db, self.policy, "edited")
        with self.assertRaises(ValueError):
            NodeAPIs(self.policy, {"capture_status": {
                "url": "https://example.invalid/status", "method": "GET",
                "side_effect_free_verified": False}})
        self.assess_at(120)
        self.config["version"] = "new"
        self.policy = Policy(self.config)
        with self.assertRaises(ValueError):
            self.assess_at(125)
