"""Node validity: the operational contract that makes a journey node real.

Policy v1 (confirmed by the project owner, 2026-12-08): a journey node is
*operational* only when both of these hold:

  1. at least one bound proof signal for the state — a code-verified emitting
     event, a linked warehouse source, or a live case source; and
  2. a composed verification curl: a passive status probe at a pinned commit,
     on a host the registry actually knows.

A candidate without both is recorded as a source gap outside the journey graph.
The platform also refuses to approve such nodes in older drafts. Operational
nodes must be machine-checkable so support can see a customer's status.

This module computes; it never grants. The engine's node-approval gate and the
Publisher's validation enforce the policy in code, not in prompts.
"""
from __future__ import annotations

NODE_VALIDITY_POLICY = dict(
    version=1,
    rule=('A node is operational only with at least one bound proof signal '
          '(code-verified event, linked warehouse source or live case source) '
          'and a composed verification curl. Anything less is an explicit gap '
          'and cannot be approved.'),
)


def _proof_sources(node: dict) -> list[dict]:
    """Every bound proof signal the node currently has, most trusted first."""
    proof = []
    for r in (node.get('emitters') or [])[:3]:
        proof.append(dict(kind='event',
                          ref=f"{r.get('fn')}() {r.get('file')}:{r.get('line')}"))
    for p in (node.get('production_sources') or [])[:2]:
        proof.append(dict(kind='table', ref=p.get('table') if isinstance(p, dict) else str(p)))
    for s in (node.get('live_sources') or [])[:2]:
        proof.append(dict(kind='case_source', ref=s.get('ref') if isinstance(s, dict) else str(s)))
    return proof


def _definition(node: dict, proof: list[dict], verification: dict, missing: list[str]) -> str:
    """One sentence an operator can act on: proven by X, verify via Y — or what is missing."""
    if proof and verification.get('value'):
        src = node.get('source') or {}
        tables = node.get('production_sources') or []
        if not node.get('emitters') and tables:
            binding = tables[0]
            return f"{binding['proof']} in {binding['table']}. Use the verification cURL to check the current status."
        r = (node.get('emitters') or [{}])[0]
        where = (f", recorded in {src.get('name')}" + (f" ({src.get('table')})" if src.get('table') else '')
                 if src.get('name') and src.get('name') != 'Unbound' else '')
        return (f"Proven by the “{node.get('id')}” event from {r.get('fn')}() at "
                f"{r.get('file')}:{r.get('line')}{where}; verify a customer via "
                f"{verification.get('method')} {verification.get('path')} on {verification.get('host')} "
                f"({verification.get('tier')} tier).")
    gap = node.get('handoff_gap') or {}
    parts = ([gap['missing']] if gap.get('missing') else []) + missing
    if not parts:
        parts = ['no bound proof signal and no verification curl']
    return 'Gap — ' + '; '.join(parts) + '.'


def assess(node: dict) -> dict:
    """Compose the node's validity block: verdict, definition, proof, verification, gaps."""
    proof = _proof_sources(node)
    vc = node.get('verification_curl') or {}
    verification = dict(tier=vc.get('tier'), value=vc.get('value'), method=vc.get('method'),
                        path=vc.get('path'), host=vc.get('host'),
                        route_evidence=vc.get('route_evidence'))
    missing = []
    if not proof:
        missing.append('no code-verified event, warehouse source or API route is bound to this node')
    if not verification.get('value'):
        missing.append(vc.get('note') or 'no passive verification curl could be composed for this node')
    valid = bool(proof) and bool(verification.get('value'))
    return dict(
        policy_version=NODE_VALIDITY_POLICY['version'],
        valid=valid,
        definition=_definition(node, proof, verification, missing),
        proof=proof,
        verification=verification,
        missing=missing,
    )
