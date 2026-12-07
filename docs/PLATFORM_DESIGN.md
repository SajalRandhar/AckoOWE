# OWE platform design and build sequence

OWE connects customer problem signals to evidence, approved workflows, and verified outcomes. A workspace can configure journeys, source bindings, proof requirements, owners, and action policies. Domain packages describe individual journeys such as motor payment and document access. They share employee identity, discovery, workflow execution, and durable records.

## Platform modules

| Module | Product capability | First implementation state |
| --- | --- | --- |
| Organization access | Google Workspace sign-in, employee sessions, and workspace, role and portfolio access | Google OIDC adapter and employee sessions are implemented. Role and portfolio grants for live data need the organization policy. |
| Connections and source catalog | Register approved BigQuery, Git, telemetry, operational data, and approved action adapters. Carry source authority and access scope through evidence. | Synthetic read adapter. Settings displays each binding and its setup state. Live BigQuery and action adapters await approved access and implementation. |
| Pulse | Rank contact reasons, drill into escalations, and start a scoped investigation. Serve the last saved, complete snapshot until a user requests an update. | Local portfolio catalog and source status, versioned background update, checked model assignments for synthetic Motor examples, and atomic snapshot publication. |
| Investigations and journey graph | Ingest scoped source evidence, show a versioned candidate journey, and preserve gaps for review. | Fixture-backed payment document investigation, reusable workflow definition, evidence drill-down, and saved investigation link. |
| Workflow design and monitoring | Review and publish workflow versions, evaluate evidence and timers, and track approved obligations. | Code-loaded demo graph configuration. Editor, lifecycle, live events and timers are pending. |
| Agent setup and runs | Employee must connect a Bifrost virtual key in Profile before entering the workspace. The available models come from their key. | Verified-key setup, encrypted storage, model choice, removal, and background dispatch for Pulse are implemented. General journey agent runs are pending. |
| Actions and verification | Human approval or a versioned policy allows an exact action. Reconcile receipts and confirm the customer outcome independently. | Contract direction from the HLD. Adapters and live actions are pending. |
| Platform administration | Manage organization membership, ownership, access, configuration versions and audits. | Environment validation and module boundaries. Admin UI and directory bindings are pending. |

## Identity and credential ownership

- Google Workspace OIDC establishes the employee session. Organization entitlements govern access to products and evidence. OIDC login scopes are only `openid email profile`.
- A live BigQuery connector needs a separate Google data authorization contract. Employee delegation and curated service access represent different IAM and attribution models. Decide this during assisted development before adding live reads.
- Bifrost is the only model gateway for the first rollout. Google Workspace identifies the employee. A verified personal virtual key in Profile unlocks the workspace. Model options come from that key's gateway response. Keep the encrypted secret out of browser storage, config, investigations, and tool logs.
- Live agent workers will resolve the caller's authorized credential by reference at dispatch time. Tool capabilities require separate grants and approvals. Bifrost model access does not extend data or action authority.

## Configuration and snapshots

Use environment settings for deployment identity, state store, public origin, and provider configuration. Domain workflow manifests carry version, entry, outcome, stages and transitions. Source bindings and credentials are separate from workflow definitions. Production configuration will include approved owners, evidence rules, effective dates and activation state.

Pulse materializes a complete snapshot for the selected scope. An explicit update queues the checked-in classifier and aggregation code. The worker resolves the authenticated employee's selected provider and model and validates its category assignments before publishing the candidate. Demo uses a deterministic local assignment. The fixture key includes portfolio, date range, source and taxonomy versions. Before live reads, add organization and entitlement scope to cache identity, validate source permissions, and review which de-identified inputs may transit the gateway. The current classifier sends six authored synthetic examples and receives category keys. Counts and evidence joins stay in application code.

## Assisted delivery

For each substantial module, agree on the first user, their workflow, acceptable sources or credentials, and acceptance evidence before implementing dependent integration work. Review the first working version together. Record approved scope decisions in the product scope and keep use-case-specific choices near their source contracts.

The immediate review covers the allowed Workspace domain and staging origin, the Live BigQuery authorization model, and the first full journey or Pulse workflow to build after the foundation. A production launch also needs an organization-approved deployment target and managed persistent state. Local SQLite and the development HTTP server support the current prototype.
