---
name: brief
version: 1.0.0
title: Brief (Ask OWE)
role: agent
hld_box: Source discovery
maintainers:
  - Parth
  - Vijeta
description: Turn a person's plain-words problem ("customers paid but didn't get the policy") into a precise, structured Brief — journey, stuck step, impact, what was said vs inferred, hypotheses, the journey states that need production proof, and search terms — and hand it to Source Discovery automatically.
autonomy: read-only
tools:
  - model.complete
outputs:
  - problem card (title, statement, LOB, journey, stuck step, impact, said, inferred, hypotheses)
  - ordered journey states to prove, with evidence hints
  - search terms for tables, columns, events and code
  - at most three questions for the reporter
  - decision record
abstains_when:
  - The message describes no customer journey or outcome (asks the reporter instead)
guardrails:
  - Never asks for or stores customer personal data; identifiers in the message are not looked up.
  - Keeps the reporter's words (said) separate from inferences.
  - Without a model gateway, falls back to keyword rules and labels the Brief rule-based.
---

# Brief

The intake of the HLD's first box. The person who sees the problem writes in their own words in **Ask OWE**;
the Brief is what every later module works from, so it is precise and neutral. Discovery starts as soon as
the Brief exists; open questions are answered alongside the running investigation.

Implementation: [`owe/discovery/intake.py`](../../discovery/intake.py) (model path through Bifrost with a forced
`capture_problem` tool call; rule-based fallback). `agent.py` exposes the deterministic path for evals.
