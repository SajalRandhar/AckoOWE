"""Employee-facing settings metadata. Catalog entries never grant permissions."""

CONNECTIONS = (
    ('bigquery', 'Google BigQuery', 'Evidence', 'Employee IAM', 'Read approved views for Pulse and Trace.',
     'OWE uses your Google identity. Your Cloud IAM grants and the OWE view allowlist determine which data you can read.',
     'Cloud execution project and approved views'),
    ('drive', 'Google Drive', 'Evidence', 'Employee access', 'Check access to an approved Drive file.',
     'OWE checks file metadata with your work account and existing sharing permissions.',
     'Enabled Drive API and approved file ID'),
    ('sheets', 'Google Sheets', 'Evidence', 'Employee access', 'Check access to an approved spreadsheet.',
     'OWE verifies access with your work account without reading spreadsheet cells.',
     'Enabled Sheets API and approved spreadsheet ID'),
    ('github', 'GitHub', 'Evidence', 'Repository access', 'Trace needs its own source connection to inspect private GitHub code.',
     'Signing in to GitHub gives your browser access. An approved local checkout lets OWE read the committed code on this machine.',
     'Register a local checkout. Direct GitHub search requires a separate GitHub integration.'),
    ('jira', 'Jira', 'Actions', 'Workspace app', 'Link existing issues and create approved incidents in designated projects.',
     'A Jira site and project allowlist restrict access. Reading an issue and creating one use separate permissions.',
     'Jira site, integration identity, and project allowlist'),
    ('gmail', 'Email · Gmail', 'Actions', 'Workspace sender', 'Send approved incident or recovery updates to designated recipients.',
     'Use a dedicated sender and approved recipients. A send receipt records dispatch.',
     'Authorized sender and approved recipients'),
    ('slack', 'Slack', 'Actions', 'Workspace app', 'Send approved updates to incident and team channels.',
     'The proposed binding restricts posting to allowlisted channels the OWE app can access.',
     'Slack app installation and channel allowlist'),
    ('google-chat', 'Google Chat', 'Actions', 'Workspace app', 'Send approved updates to team spaces.',
     'Google Chat is the Workspace integration for the requested Hangouts channel. The OWE app needs access to the destination space.',
     'Google Chat app and space allowlist'),
)

ROLES = (
    ('Viewer', 'Portfolio', 'View published Pulse snapshots and shared journey summaries.'),
    ('Investigator', 'Portfolio', 'Run Trace and inspect evidence available to your identity. Draft findings and actions.'),
    ('Journey Owner', 'Journey or problem', 'Own an outcome, define its proof, and request monitoring or remediation.'),
    ('Approver', 'Action type and target', 'Approve an exact action within a delegated scope. A requester cannot approve their own governed action.'),
    ('Workspace Admin', 'Workspace', 'Manage membership, bindings, provider policy, and emergency stops. Source entitlements stay with the source owner.'),
)


def settings_catalog(*, demo: bool, local_checkout: bool, google_status: dict[str, str], managed_bigquery=False,
                     github_connected=False, github_configured=False, github_cli=False) -> dict:
    connections = []
    for id_, name, group, identity, summary, access, requirement in CONNECTIONS:
        status = 'Admin setup required'
        if id_ in google_status:
            status = {'verified': 'Access verified', 'denied': 'Access denied', 'cancelled': 'Authorization incomplete',
                      'unavailable': 'Check unavailable', 'checking': 'Checking access'}.get(google_status[id_], 'Ready to check')
        if id_ == 'github' and github_cli:
            status = 'Local GitHub CLI'
            identity = 'Local operator'
            summary = 'Trace uses your active GitHub CLI session to search ACKO repositories.'
            access = 'Trace uses read-only GitHub requests. GitHub applies your account permissions.'
            requirement = 'Sign in to GitHub CLI on this machine and authorize ACKO SSO if required.'
        elif id_ == 'github' and github_connected:
            status = 'GitHub linked'
            summary = 'Trace searches ACKO repositories that you and the workspace app can both read.'
        elif id_ == 'github' and github_configured:
            status = 'GitHub authorization required'
        elif id_ == 'github' and local_checkout:
            status = 'Local checkout'
            summary = 'Trace can inspect committed code in the registered checkout.'
        elif id_ == 'github' and demo:
            status = 'Demo fixture'
        managed = id_ == 'bigquery' and managed_bigquery
        if managed:
            identity = 'Workspace service account'
            access = 'OWE checks the approved source using its configured service account.'
        connections.append(dict(id=id_, name=name, group=group, identity=identity,
                                summary=summary, access=access, requirement=requirement, status=status,
                                can_check=id_ in google_status, requires_consent=id_ in google_status and not managed,
                                can_connect=id_ == 'github' and github_configured))
    return {
        'connections': connections,
        'roles': [{'name': name, 'scope': scope, 'description': description} for name, scope, description in ROLES],
        'role_model_status': 'proposed',
    }
