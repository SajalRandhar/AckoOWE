import ast
import re
from dataclasses import dataclass

from core.contracts import Stage


@dataclass(frozen=True)
class Candidate:
    score: int
    entry: str
    stages: tuple[Stage, ...]
    dependencies: tuple[dict, ...]
    transitions: tuple[tuple[str, str], ...]
    outcomes: tuple[str, ...]
    branches: tuple[dict, ...]


def literal(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def target(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f'{node.value.id}.{node.attr}'
    return ''


def candidates(source: str, path: str, intent: str, binding: tuple[str, str] | None = None,
               *, allow_unscored: bool = False) -> list[Candidate]:
    functions = {n.name: n for n in ast.parse(source).body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    terms = set(re.findall(r'[a-z0-9]+', intent.lower()))
    matches = []
    for fn in functions.values():
        for decorator in fn.decorator_list:
            if not isinstance(decorator, ast.Call) or not decorator.args:
                continue
            call = target(decorator.func)
            route = literal(decorator.args[0])
            if not route or not route.startswith('/') or not re.fullmatch(r'(routes|router|app)\.(get|post|put|patch)', call):
                continue
            if binding is not None and (fn.name, route) != binding:
                continue
            score = 1 if binding is not None else len(terms & set(re.findall(r'[a-z0-9]+', f'{path} {route} {fn.name}'.lower())))
            if not score and not allow_unscored:
                continue
            stages = []
            alternatives = []
            branches = []
            refs = [{'kind': 'Entry API', 'label': f"{call.split('.')[1].upper()} {route}",
                     'ref': f'{path}:{decorator.lineno}', 'function': fn.name}]

            def inspect(current, ancestors):
                if current.name in ancestors or len(ancestors) >= 10:
                    return False
                for statement in current.body:
                    if isinstance(statement, ast.If) and current is fn and stages and not alternatives:
                        branch = statement.body[0] if len(statement.body) == 1 else None
                        test = statement.test
                        if not isinstance(branch, ast.Return) or statement.orelse or not isinstance(test, (ast.Name, ast.Attribute)):
                            return False
                        call = branch.value
                        name = target(call.func) if isinstance(call, ast.Call) else ''
                        if name not in functions:
                            return False
                        count = len(stages)
                        prefix = tuple(stages)
                        if not inspect(functions[name], ancestors | {current.name}) or len(stages) == count:
                            return False
                        alternatives.append(prefix + tuple(stages[count:]))
                        branches.append({'from': prefix[-1].id, 'to': stages[count].id, 'condition': ast.unparse(test),
                                         'ref': f'{path}:{statement.lineno}'})
                        del stages[count:]
                        continue
                    if not isinstance(statement, (ast.Expr, ast.Assign, ast.AnnAssign, ast.Return, ast.Pass)):
                        return False
                    value = getattr(statement, 'value', None)
                    value = value.value if isinstance(value, ast.Await) else value
                    if isinstance(value, ast.Call):
                        arguments = [*value.args, *(keyword.value for keyword in value.keywords)]
                        if any(isinstance(part, ast.Call) for arg in arguments for part in ast.walk(arg)):
                            return False
                        name = target(value.func)
                        arg = literal(value.args[0]) if value.args else None
                        ref = f'{path}:{value.lineno}'
                        if name == 'emit' and arg and re.fullmatch(r'[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+', arg):
                            stages.append(Stage(arg, arg.replace('.', ' ').replace('_', ' ').capitalize(),
                                                f'Look for a correlated {arg} event.', ref, current.name))
                        elif name in functions:
                            refs.append({'kind': 'Handler call', 'label': name, 'ref': ref, 'function': current.name})
                            if not inspect(functions[name], ancestors | {current.name}):
                                return False
                        elif name in {'api.get', 'api.post', 'api.put', 'api.patch'} and arg and arg.startswith('/'):
                            refs.append({'kind': 'Outbound API', 'label': f"{name.split('.')[1].upper()} {arg}", 'ref': ref, 'function': current.name})
                        elif name == 'db.execute' and arg:
                            tables = re.findall(r'\b(?:INTO|FROM|UPDATE|JOIN)\s+([A-Za-z_][A-Za-z0-9_.]*)', arg, re.I)
                            refs.extend({'kind': 'Database reference', 'label': table, 'ref': ref, 'function': current.name} for table in tables)
                        else:
                            return False
                    elif value and any(isinstance(part, ast.Call) for part in ast.walk(value)):
                        return False
                    if isinstance(statement, ast.Return):
                        break
                return True

            if inspect(fn, set()) and len(stages) > 1 and len({stage.id for stage in stages}) == len(stages):
                paths = [stages, *alternatives]
                nodes = {stage.id: stage for branch in paths for stage in branch}
                edges = dict.fromkeys((a.id, b.id) for branch in paths for a, b in zip(branch, branch[1:]))
                outcomes = tuple(dict.fromkeys(branch[-1].id for branch in paths))
                matches.append(Candidate(score, fn.name, tuple(nodes.values()), tuple(refs), tuple(edges), outcomes, tuple(branches)))
    return matches
