# Ask OWE · Source Discovery (live) · Casebook · Source Atlas

The HLD's first box — **Design and publish → Source discovery** — as a working module.

```
Ask OWE ──▶ Brief (skill brief) ──auto──▶ Source Discovery (skill source-discovery 2.0.0) ──▶ Journey Mapping Agent ─▶ Journey Manager ─▶ Publisher
                                               │  ▲                                          (engine.discover, unchanged)
                                               ▼  │
                                          Source Atlas (persistent catalog, reused before any query)
```

* **Ask OWE**: anyone describes a customer problem in plain words.
* **Brief** captures it precisely (said vs inferred, journey states to prove, search terms, ≤3 questions) and
  starts discovery automatically.
* **Source Discovery** investigates BigQuery metadata (all datasets), Segment frontend events (the `sg_*_prod`
  warehouse datasets), Amplitude/Segment catalogs when configured, and code (local clones and/or GitHub). Every
  step is streamed to the case: the reason, the exact SQL or request, the result, bytes billed, and whether the
  answer came from live BigQuery, the Atlas, the query cache, the event catalog or code.
* Tool grants come from `owe/skills/source_discovery/SKILL.md` and are checked on every call; refusals and the
  final decision go into the shared **decision ledger**.
* **Send to Journey Mapping** runs the existing Journey Mapping Agent (`Engine.discover`) with the Brief as its
  intent and attaches the case's proven sources to matching draft states.
* **Casebook**: every case with its conversation and replayable event log (`.owe/discovery/casebook/`).
* **Source Atlas**: one JSON file per source in `atlas/` (description, tags, states it proves, facts, status
  vocabulary, PII columns, usage, evidence SQL, comments, history; observed → candidate → endorsed / deprecated).
  Seeded from `owe/context/sources.json`. Point `OWE_ATLAS_DIR` at a shared repo to build one Atlas as a team.

## Configuration (`.env` at the repository root)

| Setting | Needed for | Default |
| --- | --- | --- |
| `OWE_BIFROST_API_KEY` | AI Brief + Discovery (or paste it in **Status → Connections**) | none: rule-based mode |
| `OWE_BIFROST_BASE_URL` | gateway | `https://lpu-hack.ackodev.com/openai` |
| `OWE_DISCOVERY_MODEL` | pin a model | personal default, else best qualified |
| `OWE_DISCOVERY_MODE` | `auto` · `live` · `demo` | `auto`: live if `gcloud auth print-access-token` works |
| `OWE_DISCOVERY_BQ_PROJECT` / `_LOCATION` | warehouse | `storm-wall-185017` / `asia-south1` |
| `OWE_DISCOVERY_CODE_DIRS` | local clones, `:`-separated | none |
| `OWE_DISCOVERY_GITHUB_TOKEN` + `OWE_DISCOVERY_GITHUB_ORG` | GitHub code search | `gh auth token` if logged in |
| `OWE_AMPLITUDE_API_KEY` + `OWE_AMPLITUDE_SECRET_KEY`, `OWE_SEGMENT_API_TOKEN` | optional catalogs | none |
| `OWE_ATLAS_DIR` | shared Atlas | `atlas/` |

BigQuery uses each person's own `gcloud auth login`; no key file. The Bifrost key pasted in the console is stored
only on that computer in `.owe/discovery/bifrost.key` (mode 600, gitignored).
The model selector also includes models explicitly configured in the local OpenCode Bifrost provider when its
gateway and key match OWE's. These are labelled as OpenCode-configured, not gateway-listed; availability and
tool use remain unverified until checked. Bifrost still enforces the key's permissions at request time.

## Cost and safety (measured on storm-wall-185017, 6 Dec 2026)

Region `INFORMATION_SCHEMA.TABLES/COLUMNS` name search ~10 MB · dataset `__TABLES__` 0 B · Segment event volumes
0 B · JOBS usage ~2 GB (once per case) · region `TABLE_STORAGE` 11 GB (never used). Every data-scanning query is
dry-run first and capped (5 GB per query, 40 GB per case). PII columns are never sampled.

## Files

| File | Role |
| --- | --- |
| `api.py` | `/api/dx/*` routes mounted by `owe/server.py`; boot (Atlas seeding, toolkit catalog) |
| `intake.py` | Brief (model path + rule fallback) |
| `discovery.py` | Runner: grants, trace, ledger decisions, hand-off |
| `tools.py` | Discovery tools; Atlas/cache first; origin + cost on every result |
| `fallback.py` | Rule-based discovery when no gateway |
| `connectors/` | BigQuery REST (gcloud token), code (local/GitHub), events (Segment, Amplitude) |
| `atlas.py`, `casebook.py` | Source Atlas store; case history and event log |
| `llm.py` | Bifrost client, Provider + Model selection (validated, pinned per case), live qualification |
| `demo.py`, `demo_repos/` | Labelled demo fixtures modelled on real metadata |

Tests: `python3 -m unittest tests.test_owe_discovery -v`.
