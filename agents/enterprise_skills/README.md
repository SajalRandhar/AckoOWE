# OWE Enterprise Skills Library

OWE Engineering owns the local integration of the 5 December 2026 enterprise pack. [Release v1.1.0](release/catalog.json) contains 70 portable Agent Skills, specialist handoffs, scenarios, schemas, and connector templates. The [import manifest](release/IMPORT_MANIFEST.json) pins the nested release archive and the 286 imported source files by SHA-256. The supplied QC covered the reference release. OWE's integration tests cover the local routes described here.

## How agents use the library

Start with the catalog's `trigger`, `scope_owner`, `non_scope`, and `primary_handoff` fields. Read the chosen `SKILL.md` and its relevant references when the current task calls for them. The [ownership matrix](release/docs/OWNERSHIP_AND_HANDOFFS.md) resolves overlap between specialists. OWE's current architecture, runtime contracts, and operating permissions govern what a skill can do. Connector templates, scripts referenced by the upstream README, sample approvals, and SQL describe possible workflows. They carry no runtime grants. The portable release retains upstream guidance verbatim for provenance. The implementation links below are the commands and contracts for this checkout.

## Runtime routing

[SkillCatalog](../../core/skill_routing.py) loads the pinned release catalog at startup. An authenticated client can discover the library via `GET /api/skills` and retrieve one skill's guidance via `GET /api/skills/{name}`. `runtime_handler` identifies a current OWE integration. A null value means the skill is available as guidance. When a workflow runs, OWE saves the catalog and router versions and each relevant skill's version, selection state, reason, and handler. The router operates on the workflow, scoped request, and registered runtime sources. Skill documents are loaded as reference by readers and never interpreted as dispatch or approval rules.

| Workflow | Current route | Result |
| --- | --- | --- |
| Trace | Journey discovery uses the configured Git checkout or an eligible synthetic source. An explicit lineage, settlement, telemetry coverage, or recovery question can surface a specialist and its evidence requirements. | Trace streams the selection and retains **Skills selected and why** with the result. Specialist routes without a handler remain blocked. |
| Pulse | Issue taxonomy runs when the selected portfolio uses classification. The existing model selection and classification validator govern model runs. | The published snapshot records the selected skill. Seed or data-only snapshots have an empty selection. |

OWE preserves verified evidence semantics and its own model selection and authorization contracts. For new runtime integrations, bind the skill explicitly to a reviewed handler, state its source and authorization requirements, and extend the local routing tests. The other 68 skills and the 18 connector templates remain reference material.

Run `python3 -m unittest discover -s tests` from the repository root. Local tests cover selection, blocked specialists, catalog access, and persisted route evidence. The imported packet's [production gates](release/docs/PRODUCTION_ACCEPTANCE_GATES.md) are reference criteria for onboarding live sources or tools.
