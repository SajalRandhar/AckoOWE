import json
from collections.abc import Callable
from pathlib import Path

VERSION = 'pulse-classification-1'
INSTRUCTIONS = Path(__file__).with_name('instructions.md').read_text()


def classify(examples: dict[str, str], paths: dict[str, tuple], complete: Callable[[str, str], str]) -> dict[str, str]:
    choices = {id_: [group.label for group in path] for id_, path in paths.items()}
    prompt = json.dumps({'allowed_paths': choices, 'examples': examples}, ensure_ascii=False)
    try:
        result = json.loads(complete(INSTRUCTIONS, prompt))
    except (TypeError, json.JSONDecodeError):
        raise ValueError('The model returned invalid cluster assignments. The previous snapshot is still saved.') from None
    if not isinstance(result, dict) or result.keys() != examples.keys() or any(
        not isinstance(label, str) or label not in choices for label in result.values()
    ):
        raise ValueError('The model returned incomplete or unsupported cluster assignments. The previous snapshot is still saved.')
    return result
