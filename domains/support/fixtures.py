import json
from dataclasses import replace
from pathlib import Path

from core.pulse import Escalation, Group, Ticket

SOURCE_VERSION = 'synthetic-support-2'
TAXONOMY_VERSION = 'demo-reasons-2'
START = '2026-11-23'
END = '2026-11-29'
PORTFOLIOS = json.loads(Path(__file__).with_name('portfolios.demo.json').read_text())

# id, LoB, journey, reason, current tickets, prior tickets, escalated, open
SCENARIOS = (
    ('policy-document', 'Motor', 'Policy purchase', 'Policy documents missing', 84, 62, 13, 7),
    ('claim-status', 'Motor', 'Claims', 'Claim status update', 63, 67, 5, 3),
    ('renewal-change', 'Motor', 'Renewal', 'Renewal price or coverage', 45, 38, 3, 1),
    ('refund-pending', 'Motor', 'Payments', 'Refund still pending', 28, 11, 9, 6),
    ('policy-correction', 'Motor', 'Policy servicing', 'Policy details correction', 16, 18, 2, 0),
    ('health-documents', 'Health', 'Claims', 'Documents requested again', 36, 26, 8, 5),
    ('health-cashless', 'Health', 'Claims', 'Cashless approval pending', 22, 18, 10, 6),
    ('travel-change', 'Travel', 'Policy servicing', 'Policy change request', 18, 19, 2, 1),
    ('unknown-motor', 'Motor', 'Unknown', 'Unclassified reason', 9, 8, 0, 0),
)

ISSUES = [dict(id=id_, lob=lob, journey=journey, reason=reason) for id_, lob, journey, reason, *_ in SCENARIOS]

NOT_ARRIVED = Group('not-arrived', 'Document never arrived')
LINK_ERROR = Group('link-error', 'Link won’t open')
NOT_FOUND = Group('not-found', 'Can’t find the policy')

# Path, current count, prior count, optional linked operational sample, escalated, open.
DOCUMENT_GROUPS = (
    ((NOT_ARRIVED, Group('waiting-after-payment', 'Still waiting after payment')), 24, 18, 'demo-order-b', 5, 3),
    ((NOT_ARRIVED, Group('no-message', 'No email or SMS received')), 14, 10, 'demo-order-a', 3, 2),
    ((LINK_ERROR, Group('reported-expired', 'Link says it expired')), 16, 12, None, 2, 1),
    ((LINK_ERROR, Group('reported-permission', 'Permission error shown')), 8, 6, None, 1, 0),
    ((NOT_FOUND, Group('not-in-account', 'Policy missing from account list')), 13, 10, 'demo-order-c', 2, 1),
    ((Group('unclassified', 'Unclassified'),), 9, 6, None, 0, 0),
)

# Each demo group has one authored, non-customer narrative. The group label and the
# sample evidence remain separate from the text used to classify the complaint.
CLUSTER_INPUT = (
    'I paid and am still waiting for the policy document.',
    'I did not receive an email or SMS with my policy document.',
    'The policy download link says it has expired.',
    'Opening the document link shows a permission error.',
    'I cannot see this policy in my account list.',
    'I need help with my policy document.',
)


def clustering_input() -> tuple[dict[str, str], dict[str, tuple[Group, ...]]]:
    examples = {str(index): narrative for index, narrative in enumerate(CLUSTER_INPUT)}
    paths = {'/'.join(group.id for group in row[0]): row[0] for row in DOCUMENT_GROUPS}
    return examples, paths


def apply_assignments(tickets: list[Ticket], assignments: dict[str, str]) -> list[Ticket]:
    _, paths = clustering_input()
    classified = []
    for ticket in tickets:
        if ticket.cluster_example_id is not None:
            ticket = replace(ticket, groups=paths[assignments[ticket.cluster_example_id]])
        classified.append(ticket)
    return classified

DOCUMENT_OUTCOMES = {
    None: ('After an eligible payment, the customer can open their policy document.',
           'A successful customer document access check for the matching policy.'),
    'not-arrived': ('The customer receives a working policy document link through the expected channel.',
                    'A delivery receipt and successful document access check for the matching policy.'),
    'link-error': ('The customer can open their policy document from the link they received.',
                   'A successful signed-in download using the link for the matching policy.'),
    'not-found': ('The customer can locate and open their document from their account.',
                  'The matching policy is visible in the customer account and its document opens.'),
}


def add_draft_suggestions(summary: dict) -> dict:
    def annotate(node):
        root = node['path'][0] if node['path'] else None
        outcome, proof = DOCUMENT_OUTCOMES.get(root, DOCUMENT_OUTCOMES[None])
        node['draft_suggestion'] = {'outcome': outcome, 'proof': proof}
        for child in node['children']:
            annotate(child)

    for issue in summary['issues']:
        if issue['id'] == 'policy-document':
            annotate(issue)
    return summary


def records() -> tuple[list[Ticket], list[Escalation]]:
    tickets = []
    escalations = []
    for id_, _, _, _, count, prior_count, escalated, pending in SCENARIOS:
        groups = DOCUMENT_GROUPS if id_ == 'policy-document' else (((), count, prior_count, None, escalated, pending),)
        for group_index, (path, now, before, sample, escalated_count, pending_count) in enumerate(groups):
            for current, size in ((True, now), (False, before)):
                for index in range(size):
                    date = f'2026-11-{(23 if current else 16) + index % 7:02}'
                    ticket = Ticket('demo-gi', f'{id_}-{group_index}-{date}-{index}', id_, date, current,
                                    groups=path, sample_case=sample if current and index == 0 else None,
                                    cluster_example_id=str(group_index) if id_ == 'policy-document' else None)
                    tickets.append(ticket)
                    if current and index < escalated_count:
                        status = 'Open' if index < pending_count else 'Resolved'
                        escalations.append(Escalation(ticket.key, True, status))
    return tickets, escalations
