# OWE reverse engineering harness

## First implementation

Pulse, ownership, and free text submit the same bounded discovery request. The harness pins a registered Git checkout to an immutable commit. It reads blobs without executing repository code. The Python AST adapter follows same-module direct calls, literal route and event declarations, and one supported early-return branch. It extracts literal API paths and SQL table references as static dependencies. The renderer gets its nodes and edges from that path. The demo corpus and synthetic runtime extracts live in `domains/payments/discovery_repo/` and `domains/support/discovery_repo/`. Trace seeds separate Git repositories from those fixtures. A route binding identifies an entry handler. The binding carries no graph edges or states.

The Trace worker runs independently of browser requests. The API returns a run ID when it durably queues the brief. Subscribers can replay activity and resume live updates. SQLite persists per-employee history, parent links, activity, and results. The demo uses one process and a two-worker pool. Startup restarts interrupted read-only jobs from their saved briefs. Clicking a state shows the Git file and line, function, code dependencies, runtime references, and branch conditions. A code path with no linked runtime rows receives a code-only status. Competing terminal paths are excluded from a step's applicable sample count when evidence supports that exclusion. Support reports establish a symptom. An absent or stale record stays unknown. A stuck or breach state requires fresh authorized evidence and an approved deadline. **Looks right** and **Needs correction** record a human review for the discovered revision.

## Production modules and contracts

| Module | Input and output | Acceptance before broad use |
| --- | --- | --- |
| Intake and permissions | User intent, authorized service catalog, allowed source IDs, portfolio, purpose, and bounded execution policy → versioned plan | Scope survives retries. Ambiguous owners or sources show a specific clarification or access gap. |
| Immutable source acquisition | Approved repository and ref, warehouse metadata permissions, observability and support bindings → resolver manifests with commit, watermark and source locations | Tenant and portfolio authorization are checked at ingestion and evidence read. Git uses isolated read-only mirrors and scans tracked blobs within time, size and path budgets. |
| Code and contract extraction | Language-aware syntax, references, typed schemas, configs and deployment identities → a candidate call and state graph | Holdout slices cover routing, framework annotations, async consumers, branches, feature flags, generated and dynamic code, and supported abstentions. Preserve incomplete coverage. |
| Runtime linkage | Event, trace, database status and support extracts → scope-bounded observations with occurred and recorded time, joins, source authority and coverage | Test ambiguous keys and duplicates, late and missing events, clock/skew, stale sources, distinct payment attempts, and failed or cancelled branches. |
| State and evidence assembly | Static graph, runtime observations, and optional approved obligations → versioned graph, explicit alternate terminal states and gap report | Every material state and edge cites its basis. Separate configured, corroborated, conflicting, and unknown paths. Never substitute a UI state for authoritative money or document evidence. |
| Guided review and follow-through | Graph diff, reviewer, reason and minimum acceptance fields → reviewed discovery and optional monitor draft | Review pins the evidence revision. Proven operational faults and unknown states remain separate. Monitoring and effectful actions require their own policies, capability binding and approvals. |

Define stable IDs for repo, commit, location, service, event, database object, observation and issue; store opaque source handles instead of raw customer payloads. Stream tool start, finish and failure receipts with source scope and counts. Use leases, scoped credential revalidation, and explicit recovery rules before running workers in multiple processes. Make Phase 1 replayable with artifact hashes, per-run budgets, source-specific leases, immutable provenance, and a held-out set spanning success, failed payments, callbacks, retries, and stale-source gaps.

## Framework shortlist

| Project | Proposed role |
| --- | --- |
| [Tree-sitter](https://github.com/tree-sitter/tree-sitter) | Multi-language syntax and query packs. Pin each language grammar and test parse coverage before adoption. |
| [SCIP](https://github.com/scip-code/scip) | Optional prebuilt symbol indexes for cross-file definition and reference resolution. Feed SCIP into a separately checked call resolver. |
| [OpenRewrite](https://github.com/openrewrite/rewrite) | Evaluate Java framework extraction and type-attributed source models on an approved representative service. |
| [Joern](https://github.com/joernio/joern) | Evaluate isolated code property graph queries only for gaps unresolved by syntax and symbols. Benchmark overhead and review distribution terms before reuse. |

The first implementation uses [Git object reads](https://git-scm.com/docs/git-cat-file), [Python AST](https://docs.python.org/3/library/ast.html), and the existing Dagre renderer. The candidates above are research inputs. Choose and pin a parser after inspecting the languages and service architecture in an approved repo. Preserve license notices if code is vendored. Keep this prototype's local-checkout option on single-operator loopback until application-wide source entitlements are in place.

The ACKO GitHub starter adapts the evidence workflow from [REA at 57a33161](https://github.com/morluto/rea/tree/57a33161a36411c796049312045bd5a3dea0d265). Start with the user's question, inspect the authorized source, and return citations and coverage limits. OWE implements that workflow through [GitHub Code Search](https://docs.github.com/en/rest/search/search#search-code) and pinned content reads. The REA repository is an MIT-licensed design reference. OWE's own source reader runs in the background whenever a linked employee starts Trace. Each file and line link points to a pinned commit. Findings from code carry no runtime confirmation.
