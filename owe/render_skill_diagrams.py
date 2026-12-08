"""Regenerate the demo's workflow images from the Mermaid documentation."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'docs' / 'OWE_SKILL_WORKFLOWS.md'
OUTPUT = ROOT / 'owe' / 'static' / 'skill-diagrams'
BLOCK = re.compile(r'^<!-- skill: ([a-z-]+) -->\n\n```mermaid\n(.*?)\n```$', re.M | re.S)
CONFIG = {
    'securityLevel': 'strict',
    'htmlLabels': False,
    'theme': 'base',
    'deterministicIds': True,
    'themeVariables': {
        'fontFamily': 'system-ui, sans-serif',
        'primaryColor': '#f1ecff',
        'primaryTextColor': '#21183b',
        'primaryBorderColor': '#c7b7e8',
        'lineColor': '#685a81',
        'edgeLabelBackground': '#ffffff',
    },
}


def load_workflows():
    workflows = BLOCK.findall(SOURCE.read_text(encoding='utf-8'))
    if not workflows or len(dict(workflows)) != len(workflows):
        raise ValueError(f'Missing or duplicate skill workflow markers in {SOURCE}')
    return dict(workflows)


def source_digest(source):
    return sha256(source.encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mmdc', default='mmdc', help='path to Mermaid CLI')
    parser.add_argument('--puppeteer-config', type=Path, help='optional browser configuration for Mermaid CLI')
    args = parser.parse_args()
    workflows = load_workflows()
    with TemporaryDirectory() as temporary:
        directory = Path(temporary)
        source = directory / 'workflows.md'
        source.write_text('\n\n'.join(f'```mermaid\n{body}\n```' for body in workflows.values()) + '\n',
                          encoding='utf-8')
        config = directory / 'mermaid.json'
        config.write_text(json.dumps(CONFIG), encoding='utf-8')
        command = [args.mmdc, '-i', str(source), '-o', str(directory / 'rendered.md'), '-c', str(config),
                   '--jobs', '2']
        if args.puppeteer_config:
            command.extend(('-p', str(args.puppeteer_config)))
        subprocess.run(command, check=True)
        rendered = (directory / 'rendered.md').read_text(encoding='utf-8')
        filenames = re.findall(r'\]\((\./[^()\s]+\.svg)\)', rendered)
        if len(filenames) != len(workflows):
            raise ValueError(f'Expected {len(workflows)} rendered diagrams, got {len(filenames)}')
        OUTPUT.mkdir(parents=True, exist_ok=True)
        for (name, body), filename in zip(workflows.items(), filenames):
            svg = (directory / filename).read_text(encoding='utf-8')
            (OUTPUT / f'{name}.svg').write_text(f'<!-- Mermaid source SHA-256 {source_digest(body)} -->\n{svg}\n',
                                               encoding='utf-8')


if __name__ == '__main__':
    main()
