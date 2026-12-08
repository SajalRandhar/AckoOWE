import copy
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import Mock, patch
import json
from datetime import timedelta
from pathlib import Path
import tempfile
import unittest

from analyst_agent.monitor import store
from analyst_agent.monitor.__main__ import assess, watch
from analyst_agent.monitor.policy import BREACH, RISK, TRACK, Policy, instant, stamp
from analyst_agent.monitor.probes import NodeAPIs, ProbeError, check_probe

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
        self.assertEqual(early["next_check_at"], stamp(self.start + timedelta(seconds=360)))
        self.assertEqual(list(store.inbox(self.db)), [])
        risk = self.assess_at(90)
        self.assertEqual(risk["classification"], RISK)
        store.acknowledge(self.db, risk["case_id"], risk["revision"])
        self.assess_at(91)
        self.assertEqual(list(store.inbox(self.db)), [])
        overdue = self.assess_at(120)
        self.assertEqual(overdue["classification"], BREACH)
        self.assertEqual(overdue["case_id"], risk["case_id"])
        self.assertEqual(overdue["next_check_at"], stamp(self.start + timedelta(seconds=360)))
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
        self.assertEqual(gap["next_check_at"], stamp(self.start + timedelta(seconds=360)))
        self.assertEqual(list(store.inbox(self.db)), [])
        self.stale = False
        resumed = self.assess_at(157)
        self.assertEqual(resumed["case_id"], first["case_id"])

    def test_check_probe_makes_one_read_and_only_reports_correlated_evidence(self):
        instance = dict(case_ref=self.ref, started_at=stamp(self.start))
        binding = {"issue_status": {"url": "https://adapter.example.invalid/status",
                                    "method": "GET", "side_effect_free_verified": True}}
        now = self.start + timedelta(seconds=20)
        response = dict(case_ref=self.ref, node_id="issued", observed_at=stamp(now),
                        state="pending", reached_at=None)
        opener = Mock()
        opener.open.return_value.__enter__ = Mock(return_value=opener.open.return_value)
        opener.open.return_value.__exit__ = Mock(return_value=False)
        opener.open.return_value.read.return_value = json.dumps(response).encode()
        with patch("analyst_agent.monitor.probes.build_opener", return_value=opener):
            result = check_probe(self.policy, binding, "issued", instance, lambda: now)
            opener.open.assert_called_once()
            self.assertEqual(opener.open.call_args.args[0].get_method(), "GET")
            self.assertIn("--retry 0", result["curl"])
            self.assertNotIn(self.ref, result["curl"])
            opener.reset_mock()
            opener.open.return_value.read.return_value = json.dumps({**response, "node_id": "other"}).encode()
            with self.assertRaises(ProbeError):
                check_probe(self.policy, binding, "issued", instance, lambda: now)
            opener.open.assert_called_once()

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


    def test_timer_and_recovery_lookup_use_distinct_nodes(self):
        result = self.assess_at(120)
        packet, = store.inbox(self.db)
        self.assertEqual(packet["node_id"], "captured")
        self.assertEqual(packet["trigger_rule_id"], "captured")
        self.assertEqual(result["next_check"]["escalation_node_id"], "issuance_escalation")
        self.assertEqual(result["next_check"]["node_id"], "issued")
        for rule in packet["deadlines"]:
            self.assertEqual("next_deadline_s" in rule, rule["kind"] == "escalation")

    def test_scheduler_uses_only_current_history_including_legacy_timers(self):
        self.assess_at(90)
        self.assess_at(420)
        self.db.execute("UPDATE runs SET next_check_at=NULL")
        self.assertFalse(store.scheduled(self.db, self.policy,
                                        due_at=stamp(self.start + timedelta(seconds=500))))
        self.assertEqual(store.scheduled(self.db, self.policy)["wake_at"],
                         stamp(self.start + timedelta(seconds=540)))
        self.db.execute("UPDATE history SET result=json_remove(result,'$.next_check') WHERE generation=2")
        rows = store.scheduled(self.db, self.policy, due_at=stamp(self.start + timedelta(seconds=421)))
        self.assertEqual([r["generation"] for r in rows], [2])

    def test_worker_follows_one_instance_to_goal_without_manual_rechecks(self):
        now = self.start
        # Isolate escalation classification while testing the timer loop.
        self.config["node_info"][0]["approved_sla_s"] = 900
        self.policy = Policy(self.config)
        manifest = Path(self.temp.name) / "intake.json"
        manifest.write_text("[]")
        def clock():
            return now
        def probe(key, ref):
            node = self.policy.goal if key == "issue_status" else "captured"
            reached = node == "issued" and (now-self.start).total_seconds() >= 540
            return dict(case_ref=ref, node_id=node, state="reached" if reached else "pending",
                        observed_at=stamp(now), reached_at=stamp(now) if reached else None)
        def sleep(delay):
            nonlocal now
            self.assertGreater(delay, 0)
            if manifest.stat().st_size == 2:
                manifest.write_text(json.dumps([dict(case_ref=self.ref, started_at=stamp(self.start))]))
            elif now >= self.start + timedelta(seconds=540):
                raise KeyboardInterrupt()
            now += timedelta(seconds=delay)
        with patch("analyst_agent.monitor.__main__.time.sleep", side_effect=sleep), redirect_stdout(StringIO()):
            with self.assertRaises(KeyboardInterrupt):
                watch(self.db, self.policy, probe, clock, manifest, 10)
        history = [json.loads(r[0]) for r in self.db.execute("SELECT result FROM history ORDER BY generation")]
        self.assertEqual([r["classification"] for r in history], [TRACK, RISK, BREACH, None])
        self.assertEqual([r["checked_at"] for r in history],
                         [stamp(self.start + timedelta(seconds=t)) for t in (10,360,420,540)])
        self.assertEqual(history[1]["case_id"], history[2]["case_id"])
        self.assertEqual(history[2]["node_id"], "issued")
        self.assertEqual(history[-1]["state"], "fulfilled")
        self.assertIsNone(store.scheduled(self.db, self.policy))

    def test_schedule_moves_to_next_escalation_when_anchor_reached(self):
        first = dict(self.config["escalation_nodes"][0], id="capture_checkpoint",
                     to_node="captured", approved_sla_s=240, risk_window_s=60)
        second = dict(self.config["escalation_nodes"][0], from_node="captured")
        self.config["escalation_nodes"] = [first, second]
        self.policy = Policy(self.config)
        initial = self.assess_at(0)
        self.assertEqual(initial["next_check"]["escalation_node_id"], "capture_checkpoint")
        self.reached["captured"] = 150
        next_stage = self.assess_at(180)
        self.assertEqual(next_stage["next_check"]["escalation_node_id"], second["id"])
        self.assertEqual(next_stage["next_check_at"], stamp(self.start + timedelta(seconds=510)))

    def test_mapper_api_intake_and_state_rechecks(self):
        from analyst_agent.monitor.__main__ import discover
        self.config["start_node_api"] = "list_starts"
        policy = Policy(self.config)
        ids = ["list_starts", *policy.probes.values()]
        api = NodeAPIs(policy, {k: {"url": "https://example.invalid/" + k, "method": "GET",
                                    "side_effect_free_verified": True} for k in ids})
        now = self.start
        calls = []
        def response(key, query):
            calls.append((key, query))
            if key == "list_starts":
                cases = [] if query.get("cursor") else [dict(case_ref=self.ref, started_at=stamp(self.start))]
                return dict(journey_name=policy.journey, version=policy.version, node_id=policy.start,
                            cases=cases, next_cursor="event-1")
            node = "issued" if key == "issue_status" else "captured"
            return dict(case_ref=query["case_ref"], node_id=node, state="pending", observed_at=stamp(now))
        with patch.object(api, "read", side_effect=response), redirect_stdout(StringIO()):
            discover(self.db, policy, api, lambda: now, api.starts)
            discover(self.db, policy, api, lambda: now, api.starts)
            now = self.start + timedelta(seconds=360)
            item, = store.scheduled(self.db, policy, due_at=stamp(now))
            assess(self.db, policy, item, api, lambda: now)
        self.assertEqual([key for key, _ in calls],
                         ["list_starts", "issue_status", "capture_status", "list_starts",
                          "issue_status", "capture_status"])
        self.assertEqual(calls[3][1]["cursor"], "event-1")
        self.assertEqual(self.db.execute("SELECT count(*) FROM history").fetchone()[0], 2)
