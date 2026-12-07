import hashlib
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


GIT_ENV = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
GIT_ENV.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0', GIT_NO_REPLACE_OBJECTS='1')


def git(root: Path, *args: str) -> bytes:
    return subprocess.run(
        ['git', '--no-pager', '-c', 'core.hooksPath=/dev/null', '-C', str(root), *args],
        env=GIT_ENV, capture_output=True, timeout=5, check=True,
    ).stdout


@dataclass(frozen=True)
class GitSnapshot:
    root: Path
    commit: str

    @classmethod
    def open(cls, root: Path):
        if Path(os.fsdecode(git(root, 'rev-parse', '--show-toplevel').strip())).resolve() != root.resolve():
            raise ValueError('Discovery requires the registered checkout root.')
        revision = git(root, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
        if not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', revision):
            raise ValueError('A full Git commit could not be established.')
        return cls(root, revision)

    def inventory(self, suffixes: tuple[str, ...] = ('.py',)) -> list[tuple[str, str]]:
        eligible = []
        entries = git(self.root, 'ls-tree', '-rlz', self.commit).split(b'\0')
        for entry in entries:
            if not entry:
                continue
            meta, name = entry.split(b'\t', 1)
            mode, kind, oid, size = meta.decode().split()
            path = name.decode(errors='replace')
            if kind == 'blob' and mode in {'100644', '100755'} and int(size) <= 120_000 and path.endswith(suffixes):
                eligible.append((path, oid))
        return eligible

    def text(self, object_ref: str) -> str:
        return git(self.root, 'cat-file', 'blob', object_ref).decode()


def demo_repository(source: Path, runtime: Path) -> Path:
    files = [(file.name, file.read_bytes()) for file in sorted(source.iterdir()) if file.is_file() and file.suffix in {'.py', '.json'}]
    digest = hashlib.sha256(repr(files).encode()).hexdigest()[:12]
    runtime = runtime / 'git-fixtures'
    runtime.mkdir(parents=True, exist_ok=True)
    root = runtime / f'{source.parent.name}-{digest}'
    if (root / '.git').is_dir():
        return root
    with tempfile.TemporaryDirectory(dir=runtime) as temporary:
        working = Path(temporary) / 'fixture'
        working.mkdir()
        for name, content in files:
            (working / name).write_bytes(content)
        git(working, 'init', '-q')
        git(working, 'add', '--', *(name for name, _ in files))
        git(working, '-c', 'user.name=OWE Fixture', '-c', 'user.email=owe@example.invalid', '-c', 'commit.gpgsign=false',
            'commit', '-qm', 'Synthetic checkout service and observations')
        try:
            working.rename(root)
        except OSError:
            if not (root / '.git').is_dir():
                raise
    return root
