import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SPEC = importlib.util.spec_from_file_location("risk_handoff", Path(__file__).parents[1] / "scripts" / "risk_handoff.py")
risk = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(risk)


def fixture():
    return {
        "schema_version": "1.0", "run_id": "run_test", "journey": "example", "mode": "monitoring",
        "as_of": "2026-01-01T12:00:00Z", "input_ref": "risk_input.json", "history_source_ref": "history.json",
        "policy": {"approved": True, "approval_ref": "policy-1", "activated": True, "activation_ref": "activation-1", "journey_version": "v1", "escalation_nodes": ["inspection"],
                   "forecast": {"approved": True, "approval_ref": "forecast-1", "validated": True, "validation_ref": "validation-1", "feature_policy_ref": "features-1", "risk_threshold": 0.5, "min_comparable": 2, "min_at_risk_at_horizon": 1},
                   "recheck": {"approved": True, "approval_ref": "cadence-1", "interval_s": 300},
                   "probe": {"approved": True, "approval_ref": "probe-1", "side_effect_verified": True, "probe_id": "read-inspection"}},
        "cases": [{"case_ref": "a" * 64, "journey_version": "v1", "node": "inspection", "obligation": "promise", "history_key": "branch-path-1", "history_ref": "history.json", "evidence_refs": ["evidence.json"], "evidence_fresh": True, "completion_verified": False, "breach_verified": False, "breach_rule_ref": None,
                   "deadline": {"approved": True, "approval_ref": "sla-1", "anchor_ref": "anchor-evidence", "anchor_at": "2026-01-01T11:00:00Z", "duration_s": 7200}, "owner_recommended": "unresolved", "next_check": "Review"}],
        "history": [
            {"case_ref": "b" * 64, "journey_version": "v1", "node": "inspection", "obligation": "promise", "history_key": "branch-path-1", "landmark_at": "2025-12-31T00:00:00Z", "duration_s": 7200, "outcome": "completed"},
            {"case_ref": "c" * 64, "journey_version": "v1", "node": "inspection", "obligation": "promise", "history_key": "branch-path-1", "landmark_at": "2025-12-31T00:00:00Z", "duration_s": 8000, "outcome": "censored"},
        ],
    }


class RiskHandoffTests(unittest.TestCase):
    def test_at_risk_and_recheck(self):
        result = risk.build(fixture())
        handoff = result["supervisor_handoff.json"]["handoffs"]
        self.assertEqual(handoff[0]["risk_status"], "at_risk")
        self.assertEqual(handoff[0]["forecast"]["completion_before_deadline_probability"], 0)
        self.assertEqual(result["state_machine_recheck_plan.json"]["rechecks"][0]["next_check_at"], "2026-01-01T12:05:00Z")

    def test_good_progress_is_not_flagged(self):
        data = fixture()
        data["history"][0]["duration_s"] = 100
        data["policy"]["forecast"]["risk_threshold"] = 0.75
        result = risk.build(data)
        self.assertEqual(result["risk_evaluations.json"]["evaluations"][0]["risk_status"], "not_flagged")
        self.assertEqual(result["supervisor_handoff.json"]["handoffs"], [])
        self.assertEqual(len(result["state_machine_recheck_plan.json"]["rechecks"]), 1)

    def test_unavailable_and_censored_support(self):
        data = fixture()
        data["history"][1]["duration_s"] = 10
        data["history"][0]["duration_s"] = 20
        result = risk.build(data)
        self.assertEqual(result["forecast_review.json"]["reviews"][0]["reason"], "insufficient_comparable_evidence_or_horizon_support")
        self.assertIsNone(result["risk_evaluations.json"]["evaluations"][0]["forecast"]["completion_before_deadline_probability"])

    def test_breach_only_when_verified_and_selected(self):
        data = fixture()
        case = data["cases"][0]
        case["deadline"]["duration_s"] = 3600
        self.assertEqual(risk.build(data)["forecast_review.json"]["reviews"][0]["reason"], "elapsed_deadline_breach_rule_unverified")
        case.update(breach_verified=True, breach_rule_ref="mapped-rule")
        self.assertEqual(risk.build(data)["supervisor_handoff.json"]["handoffs"][0]["risk_status"], "breached")
        data["policy"]["escalation_nodes"] = []
        result = risk.build(data)
        self.assertEqual(result["supervisor_handoff.json"]["handoffs"], [])
        self.assertEqual(result["forecast_review.json"]["reviews"][0]["reason"], "breach_outside_selected_node")

    def test_no_schedule_or_forecast_without_approvals(self):
        data = fixture()
        data["policy"]["forecast"]["approved"] = False
        data["policy"]["probe"]["side_effect_verified"] = False
        result = risk.build(data)
        self.assertEqual(result["forecast_review.json"]["reviews"][0]["reason"], "forecast_policy_unapproved_or_unvalidated")
        self.assertIsNone(result["state_machine_recheck_plan.json"]["rechecks"][0]["next_check_at"])
        data["mode"] = "retrospective"
        data["policy"]["probe"]["side_effect_verified"] = True
        self.assertIsNone(risk.build(data)["state_machine_recheck_plan.json"]["rechecks"][0]["next_check_at"])

    def test_competing_outcome_and_censoring(self):
        rows = [{"duration_s": 1, "outcome": "competing"}, {"duration_s": 2, "outcome": "completed"}, {"duration_s": 3, "outcome": "censored"}]
        self.assertAlmostEqual(risk.incidence(rows, 2), 1 / 3)

    def test_excludes_self_and_rejects_duplicate_history(self):
        data = fixture()
        data["history"][0]["case_ref"] = data["cases"][0]["case_ref"]
        self.assertEqual(risk.build(data)["forecast_review.json"]["reviews"][0]["reason"], "insufficient_comparable_evidence_or_horizon_support")
        data = fixture()
        data["history"].append(copy.deepcopy(data["history"][0]))
        with self.assertRaises(ValueError):
            risk.build(data)

    def test_bad_probe_is_never_scheduled(self):
        data = fixture()
        data["policy"]["probe"]["probe_id"] = "/verify"
        check = risk.build(data)["state_machine_recheck_plan.json"]["rechecks"][0]
        self.assertIsNone(check["probe_id"])
        self.assertIsNone(check["next_check_at"])

    def test_validator_integration_and_tamper_rejection(self):
        root = Path(__file__).resolve().parents[3]
        analyst_validator = root / "analyst_agent/skill/scripts/validate_outputs.py"
        supervisor_validator = root / "supervisor_agent/skill/scripts/validate_outputs.py"
        with tempfile.TemporaryDirectory() as temp:
            workspace = Path(temp)
            (workspace / "example_Journey.md").write_text("example")
            run = workspace / "analyst_agent/runs/run_test"
            run.mkdir(parents=True)
            data = fixture()
            finding = {"case_ref": "a" * 64, "journey_key": "id", "version_channel": "v1", "mode": "monitoring", "promise_class": "open", "class_basis": "evidence", "last_evidenced_state": "inspection", "last_evidence_tier": "verified", "applicable_next_transition": "inspection -> end", "blocked_transition": "inspection -> end", "stuck_matrix_row": "review", "deadline_status": "within_deadline", "deadline_detail": None, "evidence": [{"source_file": "evidence.json", "case_hash": "a" * 64, "observed_at": data["as_of"]}], "evidence_needed": [], "owner_recommended": "unresolved", "owner_basis": "unknown", "next_check": "Review", "uncertainties": [], "escalation_reason": None, "supervision_handoff": {"ready": True, "blocked_by": []}}
            classes = {k: 0 for k in ("met_fulfilment", "met_compensation_provisional", "open", "at_risk", "breach", "no_capture_attempts_failed", "no_capture_open_abandoned", "money_moved_without_recorded_capture", "evidence_insufficient")}
            classes["open"] = 1
            def write(path, doc):
                path.write_text(json.dumps(doc), encoding="utf-8")
            write(run / "case_findings.json", {"schema_version": "1.0", "run_id": "run_test", "journey": "example", "mode": "monitoring", "findings": [finding]})
            write(run / "promise_rollup.json", {"classes": classes, "scoped_journeys": 1, "reconciliation": {"sum_matches_scoped": True}})
            write(run / "run_manifest.json", {"schema_version": "1.0", "mode": "monitoring", "salt_used": False, "validator": {"status": "pass"}, "outputs": list(risk.FILES)})
            write(run / "risk_input.json", data)
            for name, doc in risk.build(data).items():
                write(run / name, doc)
            write(run / "evidence.json", {})
            write(run / "history.json", {})
            (run / "analysis_queries.sql").write_text("-- none")
            (run / "analysis_summary.md").write_text("\n".join(["## Run overview", "## Promise rollup", "## Top blocked transitions", "## Unresolved owners", "## Evidence and limitations", "## Config gaps", "## Handoff notes"]))
            (run / "overdue_queue.csv").write_text("case_ref,promise_class,last_evidenced_state,blocked_transition,deadline_status,owner_recommended,next_check,evidence_refs\n")
            check = subprocess.run([sys.executable, str(analyst_validator), str(run)], capture_output=True, text=True)
            self.assertEqual(check.returncode, 0, check.stdout)
            supervision = workspace / "supervisor_agent/runs/run_test_s"
            supervision.mkdir(parents=True)
            write(supervision / "run_manifest.json", {"schema_version": "1.0", "mode": "draft_only", "source_analyst_run": "run_test", "validator": {"status": "pass"}, "handoff_policy": "risk_checkpoint_v1", "outputs": []})
            write(supervision / "task_ledger.json", {"schema_version": "1.0", "mode": "draft_only", "source_analyst_run": "run_test", "tasks": []})
            write(supervision / "recheck_log.json", {"rechecks": []})
            write(supervision / "escalations.json", {"escalations": []})
            (supervision / "assignment_queue.csv").write_text("task_id,case_ref,status,assignee_type,assignee,owner_queue,recovery_sla_s,customer_deadline,escalated\n")
            (supervision / "supervision_summary.md").write_text("\n".join(["## Run overview", "## Task status", "## SLA health", "## Rechecks and resolutions", "## Escalations", "## Config gaps", "## Handoff notes"]))
            check = subprocess.run([sys.executable, str(supervisor_validator), str(supervision)], capture_output=True, text=True)
            self.assertNotEqual(check.returncode, 0)
            self.assertIn("has no task", check.stdout)
            task = {"task_id": "task_1", "case_ref": "a" * 64, "journey": "example", "source_run": "run_test", "status": "draft_unassigned", "title": "review", "description": "evidence; review", "assignee_type": "human_specialist", "assignee": "unassigned_pending_jm", "owner_queue": "unresolved", "recovery_sla": None, "customer_deadline": None, "evidence_refs": ["evidence.json"], "prohibited_actions": ["financial", "issuance", "callback", "customer"], "assignment_history": [], "resolution": None, "escalation_ref": None}
            write(supervision / "task_ledger.json", {"schema_version": "1.0", "mode": "draft_only", "source_analyst_run": "run_test", "tasks": [task]})
            with (supervision / "assignment_queue.csv").open("a") as fh:
                fh.write("task_1," + "a" * 64 + ",draft_unassigned,human_specialist,unassigned_pending_jm,unresolved,,,false\n")
            check = subprocess.run([sys.executable, str(supervisor_validator), str(supervision)], capture_output=True, text=True)
            self.assertEqual(check.returncode, 0, check.stdout)
            handoff = json.loads((run / "supervisor_handoff.json").read_text())
            handoff["handoffs"] = []
            write(run / "supervisor_handoff.json", handoff)
            check = subprocess.run([sys.executable, str(analyst_validator), str(run)], capture_output=True, text=True)
            self.assertNotEqual(check.returncode, 0)
            self.assertIn("differs from reproducible evaluation", check.stdout)


if __name__ == "__main__":
    unittest.main()
