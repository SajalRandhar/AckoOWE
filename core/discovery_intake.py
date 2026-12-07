from core.contracts import IssueScope


def scope_intent(intent: str, source_version: str, taxonomy_version: str, issue: dict | None = None) -> IssueScope:
    issue = issue or {}
    title = ' '.join(intent.split())
    if len(title) > 96:
        title = title[:93] + '…'
    return IssueScope(
        id=issue.get('id', 'custom-discovery'), lob=issue.get('lob', 'Unspecified'),
        journey=issue.get('journey', 'Custom discovery'), reason=title, start='', end='',
        source_version=source_version, taxonomy_version=taxonomy_version, intent=intent,
    )
