"""Compose per-node verification and recovery cURLs from pinned code + the host registry.

Rules the composer lives by:

* The route is a code fact, read at a pinned commit (`file:line@sha` evidence).
* The host is an infrastructure fact, read from the kubernetes repo's branches
  (prod branch by default, other environments recorded as alternates).
* A verification curl must be a *passive* read probe: the handler it calls may
  not emit, publish or touch a mutating adapter. A "details" endpoint that
  reconciles or fires callbacks is a dangerous GET and never qualifies.
* A recovery curl comes from the owning service if it exposes one, else from
  the internal ops console — always tagged candidate-tier, because the binding
  to the deployed ops path is not verified until Journey Manager sign-off.
* cURLs are documentation: nothing in the platform executes them. `{order_id}`
  and `$OWE_TOKEN` stay explicit placeholders; nothing is guessed. When the
  service's own code declares the token-issuing route, the curl's note names
  it with pinned `file:line@sha` evidence — the platform never calls it.
"""
from __future__ import annotations

import ast
import json
import re
import shlex

from owe.discovery.connectors.deployments import host_for

MUTATING = {'emit', 'publish', 'gateway', 'ledger', 'renderer', 'comms', 'policy_store'}
OPS_SERVICE = 'acko-ops-console'


def _passive(fn: ast.FunctionDef) -> bool:
    """True when the handler body never calls a mutating adapter."""
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if isinstance(f, ast.Name) and f.id in MUTATING:
            return False
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in MUTATING:
            return False
    return True


def _idempotent_hint(fn: ast.FunctionDef) -> int | None:
    for node in ast.walk(fn):
        if isinstance(node, (ast.If, ast.Return)):
            src = ast.unparse(node) if hasattr(ast, 'unparse') else ''
            if 'already_' in src or 'exists(' in src:
                return node.lineno
    return None


def _status_states(tree: ast.Module) -> set[str]:
    # The service status contract declares which state records a probe can read.
    states = set()
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Dict):
            continue
        if any(isinstance(target, ast.Name) and target.id == 'STATE_TABLES' for target in node.targets):
            states.update(key.value for key, value in zip(node.value.keys, node.value.values)
                          if isinstance(key, ast.Constant) and isinstance(key.value, str)
                          and isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value)
    return states


def scan_routes(read, sha: str, prefix: str = 'service/') -> list[dict]:
    """All @route handlers in a repository at a pinned commit, with the facts the composer needs."""
    routes = []
    files = [f for f in read('ls-tree', '-r', '--name-only', sha).split()
             if f.startswith(prefix) and f.endswith('.py')]
    for f in files:
        try:
            tree = ast.parse(read('show', f'{sha}:{f}'))
        except (SyntaxError, RuntimeError):
            continue
        states = _status_states(tree)
        status_routes = []
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            for dec in node.decorator_list:
                if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name) and dec.func.id == 'route'):
                    continue
                consts = [a.value for a in dec.args if isinstance(a, ast.Constant)]
                if len(consts) < 2 or not all(isinstance(arg, str) for arg in consts[:2]):
                    continue
                method, path = consts[0].upper(), consts[1]
                args = node.args
                positional = args.posonlyargs + args.args
                required = [arg.arg for arg in positional[:len(positional) - len(args.defaults)]]
                required += [arg.arg for arg, default in zip(args.kwonlyargs, args.kw_defaults) if default is None]
                route = dict(method=method, path=path, fn=node.name, file=f, line=node.lineno,
                             required=required,
                             doc=(ast.get_docstring(node) or '').strip(),
                             passive=_passive(node), idempotent_line=_idempotent_hint(node))
                if states and method == 'GET' and route['passive'] and 'status' in path.lower():
                    if any(isinstance(ref, ast.Name) and ref.id == 'STATE_TABLES' for ref in ast.walk(node)):
                        route['status_states'] = sorted(states)
                    status_routes.append(route)
                routes.append(route)
        # A dedicated status module can declare one status route beside its state contract.
        if len(status_routes) == 1:
            status_routes[0]['status_states'] = sorted(states)
    return routes


def _path_fields(route: dict) -> list[str]:
    return re.findall(r'{([a-zA-Z_][a-zA-Z0-9_]*)}', route['path'])


def _parameters(route: dict, body: dict | None = None) -> list[dict]:
    fields = [
        dict(name=name, location='path', source=(
            'Resolve from the authorized case record through the status adapter using case_ref.'
            if name == 'order_id' else 'Requires a field mapping in the approved adapter binding.'))
        for name in _path_fields(route)
    ]
    fields += [dict(name=name, location='body', source='Pinned recovery action for this node.', value=value)
               for name, value in (body or {}).items()]
    fields.append(dict(name='OWE_TOKEN', location='authorization',
                       source='Operator-managed credential from the approved environment secret store.'))
    return fields


def _curl(method: str, url: str, body: dict | None = None) -> str:
    parts = ['curl', '--fail', '--silent', '--show-error', '--retry', '0',
             '--connect-timeout', '3', '--max-time', '8', '--globoff']
    if method != 'GET':
        parts.extend(['-X', method])
    parts.append('-H "Authorization: Bearer ${OWE_TOKEN:?Set OWE_TOKEN}"')
    if body is not None:
        parts.extend(["-H 'Content-Type: application/json'",
                      '--data ' + shlex.quote(json.dumps(body, sort_keys=True))])
    parts.append(shlex.quote(url))
    return ' '.join(parts)


def _tier(*parts: str) -> str:
    """A curl is only as trusted as its weakest fact: gap > fixture/candidate > code-verified."""
    if any(p == 'gap' for p in parts):
        return 'gap'
    if any(p in ('candidate', 'fixture') for p in parts):
        return 'candidate'
    return 'code-verified'


def _alternates(registry: dict, service: str, primary_env: str) -> list[dict]:
    """Other environments the service is deployed on: recorded, never used in the curl."""
    svc = (registry or {}).get('services', {}).get(service) or {}
    return [dict(env=env, host=e['host'], branch=e.get('branch')) for env, e in svc.items()
            if env != primary_env]


def _token_source(routes: list[dict], sha: str) -> str:
    """Where the $OWE_TOKEN placeholder would come from, if the code names it.

    Only a route the repository actually declares counts — the composer never
    guesses a token endpoint. A service with none keeps the placeholder and the
    deployed-binding gap it implies.
    """
    tok = next((r for r in routes if r['method'] == 'POST' and 'auth/token' in r['path']), None)
    if not tok:
        return ''
    return (f' $OWE_TOKEN: issued by POST {tok["path"]} ({tok["file"]}:{tok["line"]}@{sha[:7]}), '
            'scoped and short-lived; the platform names it, never calls it.')


def compose_verification(state_id: str, routes: list[dict], registry: dict, service: str, sha: str) -> dict | None:
    """The node's read-only status probe as a complete curl (documentation only)."""
    probe = next((r for r in routes if r['method'] == 'GET' and r['passive']
                  and state_id in r.get('status_states', ())), None)
    if not probe:
        return dict(value=None, tier='gap', method=None, path=None, host=None,
                    note='No passive status route declares coverage for this state at the pinned commit.')
    parameters = _parameters(probe)
    if set(probe.get('required', ())) - set(_path_fields(probe)):
        return dict(value=None, tier='gap', note='Status route requires additional unbound inputs.')
    host = host_for(registry or {}, service)
    if not host:
        return dict(value=None, tier='gap', method='GET', path=probe['path'], host=None,
                    route_evidence=f"{probe['file']}:{probe['line']}@{sha[:7]}",
                    note=f'Probe route exists ({probe["path"]}) but the host registry has no host for {service}. '
                         'Run the infrastructure scan or verify the deployment binding.')
    tier = _tier('fixture' if host['tier'] == 'fixture' else 'infra')
    return dict(value=_curl('GET', f"https://{host['host']}{probe['path']}"),
                tier=tier, method='GET', path=probe['path'], host=host['host'], host_env=host['env'],
                parameters=parameters, runtime_verified=False,
                host_tier=host['tier'], host_evidence=f"{host.get('file')}@{host.get('branch')}",
                host_alternates=_alternates(registry or {}, service, host['env']),
                route_evidence=f"{probe['file']}:{probe['line']}@{sha[:7]}",
                note='Passive probe at a pinned commit. Documentation only: run it after binding verification.'
                     + _token_source(routes, sha))


def compose_recovery(state_id: str, guardrail: dict, service_routes: list[dict], ops_routes: list[dict],
                     registry: dict, service: str, sha: str, *, ops_sha: str | None = None) -> dict | None:
    """The action that un-sticks a run at this node, as a curl the platform never executes.

    Hunt scope (v1): the owning service first; if it exposes no re-send endpoint, the
    internal ops console — tagged candidate-tier until its deployment binding is verified.
    """
    g = guardrail or {}
    action = g.get('action')
    if not action or not str(action).startswith('resend:'):
        return dict(value=None, tier='gap', method=None, path=None, host=None,
                    note=g.get('reason') or 'No internal command re-sends this step; a person recovers it.')
    topic = str(action).split(':', 1)[1]
    own = [r for r in service_routes if r['method'] != 'GET' and topic in (r['doc'] + r['fn'])]
    source_repo, route, route_tier = None, None, None
    if own:
        source_repo, route, route_tier = 'owning service', own[0], 'code-verified'
    else:
        ops = [r for r in ops_routes if 'republish' in r['path'].lower()]
        if ops:
            source_repo, route, route_tier = OPS_SERVICE, ops[0], 'candidate'
    if not route:
        return dict(value=None, tier='gap', method=None, path=None, host=None, topic=topic,
                    note=f'No endpoint found to re-send “{topic}” in the owning service or the ops console. '
                         'Hunt wider or leave recovery to a person.')
    body_fields = set(route.get('required', ())) - set(_path_fields(route))
    if body_fields not in ({'step'}, {'topic'}):
        return dict(value=None, tier='gap', note='Recovery route requires an unverified request contract.')
    body = {next(iter(body_fields)): topic}
    via_ops = source_repo == OPS_SERVICE
    target_service = OPS_SERVICE if via_ops else service
    route_sha = (ops_sha or 'unbound') if via_ops else sha
    host = host_for(registry or {}, target_service)
    if not host:
        return dict(value=None, tier='gap', method=route['method'], path=route['path'], host=None, topic=topic,
                    route_evidence=f"{route['file']}:{route['line']}@{route_sha[:7]}", source=source_repo,
                    note=f'Re-send endpoint exists but the host registry has no host for {source_repo}.')
    tier = _tier(route_tier, 'fixture' if host['tier'] == 'fixture' else 'infra')
    return dict(value=_curl(route['method'], f"https://{host['host']}{route['path']}", body=body),
                parameters=_parameters(route, body), runtime_verified=False, tier=tier, method=route['method'], path=route['path'], host=host['host'], host_env=host['env'],
                host_tier=host['tier'], host_evidence=f"{host.get('file')}@{host.get('branch')}",
                host_alternates=_alternates(registry or {}, target_service, host['env']),
                route_evidence=f"{route['file']}:{route['line']}@{route_sha[:7]}", source=source_repo, topic=topic,
                idempotent_line=route.get('idempotent_line'),
                note=(f'Re-sends “{topic}”. Documentation only; the platform never calls it. '
                      + ('Ops-console endpoint: candidate tier until the deployment binding is verified.'
                         if route_tier == 'candidate' else '')).rstrip()
                     + _token_source(ops_routes if via_ops else service_routes, route_sha))


def describe(curl: dict | None, label: str) -> str:
    c = curl or {}
    if c.get('value'):
        return f'{label}: {c["value"]}'
    return f'{label}: gap — {c.get("note") or "unbound"}'
