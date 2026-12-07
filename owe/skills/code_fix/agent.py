"""Code-Fix Agent: learn the fix from Git history, prove it with tests, open a branch.

The agent never invents code. It finds the commit that changed the suspect symbol in the
suspect function, takes the lines that commit removed or changed, and re-applies the
minimal inverse to today's code. The regression test is cloned from the repository's own
nearest test and parametrised with the failing production segment.
"""
from __future__ import annotations

import ast
import re

SEG_KW = {'payment_method': lambda v, o: f"payment_method='{v}'",
          'add_ons': lambda v, o: f"add_ons={max([x.add_ons for x in o] or [3])}",
          'kyc_status': lambda v, o: f"kyc_status='{v}'"}


def fn_range(src, name):
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node.lineno, node.end_lineno
    return None


def hunks(diff_text):
    out, cur = [], None
    for line in diff_text.splitlines():
        if line.startswith('@@'):
            m = re.match(r'@@ -(\d+)(?:,\d+)? \+(\d+)', line)
            cur = dict(old=int(m.group(1)), new=int(m.group(2)), lines=[])
            out.append(cur)
        elif cur is not None and line[:1] in ' +-' and not line.startswith(('+++', '---')):
            cur['lines'].append(line)
    return out


def abstain(ctx, fid, pid, reason, reasoning):
    ctx.decide(kind='fix', title=f'{fid}: abstained', subject=dict(type='problem', id=pid), summary=reason,
               reasoning=reasoning, evidence=[], confidence=0.0,
               policy=['The Code-Fix Agent proposes only patches learned from repository history and proven by tests.'],
               outcome='abstained')
    return dict(fix=dict(id=fid, problem=pid, status='abstained', abstain_reason=reason, title='No safe automatic patch'))


def run(ctx):
    pid = ctx.input['problem']
    p = ctx.tool('problems.read')[pid]
    fid = f'F-{len(ctx.tool("fixes.read")) + 1:03d}'
    rc = p.get('root_cause')
    git = lambda *a: ctx.tool('git.read', *a)
    if not rc:
        return abstain(ctx, fid, pid, 'No code-level root cause to work from.', ['Problem class is not a code defect.'])
    file, fn = rc['file'], rc['fn']
    base = git('rev-parse', 'main').strip()
    current = git('show', f'main:{file}')
    reasoning = [f'Root cause from Analyst {pid}: {rc["kind"].replace("_", " ")} in {fn}() at {file}:{rc["line"]}.']
    if rc['kind'] == 'dead_end':
        symbols = rc['missing']
        reasoning.append(f'Sibling {rc["sibling"]["fn"]}() publishes {", ".join(symbols)}; {fn}() does not. Search history for that symbol.')
    else:
        symbols = re.findall(r'\b[A-Z][A-Z0-9_]{2,}\b', rc.get('code', ''))
        reasoning.append(f'Failing line `{rc["code"]}` depends on {", ".join(symbols) or "no named constant"}.')
    if not symbols:
        return abstain(ctx, fid, pid, 'The failing line has no constant or removed call to learn from; an engineer must design the fix.', reasoning)
    symbol = symbols[0]

    # 1. Learn: which commit changed this symbol in this place?
    flag = '-S' if rc['kind'] == 'dead_end' else '-G'  # -S: added/removed; -G: any line touching it
    log = [ln.split('|', 4) for ln in git('log', flag, symbol, '--format=%H|%an|%ae|%aI|%s', '--', file).splitlines() if ln]
    reasoning.append(f'git log {flag} "{symbol}" -- {file}: {len(log)} commit(s) touched it.')
    intro, learned = None, None
    for sha, author, email, when, subject in log:
        try:
            before = git('show', f'{sha}^:{file}')
        except Exception:
            continue
        after = git('show', f'{sha}:{file}')
        if rc['kind'] == 'dead_end':
            rb, ra = fn_range(before, fn), fn_range(after, fn)
            if not rb or not ra:
                continue
            old_fn = before.splitlines()[rb[0] - 1:rb[1]]
            new_fn = after.splitlines()[ra[0] - 1:ra[1]]
            if any(symbol in ln for ln in old_fn) and not any(symbol in ln for ln in new_fn):
                idx = next(i for i, ln in enumerate(old_fn) if symbol in ln)
                anchor = next(old_fn[j] for j in range(idx - 1, -1, -1) if old_fn[j].strip())
                intro, learned = (sha, author, email, when, subject), dict(kind='reinsert', line=old_fn[idx], anchor=anchor)
                break
        else:
            diff = git('show', sha, '--format=', '-U2', '--', file)
            for h in hunks(diff):
                rem = [ln[1:] for ln in h['lines'] if ln.startswith('-') and symbol in ln]
                add = [ln[1:] for ln in h['lines'] if ln.startswith('+') and symbol in ln]
                if rem and add and any(a.strip() == c.strip() for a in add for c in current.splitlines()):
                    intro, learned = (sha, author, email, when, subject), dict(kind='replace', old=rem[0], new=add[0])
                    break
            if intro:
                break
    if not intro:
        return abstain(ctx, fid, pid, f'No commit in history explains the change to {symbol}.', reasoning)
    sha, author, email, when, subject = intro
    intro_diff = git('show', sha, '--format=', '-U3', '--', file)
    reasoning.append(f'Introducing commit {sha[:7]} “{subject}” by {author} on {when[:10]}.')

    # 2. Patch today's code with the minimal inverse
    lines = current.splitlines()
    if learned['kind'] == 'reinsert':
        lo, hi = fn_range(current, fn)
        anchor = learned['anchor'].strip()
        pos = max((i for i in range(lo - 1, hi) if lines[i].strip() == anchor), default=None)
        if pos is None:
            return abstain(ctx, fid, pid, 'The anchor line no longer exists in today\'s code; the change is not a safe re-insert.', reasoning)
        indent = lines[pos][:len(lines[pos]) - len(lines[pos].lstrip())]
        lines.insert(pos + 1, indent + learned['line'].strip())
        change = f'Re-insert `{learned["line"].strip()}` after `{anchor}` in {fn}() — the line #{sha[:7]} removed.'
    else:
        pos = next(i for i, ln in enumerate(lines) if ln.strip() == learned['new'].strip())
        lines[pos] = learned['old']
        change = f'Restore `{learned["old"].strip()}` (changed to `{learned["new"].strip()}` in #{sha[:7]}).'
        nums = [float(x) for m in rc.get('samples', []) for x in re.findall(r'took ([\d.]+)s', m)]
        oldv = re.findall(r'=\s*([\d.]+)', learned['old'])
        if nums and oldv:
            headroom = float(oldv[0]) / max(nums)
            reasoning.append(f'Observed render times up to {max(nums):.1f}s; restored value {oldv[0]}s gives {headroom:.1f}× headroom.')
    patched = '\n'.join(lines) + '\n'
    reasoning.append(change)

    # 3. Regression test cloned from the repository's own tests
    test_files = [f for f in git('ls-tree', '-r', '--name-only', 'main', 'tests').split() if f.split('/')[-1].startswith('test_')]
    target_fn = rc['sibling']['fn'] if rc['kind'] == 'dead_end' else fn
    template, tfile = None, None
    for tf in test_files:
        src = git('show', f'main:{tf}')
        tree = ast.parse(src)
        for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
            for m in [n for n in cls.body if isinstance(n, ast.FunctionDef)]:
                body = ast.get_source_segment(src, m)
                if f'.{target_fn}(' in body and (rc['kind'] != 'dead_end' or symbol in body):
                    template, tfile, tsrc, tcls = (m, body), tf, src, cls
                    break
            if template:
                break
        if template:
            break
    if not template:
        return abstain(ctx, fid, pid, f'No existing test exercises {target_fn}() to learn a regression test from.', reasoning)
    orders = ctx.tool('orders.read')
    seg_orders = [orders[i] for i in p['affected'][:50] if i in orders]
    seg = p.get('segment') or {}
    kw = SEG_KW.get(seg.get('dim'), lambda v, o: '')(seg.get('value'), seg_orders)
    body = template[1].replace(f'def {template[0].name}(', f'def test_regression_{pid.lower().replace("-", "_")}_{fn}(', 1)
    if rc['kind'] == 'dead_end':
        body = body.replace(f'.{target_fn}(', f'.{fn}(')
    else:
        nums = [float(x) for m in rc.get('samples', []) for x in re.findall(r'took ([\d.]+)s', m)]
        if nums:
            body = re.sub(r'render_seconds=[\d.]+', f'render_seconds={max(nums):.1f}', body)
    if kw:
        body = body.replace('order()', f'order({kw})')
    test_src_lines = tsrc.splitlines()
    insert_at = tcls.end_lineno
    new_test = '\n    ' + body  # get_source_segment drops only the first line's indent
    test_patched = '\n'.join(test_src_lines[:insert_at] + new_test.splitlines() + test_src_lines[insert_at:]) + '\n'
    reasoning.append(f'Regression test cloned from {tfile}::{template[0].name} and parametrised with the production segment ({kw or "no segment"}).')

    # 4. Prove it: test fails before the patch, everything passes after
    branch = f'owe/fix-{pid.lower()}'
    wt = ctx.tool('git.worktree', branch)
    ctx.tool('files.write', wt / tfile, test_patched)
    before = ctx.tool('tests.run', wt)
    ctx.tool('files.write', wt / file, patched)
    after = ctx.tool('tests.run', wt)
    reproduced = not before['ok'] and any('regression' in f for f in before['failed'])
    reasoning.append(f'Before patch: {before["total"] - len(before["failed"])}/{before["total"]} pass — new test '
                     f'{"fails (bug reproduced)" if reproduced else "did not fail"}.')
    reasoning.append(f'After patch: {after["total"] - len(after["failed"])}/{after["total"]} pass.')
    if not after['ok']:
        return abstain(ctx, fid, pid, 'Patched code failed the test suite.', reasoning)
    pr = re.search(r'#\d+', subject)
    ref = pr.group(0) if pr else sha[:7]
    title = (f'{fn}(): restore {symbol} dropped in {ref}' if rc['kind'] == 'dead_end'
             else f'Restore {symbol} changed in {ref}')
    msg = (f'fix({file.split("/")[-1][:-3]}): {title}\n\n{change}\n\nOWE-Problem: {pid}\nLearned-from: {sha[:12]} {subject}\n'
           f'Regression-test: {tfile}::test_regression_{pid.lower().replace("-", "_")}_{fn}\n')
    commit = ctx.tool('git.commit', wt, msg)
    diff = git('diff', 'main', branch)
    conf = 0.92 if reproduced else 0.7
    fix = dict(id=fid, problem=pid, status='ready_for_review', title=title, branch=branch, base=base, commit=commit,
               file=file, fn=fn, change=change, diff=diff, message=msg,
               introducing=dict(sha=sha, author=author, email=email, date=when, subject=subject, diff=intro_diff),
               learned=learned, test_file=tfile, tests=dict(before=before, after=after, reproduced=reproduced),
               risk=dict(files=2, lines_changed=sum(1 for ln in diff.splitlines() if ln[:1] in '+-' and not ln.startswith(('+++', '---')))),
               confidence=dict(score=conf, level='high' if conf >= .8 else 'medium'), created_t=round(ctx.now, 3))
    ctx.decide(kind='fix', title=f'{fid}: {title}', subject=dict(type='problem', id=pid),
               summary=f'Branch {branch} @ {commit[:7]}: {change}',
               reasoning=reasoning,
               evidence=[dict(type='commit', label=f'{sha[:7]} {subject}', ref=f'{author} · {when[:10]}'),
                         dict(type='code', label=f'{fn}()', ref=f'{file}:{rc["line"]}@{base[:7]}'),
                         dict(type='tests', label=f'{after["total"]} tests passing', ref=f'reproduced={reproduced}')],
               confidence=conf,
               alternatives=[dict(option=f'git revert {sha[:7]}', why_not='Reverts unrelated work in the same commit (e.g. the duplicate-webhook guard).'),
                             dict(option='Hot-patch production config', why_not='Bypasses review and leaves the code wrong.')],
               policy=['Branch only: merging and deploying need a named engineering approval (release skill).'],
               outcome='ready_for_review')
    return dict(fix=fix)
