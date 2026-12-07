# OWE Settings, connections, and access

**[USER DECISION]** Keep personal setup under the sidebar account. Support Google Workspace SSO, inherited BigQuery access, and connections for GitHub, Jira, email, Slack, and Google Chat. Offer Bifrost and approved alternative model providers. Mask pasted keys and verify them before saving.

**Implemented.** Settings routes for Profile, API keys, Connections, and People & access. The model-key service verifies keys with enabled adapters, encrypts them by employee and provider, and uses the selected provider and model for the current synthetic Pulse classifier. The Connections catalog reports the configured BigQuery employee IAM check and describes pending integrations. The access matrix documents proposed grants. The demo has a synthetic account and local classifier.

## Settings surfaces

- **Home** opens after Google SSO, greets the employee by given name, and offers a direct Trace entry point. A configured BigQuery check runs in the background and reports access without blocking launch.
- **Profile** shows the verified Google Workspace identity or explicitly labeled demo identity. The account links to model setup and the access model.
- **API keys** opens a provider chooser and a masked form for Bifrost, ChatGPT (OpenAI API), Claude (Anthropic API), Gemini (Google AI API), and any configured OpenAI-compatible endpoint. Employees keep separate keys by provider and set **My default model** for Pulse updates they start. Every new agent starts with that default and can save its own provider and model through the shared [agent model selector](REPOSITORY_ARCHITECTURE.md#agent-model-selection). Saved keys have individual replacement and removal controls. The UI clears the input on submission and uses a fixed mask for saved keys. A failed replacement leaves the existing key in place. Removing the default provider requires choosing a default again before a model-backed update can run.
- **Connections** shows each connector's purpose, acting identity, status, and setup dependencies. A green BigQuery status means the employee passed a read-only dry-run query against the configured view. It does not activate live data feeds. An enabled catalog entry grants no access. A fixture or local checkout gets its own explicit status.
- **People & access** shows the current identity and proposed access model. Live directory sync, roles, approvals, and the entitlement evaluation service require workspace bindings.

## Proposed OWE grants

| Grant | Scope | Effective responsibility |
| --- | --- | --- |
| Viewer | Portfolio | Read authorized published Pulse and shared summaries. |
| Investigator | Portfolio | Run Trace, see source-authorized evidence, and draft findings and actions. Personal Trace history stays private until explicitly shared. |
| Journey Owner | Journey or problem | Draft obligations and proof, request activation or remediation, and track responsibility. |
| Approver | Target and action type | Review the exact side effect, recipient or target, arguments, policy version, and expiry. The requester and approver differ. |
| Workspace Admin | Workspace | Manage membership, provider policy, source bindings, and emergency stops. Data owners still control source entitlements. |

**[ASSISTANT PROPOSAL]** Provision portfolio memberships from approved Workspace groups. Store scoped owner and approver grants separately with actor, scope, provenance, validity window, and audit events. Check current grants and connector permissions at discovery dispatch, evidence read, and action execution. Recheck after asynchronous waits. Resolve effective data access through the intersection of workspace grants, connector bindings, and source permissions. Share derived evidence only with recipients allowed to see that evidence. Cache access-controlled aggregates only within the same entitlement boundary.

## Live connector plan

| Connector | Binding and permission | First acceptance test |
| --- | --- | --- |
| Google BigQuery | OAuth data authorization bound to the same Google subject as the OWE session. Query approved views under that user’s Cloud IAM. Use a configured execution project, fixed query templates, byte limits, and redacted output. Once consent is available, access follows IAM without an OWE credential paste. | Two employees sign in. The first can query an approved view. The second is denied by IAM and sees a clear access state. Cached results cannot bypass IAM changes. |
| GitHub | Installation limited to approved repositories. Pin revision and enforce evidence entitlement. Add pull request creation through a separately authorized capability. | A repository outside the allowlist cannot be inspected or receive a PR. |
| Jira | Approved Jira site and project. Scope issue read separately from issue creation. Attach an OWE run link and reconcile a timed-out request before retrying. | A sandbox incident is created once after an approved test action. A different project is denied. |
| Email | Use a dedicated authorized sender with send-only authority and approved recipients. Keep approval and message receipt records. | An approved internal test recipient gets one minimal message. An unapproved recipient is denied. |
| Slack | Approved workspace app and explicit channel IDs. Use the installed app identity and narrow message-write authority. | Only an approved channel accepts the test message. |
| Google Chat | Workspace Chat app installed in approved spaces. Use app authentication and space allowlists. | An approved test space receives a message. A nonmember space is denied. |

**[TO VERIFY]** Workspace group owners, OAuth consent configuration, BigQuery execution project and approved views, GitHub installation, Jira site and projects, approved email sender, Slack channels, and Google Chat spaces. The local demo uses fixtures. Live ACKO OAuth and Cloud IAM checks require the deployment configuration described in [Deployment configuration](DEPLOYMENT_CONFIGURATION.md).

## Provider and connector references

- The ACKO-specific guide is the documented OpenCode setup handover. The public model gateway docs cover Maxim Bifrost virtual keys. OpenStack Bifrost provisions bare-metal infrastructure. [ACKO guide](https://docs.google.com/document/d/1ukD6oDoFhLZNXW1KuDpI5RcWRQayHZMH/edit) · [Maxim Bifrost virtual keys](https://docs.getbifrost.ai/features/governance/virtual-keys) · [OpenStack Bifrost](https://docs.openstack.org/bifrost/latest/install/index.html)
- Model adapter references. [OpenAI model listing](https://platform.openai.com/docs/api-reference/models/list) · [Anthropic API](https://platform.claude.com/docs/en/api/overview) · [Gemini OpenAI compatibility](https://ai.google.dev/gemini-api/docs/openai)
- Provider authorization references. [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect) · [BigQuery authorized views](https://docs.cloud.google.com/bigquery/docs/authorized-views) · [Jira OAuth](https://developer.atlassian.com/cloud/jira/platform/oauth-2-3lo-apps/) · [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes) · [Slack chat.postMessage](https://docs.slack.dev/reference/methods/chat.postMessage/) · [Google Chat authorization](https://developers.google.com/workspace/chat/authenticate-authorize)
