"""Host registry: which hostname each service is deployed on, per environment.

The platform never guesses a hostname. It reads them from the infrastructure
repository (kubernetes manifests) across **all branches** — each branch is one
environment's declaration. The scan is local and cached:

    python3 -m owe.discovery.connectors.deployments \\
        --clone /path/to/kubernetes --out .owe/host_registry.json

The cached file is local-only (never committed): it maps internal topology.
Without a cached scan the platform falls back to the fixture repository, and
every host it yields is labelled `origin: fixture` so curls built from it stay
candidate-tier until a live scan replaces it.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HOST_RE = re.compile(r'^\s*-?\s*host:\s*([A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9])\s*$', re.M)
NAME_RE = re.compile(r'^\s*name:\s*([A-Za-z0-9][\w.-]*)\s*$', re.M)
MAX_FILES_PER_BRANCH = 400
MAX_BRANCHES = 5000


def _git(repo: Path, *args: str) -> str:
    p = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, timeout=120)
    if p.returncode:
        raise RuntimeError(p.stderr.strip() or p.stdout.strip())
    return p.stdout


def branches(repo: Path) -> list[str]:
    out = _git(repo, 'for-each-ref', '--format=%(refname:short)', 'refs/heads', 'refs/remotes')
    seen = []
    for b in out.split():
        b = b.removeprefix('origin/')
        if b not in seen:
            seen.append(b)
    return seen[:MAX_BRANCHES]


def default_branch(repo: Path) -> str:
    try:
        out = _git(repo, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD').strip()
        return out.removeprefix('origin/') or 'master'
    except (RuntimeError, FileNotFoundError):
        bs = branches(repo)
        return next((b for b in ('main', 'master') if b in bs), bs[0] if bs else 'master')


def env_of(branch: str, is_default: bool) -> str:
    """Environment inferred from the branch name, exactly as infra teams name them."""
    b = branch.lower()
    if 'prod' in b or is_default:
        return 'prod'
    if 'uat' in b or 'stag' in b or 'stg' in b:
        return 'staging'
    return 'other'


def scan(repo: Path, repo_name: str = '', max_branches: int | None = None) -> dict:
    """Scan every branch for Ingress/Service hosts. Returns the registry dict."""
    repo = Path(repo)
    bs = branches(repo)
    if max_branches:
        bs = bs[:max_branches]
    dflt = default_branch(repo)
    services: dict[str, dict[str, dict]] = {}
    origin = f'live:{repo_name or repo.name}'
    for br in bs:
        env = env_of(br, br == dflt)
        try:
            files = [f for f in _git(repo, 'ls-tree', '-r', '--name-only', br).split()
                     if f.endswith(('.yaml', '.yml'))][:MAX_FILES_PER_BRANCH]
        except RuntimeError:  # branch pruned mid-scan: keep going
            continue
        for f in files:
            try:
                text = _git(repo, 'show', f'{br}:{f}')
            except RuntimeError:
                continue
            hosts = HOST_RE.findall(text)
            if not hosts or 'kind: Ingress' not in text and 'kind: Service' not in text:
                continue
            m = NAME_RE.search(text)
            service = m.group(1) if m else Path(f).stem
            services.setdefault(service, {}).setdefault(env,
                dict(host=hosts[0], hosts=sorted(set(hosts)), branch=br, file=f, tier='infra'))
    return dict(origin=origin, scanned_at=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                repo=repo_name or repo.name, branches_scanned=len(bs), services=services)


def fixture_registry(repo: Path) -> dict:
    reg = scan(repo, repo_name='acko-kubernetes (fixture)')
    reg['origin'] = 'fixture:acko-kubernetes'
    for svc in reg['services'].values():
        for e in svc.values():
            e['tier'] = 'fixture'
    return reg


def save(registry: dict, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(registry, indent=1, sort_keys=True))
    return path


def load(path: Path) -> dict:
    return json.loads(Path(path).read_text())


def host_for(registry: dict, service: str, env: str = 'prod') -> dict | None:
    """Prod host by default; alternates (staging/other) stay recorded on the node."""
    svc = (registry or {}).get('services', {}).get(service)
    if not svc:
        return None
    entry = svc.get(env) or svc.get('prod') or next(iter(svc.values()), None)
    if not entry:
        return None
    return dict(host=entry['host'], env=next(k for k, v in svc.items() if v is entry),
               branch=entry.get('branch'), file=entry.get('file'),
               tier='fixture' if str(registry.get('origin', '')).startswith('fixture') else 'infra',
               origin=registry.get('origin'))


class HostRegistry:
    """Cached view the engine hands to skills through the deployments.read tool."""

    def __init__(self, data: dict):
        self.data = data

    @classmethod
    def from_scan(cls, repo: Path, repo_name: str = '') -> 'HostRegistry':
        return cls(scan(repo, repo_name))

    @classmethod
    def from_fixture(cls, repo: Path) -> 'HostRegistry':
        return cls(fixture_registry(repo))

    @classmethod
    def from_file(cls, path: Path) -> 'HostRegistry':
        return cls(load(path))

    def host_for(self, service: str, env: str = 'prod') -> dict | None:
        return host_for(self.data, service, env)

    def view(self) -> dict:
        return self.data


def main(argv=None):
    ap = argparse.ArgumentParser(description='Scan a kubernetes repo (all branches) for service hosts.')
    ap.add_argument('--clone', required=True, help='path to the cloned infrastructure repository')
    ap.add_argument('--out', default='.owe/host_registry.json', help='output cache file (local-only, never commit)')
    ap.add_argument('--repo-name', default='', help='label, e.g. github.com/ackotech/kubernetes')
    a = ap.parse_args(argv)
    reg = scan(Path(a.clone).expanduser(), repo_name=a.repo_name)
    save(reg, Path(a.out).expanduser())
    print(f"scanned {reg['branches_scanned']} branches · {len(reg['services'])} services -> {a.out}")
    for svc, envs in sorted(reg['services'].items()):
        for env, e in sorted(envs.items()):
            print(f"  {svc:40s} {env:8s} {e['host']:44s} ({e['branch']}:{e['file']})")


if __name__ == '__main__':
    sys.exit(main())
