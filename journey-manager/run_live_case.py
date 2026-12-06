"""Trace one recent motor case through the local MCP and save page evidence."""
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


PAGE = Path(__file__).resolve().parent
ROOT = PAGE.parent
SOURCE = (
    "https://github.com/ackotech/proposal_builder/blob/"
    "8f0d741c774fa02010765399ee150ef6a43addad/specs/api-contracts.md"
)


def case_query(proposal_only, saved_case=None):
    replay, _, _ = (ROOT / "promise_outcomes.sql").read_text().rpartition("\nSELECT\n")
    # Keep the reviewed joins and partition filters, replacing the fixed cohort
    # with a recent window. Project only the facts displayed in the local page.
    start = replay.index("  settings AS (")
    end = replay.index("  -- The proposal timeline", start)
    settings = """  settings AS (
    SELECT TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 2 DAY) AS cohort_start,
      CURRENT_TIMESTAMP() AS cohort_end,
      CURRENT_TIMESTAMP() AS observation_end,
      48 AS illustrative_sla_hours
  ),
"""
    if saved_case:
        # Reuse the original creation cohort and select by both saved timestamps.
        cutoff = datetime.fromisoformat(saved_case["observed_at"]).astimezone(timezone.utc)
        initiated = datetime.fromisoformat(saved_case["initiated_at"]).astimezone(timezone.utc)
        captured = datetime.fromisoformat(saved_case["payin_success_at"]).astimezone(timezone.utc)
        settings = f"""  settings AS (
    SELECT TIMESTAMP('{(cutoff - timedelta(days=2)).isoformat()}') AS cohort_start,
      TIMESTAMP('{cutoff.isoformat()}') AS cohort_end,
      CURRENT_TIMESTAMP() AS observation_end,
      48 AS illustrative_sla_hours
  ),
"""
    replay = replay[:start] + settings + replay[end:]
    if proposal_only:
        start = replay.index("  policy_ledger AS (")
        end = replay.index("  journey_evidence AS (", start)
        replay = replay[:start] + """  policy_ledger AS (
    SELECT policy_number, CAST(NULL AS TIMESTAMP) AS first_policy_record_at
    FROM UNNEST(ARRAY<STRING>[]) AS policy_number
  ),
""" + replay[end:]
    if saved_case:
        replay = replay.replace(
            "      ledger.first_policy_record_at AS motor_policy_corroborated_at,",
            "      proposal.policy_number IS NOT NULL AS policy_number_available,\n"
            "      ledger.first_policy_record_at AS motor_policy_corroborated_at,",
        )
        return replay + f"""
SELECT observation_end AS observed_at, proposal_status_observed_by_cutoff AS proposal_status,
  proposal_issue_proof_at, policy_number_available, motor_policy_corroborated_at,
  refund_record_count
FROM promise_instances
WHERE initiated_at = TIMESTAMP('{initiated.isoformat()}')
  AND payin_success_at = TIMESTAMP('{captured.isoformat()}')
LIMIT 2
"""
    return replay + """
SELECT observation_end AS observed_at, initiated_at, payin_success_at,
  payment_done_at, proposal_status_observed_by_cutoff AS proposal_status,
  COALESCE(payment_done_at IS NOT NULL OR proposal_status_observed_by_cutoff = 'payment_done', FALSE)
    AS proposal_payment_done_observed,
  policy_ready_at, refund_record_count
FROM promise_instances
WHERE payin_success_at IS NOT NULL
  AND proposal_issue_proof_at IS NULL
  AND motor_policy_corroborated_at IS NULL
  AND COALESCE(refund_record_count, 0) = 0
ORDER BY proposal_payment_done_observed DESC, payin_success_at, proposal_ekey
LIMIT 1
"""


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proposal-only", action="store_true",
                        help="Mark policy ledger verification unavailable.")
    parser.add_argument("--recheck-saved", action="store_true",
                        help="Check the ledger for the case currently on the page.")
    options = parser.parse_args()
    if options.recheck_saved and options.proposal_only:
        parser.error("--recheck-saved requires the policy ledger")
    output = PAGE / "live-case.local.json"
    saved = json.loads(output.read_text()) if options.recheck_saved else None
    if saved is not None and not saved.get("case"):
        parser.error("The page has no saved case to recheck")
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "acko_owe_mcp"],
        cwd=str(ROOT / "mcp-server"),
        env={**os.environ, "MCP_TRANSPORT": "stdio"},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool("bq_query", {
                "sql": case_query(options.proposal_only, saved["case"] if saved else None),
                "max_rows": 2 if saved else 1,
            })
            if getattr(result, "is_error", getattr(result, "isError", False)):
                raise RuntimeError(result.content[0].text)
            payload = json.loads(result.content[0].text)

    if saved is not None and len(payload["rows"]) != 1:
        raise SystemExit(f'Expected one saved case, got {len(payload["rows"])}. Job {payload["job_id"]}')
    evidence = {
        "case": next(iter(payload["rows"]), None),
        "console_url": payload["console_url"],
        "job_id": payload["job_id"],
        "github_source": SOURCE,
        "policy_ledger_checked": not options.proposal_only,
    }
    if saved is not None:
        saved.pop("ledger_access_attempt", None)
        saved["ledger_check"] = {
            **payload["rows"][0],
            "console_url": payload["console_url"],
            "job_id": payload["job_id"],
        }
        evidence = saved
    temporary = output.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(evidence, indent=2) + "\n")
    temporary.replace(output)
    print(f'BigQuery job {payload["job_id"]} · {len(payload["rows"])} matching case(s)')


if __name__ == "__main__":
    asyncio.run(main())
