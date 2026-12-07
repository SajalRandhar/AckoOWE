---
name: source-discovery
version: 2.1.0
title: Source Discovery
role: agent
hld_box: Source discovery
maintainers:
  - Vijeta (read-only MCP connectors)
  - Parth
description: From a Brief (or a journey draft's states), bind each journey state to the production sources that prove it — GitHub first. Warehouse tables are mined from the pinned service code with file:line citations before any catalog is touched; only code-linked tables are queried (cost control), and unlinked states are recorded as gaps, never guessed. The Source Atlas is reused first; query plans stay partition-pruned and PII-free.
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
  - per-state code-mined source bindings with file:line@sha citations (case source map + Atlas entries)
  - gaps (states with no code-linked proving source) and questions for the reporter
  - query plans (SQL with mandatory partition predicate, narrow columns, byte cap)
  - hand-off for the Journey Mapping Agent
  - decision record
abstains_when:
  - No code-linked source proves the state (recorded as a gap; the catalog is never scanned to guess one)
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

`GitHub → source → GBQ, plus sample cases` — the HLD flow, flipped code-first in v2.1: code
names the tables, the warehouse proves them, and only code-linked tables are ever billed.

## Knowledge pack

[`owe/context/sources.json`](../../context/sources.json) holds what OWE has learned about each source:
table, grain, partition column, keys, status vocabularies, freshness, trust, PII rules, and the OWE states
each source can prove. It was built on 2026-12-05 from metadata and aggregate-only queries.
SureOS Mongo context is cached separately in `.owe/context/sureos.json` after the first `explore`.

## Procedure

1. **GitHub first**: read the pinned service code (`git.read`) and mine the warehouse tables it
   actually links — state -> `project.dataset.table` mappings (e.g. the read-only status API's
   `STATE_TABLES`) — with `file:line@sha` citations. Only these tables may ever be queried; that
   is the cost control. A state with no code-linked table is a **gap**, never a guess from the
   warehouse catalog.
2. Rank code bindings by the emitting code's authority (system of record first). The knowledge
   pack remains the catalog context for trust, freshness and query planning — a state bound in
   code can be cross-checked against it, but the pack never invents a binding on its own.
3. Plan proof queries with `plan_query()`:
   * partition predicate `>= @window_start` on the declared partition column (safe lower bound, because the
     partition columns are load/update times ≥ event time);
   * only the columns named in the plan; free-text and PII columns are rejected;
   * `maximum_bytes_billed` (default 5 GB) and a dry-run before execution.
4. Report gaps: states with no code-linked table, sources with lag that requires a freshness
   watermark, and identity joins that are unverified (e.g. SES events ↔ SureOS have no shared id).

## Domains covered

Motor purchase (PayIn, policy, comms), motor claims (Firefly stages, workflow tasks, payouts), and
Health / Life / Travel via SureOS Mongo (most trusted operational store).
