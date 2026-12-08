# OWE skill workflows

These diagrams cover the nine skills loaded by the Journey Studio demo.

## Analyst Agent

[Diagnosis skill contract](../owe/skills/analyst/SKILL.md) · [SQLite monitor](../analyst_agent/monitor/README.md)

<!-- skill: analyst -->

```mermaid
flowchart TD
    M["Journey Mapper<br/>Node IDs, read APIs, P50 timings,<br/>escalation spans and proposed SLAs"]
    M --> A{"Journey policy approved<br/>and published?"}
    A -->|No| W["Wait for review and publication"]
    A -->|Yes| P["Activate the versioned Analyst policy"]

    P --> I["Start-node adapter discovers new cases"]
    I --> C["Pin each case to its policy version"]
    C --> R["Analyst checks case state<br/>using the configured node adapters"]

    R --> G{"Fresh, consistent evidence?"}
    G -->|No| E["Record an evidence gap"]
    G -->|Yes| T{"Goal or closed outcome verified?"}
    T -->|Yes| F["Record fulfilled, fulfilled late, or closed<br/>Stop monitoring this case"]
    T -->|No| L["Forecast escalation milestone arrival<br/>from verified progress and historical durations"]

    E --> N["Pick the next check from escalation spans<br/>Risk window, deadline, or breach recheck"]
    L --> N
    N --> DB[("SQLite<br/>Current case state, assessment history,<br/>and next scheduled check")]
    F --> DB

    DB -->|Next check is due| R
    DB -->|Forecast late or milestone overdue| S["Supervisor inbox<br/>Case ID, journey version, triggering node ID,<br/>evidence, deadline and outcome owner"]
    DB --> UI["Analyst page<br/>Case status, recent checks and pending handoffs"]
```

The local demo reads synthetic journey events through fixture adapters. The Analyst page also shows the problem-diagnosis procedure used to group overdue and exception runs and verify fixes on post-deploy cohorts.

## Brief

[Skill contract](../owe/skills/brief/SKILL.md)

<!-- skill: brief -->

```mermaid
flowchart TD
    A["Plain-language problem in Ask OWE"] --> B{"Customer journey or outcome identified?"}
    B -->|No| C["Ask a targeted question"]
    C --> A
    B -->|Yes| D["Extract journey, suspected stuck step and impact<br/>Use rules when the model gateway is unavailable"]
    D --> E["Save structured Brief<br/>Reporter statements, inferences, hypotheses and evidence hints"]
    E --> F["Start Source Discovery"]
```

## Source Discovery

[Skill contract](../owe/skills/source_discovery/SKILL.md)

<!-- skill: source-discovery -->

```mermaid
flowchart TD
    A["Brief or drafted journey states"] --> B["Reuse scoped Atlas evidence and inspect pinned service code"]
    B --> C{"Authoritative source linked to this state?"}
    C -->|No| D["Record source gap"]
    C -->|Yes| E["Rank bindings by authority and freshness<br/>Plan partition-filtered proof queries"]
    D --> F["Return source map, code citations and gaps"]
    E --> F
```

## Journey Mapping Agent

[Skill contract](../owe/skills/journey_mapping/SKILL.md)

<!-- skill: journey-mapping -->

```mermaid
flowchart TD
    A["Journey intent and source evidence"] --> B{"Pinned service code and runtime binding available?"}
    B -->|No| C["Save Casebook evidence as a candidate draft<br/>Record publication blockers"]
    B -->|Yes| D["Find entry points, emitted states, async hops and terminals"]
    D --> E["Measure node, edge and escalation timings from sample cases"]
    E --> F["Propose owners, escalation nodes, guardrails and status adapters"]
    F --> G["Return versioned draft and Analyst monitor proposal for human review"]
```

## Publisher

[Skill contract](../owe/skills/publisher/SKILL.md)

<!-- skill: publisher -->

```mermaid
flowchart TD
    A["Saved journey and Analyst monitoring settings"] --> B{"Node and journey approvals match this draft?"}
    B -->|No| C["Return approval errors"]
    B -->|Yes| D{"Graph, SLAs, owners and guardrails valid?"}
    D -->|No| E["Return validation errors"]
    D -->|Yes| F["Compile immutable graph and configured Analyst policy"]
    F --> G["Activate version for the state machine and Analyst"]
```

## Supervision Agent

[Skill contract](../owe/skills/supervision/SKILL.md)

<!-- skill: supervision -->

```mermaid
flowchart TD
    A["Analyst flags an escalation milestone<br/>and the run has no live assignment"] --> B["Resolve the proven granular node and recovery inputs in the case's published version"]
    B --> J{"Required inputs resolved?"}
    J -->|Missing| K["Hold this assignment for evidence or operator input"]
    K --> J
    J -->|Yes| C{"Studio permits Doer execution and attempts remain?"}
    C -->|Yes| D["Assign Doer and apply the node approval gate"]
    C -->|No| E["Assign human specialist and track recovery SLA"]
    D --> F{"Fresh source evidence confirms progress?"}
    E --> F
    F -->|Yes| G["Close the assignment with proof"]
    F -->|SLA missed| H["Reassign or escalate by playbook and team ladder"]
    F -->|Still within SLA| I["Continue monitoring"]
    H --> F
    I --> F
```

The [standalone Journey Supervisor contract](../supervisor_agent/skill/SKILL.md#approved-sla-monitoring-inbox) documents the SQLite inbox handoff. The demo Supervision skill shown here routes cases with a current escalation checkpoint risk or breach.

## Doer Agent

[Skill contract](../owe/skills/doer/SKILL.md)

<!-- skill: doer -->

```mermaid
flowchart TD
    A["Queued assignment with granular node and pinned journey version"] --> B{"Checkpoint actionable, inputs valid and granular state still proven?"}
    B -->|No| C["Block action and record the reason"]
    B -->|Yes| D["Pass the resolved order and topic to the in-process demo adapter"]
    D --> E["Store receipt and mark awaiting proof"]
    E --> F["Verify the mapped downstream node using fresh evidence for this order"]
    E -->|Recovery SLA missed| G["Supervisor rechecks and escalates as needed"]
```

## Code-Fix Agent

[Skill contract](../owe/skills/code_fix/SKILL.md)

<!-- skill: code-fix -->

```mermaid
flowchart TD
    A["Analyst code-defect finding"] --> B{"Confidence at least 0.7 and fault localized?"}
    B -->|No| C["Leave for investigation"]
    B -->|Yes| D["Inspect pinned Git history and find a safe minimal change"]
    D --> E["Add regression test in isolated worktree"]
    E --> F{"Fails before fix and passes after?"}
    F -->|No| C
    F -->|Yes| G["Commit fix branch and hand evidence to engineering reviewer"]
```

## Release Manager

[Skill contract](../owe/skills/release/SKILL.md)

<!-- skill: release -->

```mermaid
flowchart TD
    A["Fix branch and regression evidence"] --> B{"Ready for review and engineering approval recorded?"}
    B -->|No| C["Keep fix pending"]
    B -->|Yes| D["Merge into the simulated service repository and deploy the commit"]
    D --> E["Record deployment and return eligible runs to recovery"]
    E --> F["Analyst verifies the post-deploy cohort"]
```

## Update the app diagrams

Each diagram above has a skill identifier that matches its page in **Agents & skills**.
After editing a Mermaid block, regenerate the checked-in workflow images with
[Mermaid CLI 11.17.0](https://github.com/mermaid-js/mermaid-cli/releases/tag/11.17.0)
and commit the source and images together.

```sh
python3 -m owe.render_skill_diagrams --mmdc /path/to/mmdc
```

The app serves the generated images locally. Mermaid CLI and a browser are needed
only to regenerate them. Pass `--puppeteer-config` to use a compatible installed browser.
