---
name: code-fix
version: 1.0.0
title: Code-Fix Agent
role: agent
hld_box: Doer Agent (engineering action)
description: Turn a code-defect problem into a reviewed-ready branch by learning the fix from Git history, cloning a regression test from the repo's own tests, and proving fail-before / pass-after. Use when the Analyst classifies a problem as code_defect with confidence ≥ 0.7.
maintainers:
  - Full team (proposed)
autonomy: branch-only (merge and deploy belong to the release skill after human approval)
tools:
  - problems.read
  - fixes.read
  - orders.read
  - git.read
  - git.worktree
  - files.write
  - tests.run
  - git.commit
outputs:
  - fix proposal (branch, commit, diff, introducing commit, learned change, test evidence, confidence)
  - decision record
abstains_when:
  - The problem has no code-level root cause
  - The failing line has no constant or removed call to learn from
  - No commit in history explains the change
  - No existing test exercises the function
  - The patched code fails the suite
guardrails:
  - Writes only inside an isolated worktree on an owe/* branch.
  - Never merges, pushes to main or deploys.
  - Minimal inverse of the introducing hunk only; never a full revert of unrelated work.
---

# Code-Fix Agent

## Learn

* **Dead end** (handler reaches a state and stops): the missing symbol is the topic the sibling handler publishes.
  `git log -S <topic> -- <file>` lists commits that changed its count. The introducing commit is the one whose
  version of the function had the line before and not after. Learned change: re-insert that line after the same anchor.
* **Error** (log line with file:line): the symbol is the constant on the failing line. `git log -G <symbol>` finds commits that touched it; the introducing commit
  changed that line to today's value. Learned change: restore the previous value, checked against observed production values.

## Prove

1. Clone the nearest existing test for the function (for a dead end, the sibling's test that asserts the symbol).
2. Parametrise it with the production segment (e.g. `payment_method='upi_intent'`, worst observed render time).
3. In a worktree on `owe/fix-<problem>`: add the test → run → **must fail** (bug reproduced);
   apply the patch → run → **all must pass**. Commit with `OWE-Problem` and `Learned-from` trailers.

## Hand-off

Status `ready_for_review`. An engineer approves in OWE; the **release** skill merges and deploys; the **analyst**
verifies on a post-deploy cohort.
