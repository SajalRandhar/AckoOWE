# Journey Mapping Agent

Version 2.0.0 is the built-in, read-only agent for the active `owe/` demo. `SKILL.md` defines its reasoning
rules, `manifest.yaml` its allowed tools and typed contracts, and `agent.py` its deterministic Git/event steps.
The current source is a synthetic fixture repository and six-hour synthetic event sample; production BigQuery
timings, deployed ACKO paths and customer SLAs are not claimed. The output is a draft with code, timing,
ownership and lineage evidence. The engine owns node approvals and journey approval; the Publisher owns activation.
Casebook handoffs without a matching deployed source become inactive candidate drafts, and saving them creates
distinct versioned Journeybook records in the shared SQLite artifact store.

Run `python3 -m unittest tests.test_owe_platform tests.test_journey_approval -v` from the repository root.
Missing code or unsafe identity/source evidence must produce a gap rather than a confident customer outcome.
The skill runtime enforces registered tool grants; instructions alone never grant an operation.
