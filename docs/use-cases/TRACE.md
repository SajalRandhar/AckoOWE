# OWE Trace

**Status.** Local discovery and conversation slice. Trace uses the problem selected in Pulse or the statement typed on Home. It brings the conversation, source activity, customer state diagram, and evidence together. Account identity and provider credentials live in Settings.

## User experience

1. Use **Start Trace** on Home for a problem you already know, or on Pulse for the selected problem or subgroup. Browsing Pulse does not queue work. **Open Trace** returns to the run started for that snapshot and selection during the browser session. History retains runs across sessions.
2. Trace drafts the brief and streams the source operations. The **Trace history** pane stays in the workspace while you open and switch saved runs. Leaving closes the activity subscription. Discovery continues in the worker and interrupted read-only jobs restart from their saved brief.
3. In **Conversation**, choose a connected provider and model, then pick up to five skills from the catalog or leave selection on Automatic. Ask about evidence gaps, possible explanations, or candidate fixes. Replies include a next step and can cite expandable evidence that opens the relevant state in the diagram. The conversation is saved with the run. Reopening it restores the transcript and latest model and skill choice. Each question uses recent turns from that run as context. See the [conversation contract](../../agents/trace_conversation/README.md) for limits.
4. **Trace setup** accepts a revised problem and optional repository, API route, or event hints. **Start revised Trace** creates a new run with a link to the previous run. Hints guide the search among registered sources. Repo access comes from deployment configuration.
5. In **Evidence, setup and ownership**, the diagram shows states and transitions from a pinned Git commit. Click a node for source references, branches, and available runtime evidence. Record a review or draft the customer outcome, success proof, and timeframe.

In the demo, the motor payment map separates **Payment initiated → Payment success/capture → Policy issuance pending → Policy issued → Policy PDF generated → Sent to customer → Document accessible**. A captured payment with no issued policy remains an unresolved state; a payment failure is a separate attempt exception. The policy PDF is downstream of issuance. Missing timestamp or access evidence stays unknown. See the [review-draft journey map](../../journey-maps/motor-payment-to-policy-pdf/Motor_Payment_To_Policy_PDF_Journey.md) for source limits and the provisional refund branch. Signed-in Trace uses the registered Git checkout and reports a source gap when it cannot inspect one. Use **Add code** to analyze an excerpt or file with your selected model. An approved provider can receive excerpts selected from committed Git files. The evidence cards retain the file and revision or attachment reference.

Green indicates supported states, amber unresolved evidence, and red observed failures. A missing record alone stays unknown. See the [harness design](../DISCOVERY_HARNESS.md) for integration and rollout gates.

## Naming

**Pulse** finds the customer problem. **Trace** maps the experience and shows the evidence. **Own** records the outcome draft. **Watch** is a candidate name for approved monitoring. **Trace** wins for discovery because a PM can say “trace this problem” without learning internal reverse engineering terminology. **Journey Lens** is an alternate for an evidence viewer. **Journey Studio** fits a future workflow editing surface.

## Graph framework choices

| Option | Decision |
| --- | --- |
| [Dagre](https://github.com/dagrejs/dagre) | Adopted for layout. The pinned MIT browser bundle positions nodes and routes edges. OWE owns the interactive state cards and evidence panel. |
| [React Flow](https://github.com/xyflow/xyflow) | Candidate for a future graph editor with editable nodes, pan and zoom. |
| [Mermaid](https://github.com/mermaid-js/mermaid) | Candidate for Markdown exports and documentation diagrams. |
| [XState](https://github.com/statelyai/xstate) | Candidate for executable statecharts if approved monitoring workflows need that runtime. |

## What Trace shows first

The first view explains the reported problem, shows the path recovered from code, and highlights the first transition with missing observations when comparable evidence exists. It also shows the next verification or a code hypothesis when an approved model can analyze pinned excerpts. A gap in observations is evidence to investigate. An approved support aggregate shows what was reported during the selected period. A verified production cause still requires a correlated operational record.

Product Journey Mapper assembles the source references, evidenced states, branches, state checks, and activation gaps into a downloadable inactive review. Trace can build a supported static Python path without a model. The full timing and warehouse replay from the standalone skill requires validated operational bindings.
