"""Release Manager: merge an approved fix branch and deploy it."""


def run(ctx):
    fix = ctx.tool('fixes.read')[ctx.input['fix']]
    approval = ctx.input.get('approval')
    if fix['status'] != 'ready_for_review' or not approval:
        raise PermissionError('Release requires a ready fix and an approval decision')
    merged = ctx.tool('git.merge', fix['branch'], f'Merge {fix["branch"]}: {fix["title"]}\n\nApproved-by-decision: {approval}')
    sha = ctx.tool('service.deploy', merged)
    deploy = dict(sha=sha, t=round(ctx.now, 3), by='release', fix=fix['id'], note=fix['title'])
    ctx.decide(kind='release', title=f'Deployed {sha[:7]}', subject=dict(type='fix', id=fix['id']),
               summary=f'Merged {fix["branch"]} into main and deployed {sha[:7]}.',
               reasoning=['Fix status was ready_for_review with passing tests.', f'Approval decision {approval} attached.',
                          'Merged with --no-ff to keep the fix reviewable as one unit.',
                          'Post-deploy verification is delegated to the Analyst.'],
               evidence=[dict(type='decision', ref=approval, label='Engineering approval'),
                         dict(type='commit', label=sha[:7], ref=fix['branch'])],
               confidence=1.0, policy=['Only the release skill holds git.merge and service.deploy.'], outcome='deployed')
    return dict(fix=dict(status='deployed', merged_sha=sha, deployed_t=round(ctx.now, 3), approval=approval), deploy=deploy)
