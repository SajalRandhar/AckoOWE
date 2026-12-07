import hashlib
import re
from pathlib import Path
from subprocess import SubprocessError
from time import monotonic

from integrations.git_discovery import GitSnapshot


SOURCE_TYPES = ('.py', '.ts', '.tsx', '.js', '.jsx', '.java', '.kt', '.go', '.rb', '.cs', '.scala', '.sql', '.rs')
STOP_WORDS = {'what', 'where', 'when', 'that', 'with', 'should', 'which', 'this', 'their', 'show', 'check', 'file',
              'look', 'next', 'have', 'from', 'could', 'trace', 'evidence', 'find', 'would', 'customers', 'customer'}
SECRET = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{25,}|sk-[A-Za-z0-9_-]{20,})\b')


def terms(text):
    split = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', text)
    return {word.rstrip('s') for word in re.findall(r'[a-z0-9]{4,}', split.casefold())} - STOP_WORDS


def pasted_source(name, code):
    if (not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,120}', name)
            or not isinstance(code, str) or not code.strip() or len(code.encode('utf-8')) > 24_000 or '\0' in code):
        raise ValueError('Provide a filename and up to 24 KB of text code.')
    if SECRET.search(code):
        raise ValueError('Remove credentials from the attached code before sending it.')
    digest = hashlib.sha256(code.encode()).hexdigest()[:12]
    return {'label': name, 'source': f'{name}:1–{len(code.splitlines())} · attachment {digest}', 'code': code}


def inspect_checkout(root, prompt):
    keywords = terms(prompt)
    if not keywords:
        return [], 'Add a function, filename, or event to narrow the Git search.'
    try:
        snapshot = GitSnapshot.open(root)
        inventory = [(path, oid) for path, oid in snapshot.inventory(SOURCE_TYPES)
                     if not any(part.startswith('.') or part in {'vendor', 'node_modules', 'dist', 'secrets', 'credentials'}
                                for part in Path(path).parts)]
    except (OSError, SubprocessError, ValueError):
        return [], 'The configured Git checkout could not be read.'

    inventory.sort(key=lambda item: (-len(terms(item[0]) & keywords), item[0]))
    hits = []
    files_read = 0
    deadline = monotonic() + 6
    for path, oid in inventory[:24]:
        if monotonic() >= deadline:
            break
        try:
            source = snapshot.text(oid)
        except (OSError, SubprocessError, UnicodeError):
            continue
        files_read += 1
        if SECRET.search(source):
            continue
        lines = source.splitlines()
        if not lines:
            continue
        relevant = [len(terms(line) & keywords) for line in lines]
        center = max(range(len(lines)), key=relevant.__getitem__)
        score = relevant[center] * 2 + len(terms(path) & keywords)
        if score:
            start, end = max(0, center - 9), min(len(lines), center + 16)
            code = '\n'.join(f'{number}: {line}' for number, line in enumerate(lines[start:end], start + 1))[:3000]
            hits.append((score, path, {'label': path, 'source': f'{path}:{start + 1}–{end} @ {snapshot.commit}', 'code': code}))
    hits.sort(key=lambda hit: (-hit[0], hit[1]))
    if hits:
        return [hit[2] for hit in hits[:4]], f'Searched {files_read} files at Git commit {snapshot.commit[:12]}.'
    return [], f'Searched {files_read} files at Git commit {snapshot.commit[:12]}. No relevant excerpts matched. Share the filename, function, or event to narrow the search.'
