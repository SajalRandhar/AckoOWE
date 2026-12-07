---
name: source-discovery
version: 2.0.0
title: Source Discovery
role: agent
hld_box: Source discovery
maintainers:
  - Vijeta (read-only MCP connectors)
  - Parth
description: From a Brief (or a journey draft's states), find and rank the production systems of record that prove each journey state — BigQuery metadata, Segment frontend events, code — reusing the Source Atlas first, and plan cost-safe, partition-pruned, PII-free proof queries. Use before mapping a journey or when a state lacks a proof source.
autonomy: read-only
tools:
  - context.read
  - atlas.read
  - warehouse.metadata
  - warehouse.aggregate
  - warehouse.usage
  - events.catalog
  - git.read
  - sourcemap.write
  - reporter.ask
outputs:
  - per-state source bindings ranked by trust and freshness (case source map + Atlas entries)
  - gaps (states with no proof) and questions for the reporter
  - query plans (SQL with mandatory partition predicate, narrow columns, byte cap)
  - hand-off for the Journey Mapping Agent
  - decision record
abstains_when:
  - No source in the Atlas, knowledge pack or warehouse proves the state (recorded as a gap)
  - A table's partition column is unknown (metadata must be read first)
  - BigQuery access is unavailable (runs on labelled demo fixtures instead, never invents live results)
guardrails:
  - Read-only. SQL comes only from fixed templates; identifiers are validated and user text is passed as query parameters.
  - Metadata first. Region-level INFORMATION_SCHEMA is allowed only for TABLES/COLUMNS name search (~10 MB) and one capped JOBS usage query per case; never TABLE_STORAGE or other region-wide scans.
  - Every data-scanning query is dry-run first and capped (5 GB per query, 40 GB per case); profiles and freshness checks filter on the partition column.
  - PII is never sampled (names, phone incl. hashed, PAN, Aadhaar, DOB, VPA, IP, address, free-form blobs).
  - The Source Atlas is consulted before any query; fresh entries are reused, stale ones re-verified with history kept.
  - Mongo access only through owe/connectors/sureos_mongo.py (read-only, allow-listed stages, cached context).
---

# Source Discovery

**v2 (live).** Runs from **Ask OWE**: a Brief (skill `brief`) hands its journey states and search terms to
this skill, which investigates with the tools above and streams every step to the case trace. Code lives in
[`owe/discovery/`](../../discovery/). The v1 knowledge-pack path below still runs inside
`Engine.discover` and is seeded into the Source Atlas.

Tool grants map to discovery tools: `atlas.read` (atlas_search) · `warehouse.metadata` (find tables/columns,
describe) · `warehouse.aggregate` (profile, freshness) · `warehouse.usage` (readers/queries) ·
`events.catalog` (Segment-in-BigQuery, Amplitude, Segment plans; volumes) · `git.read` (code search/read) ·
`sourcemap.write` (record source/gap; also writes the Atlas) · `reporter.ask` (non-blocking question).

`GBQ → source → GitHub, plus sample cases` from the HLD.

## Knowledge pack

[`owe/context/sources.json`](../../context/sources.json) holds what OWE has learned about each source:
table, grain, partition column, keys, status vocabularies, freshness, trust, PII rules, and the OWE states
each source can prove. It was built on 2026-12-05 from metadata and aggregate-only queries.
SureOS Mongo context is cached separately in `.owe/context/sureos.json` after the first `explore`.

## Procedure

1. For each journey state, list candidate sources whose `owe_states` include it; rank by `trust`
   (system of record > event log > provider events > candidate) then by freshness.
2. Plan proof queries with `plan_query()`:
   * partition predicate `>= @window_start` on the declared partition column (safe lower bound, because the
     partition columns are load/update times ≥ event time);
   * only the columns named in the plan; free-text and PII columns are rejected;
   * `maximum_bytes_billed` (default 5 GB) and a dry-run before execution.
3. Report gaps: states with no proving source, sources with lag that requires a freshness watermark,
   and identity joins that are unverified (e.g. SES events ↔ SureOS have no shared id).

## Domains covered

Motor purchase (PayIn, policy, comms), motor claims (Firefly stages, workflow tasks, payouts), and
Health / Life / Travel via SureOS Mongo (most trusted operational store).
