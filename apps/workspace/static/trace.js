const traceWorkspace = (() => {
  const root = document.getElementById('trace-content');
  if (matchMedia('(max-width: 1149px)').matches) document.querySelector('.trace-history').open = false;
  const escape = value => String(value).replace(/[&<>"']/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));
  let activeRun;
  let selectedId;
  let observer;

  const label = scope => scope.cluster_label || scope.reason;

  function heading(title, status, scope) {
    return `<div class="trace-heading"><div><p class="context">OWE Trace</p><h1 id="trace-heading">${escape(title)}</h1></div>
      <div class="actions">${status ? `<span class="trace-state">${escape(status)}</span>` : ''}
      ${scope && !scope.intent ? '<button class="secondary" data-return-pulse>Back to Pulse</button>' : '<a class="secondary" href="#home">Back to Home</a>'}</div></div>`;
  }

  function journeyPath(result) {
    const byId = new Map(result.stages.map(stage => [stage.id, stage]));
    const start = byId.get(result.entry_id);
    if (!start) return [];
    const next = new Map();
    for (const edge of result.transitions) {
      if (!next.has(edge.from)) next.set(edge.from, []);
      if (byId.has(edge.to)) next.get(edge.from).push(edge.to);
    }
    const visited = new Set([start.id]);
    const queue = [[start]];
    for (const path of queue) {
      const last = path.at(-1);
      if (last.id === result.outcome_id) return path;
      for (const id of next.get(last.id) || []) {
        if (visited.has(id)) continue;
        visited.add(id);
        queue.push([...path, byId.get(id)]);
      }
    }
    return [start];
  }

  function traceOverview(run) {
    const {scope, result} = run;
    const diagnosis = result.diagnosis;
    const warehouse = diagnosis?.warehouse;
    const path = journeyPath(result);
    const pairs = new Map(result.transitions.map(edge => [edge.from + ' ' + edge.to, edge]));
    const boundary = path.findIndex((stage, index) => {
      if (!index || !result.sample_cases) return false;
      const previous = path[index - 1];
      const edge = pairs.get(previous.id + ' ' + stage.id);
      const siblingCount = result.transitions.filter(transition => transition.from === previous.id).length;
      return siblingCount === 1 && edge && previous.observed_cases > edge.co_observed_cases;
    });
    const supportReport = result.repo_is_synthetic ? result.support_signals?.[0]?.summary : '';
    const problem = supportReport || diagnosis?.problem || scope.intent || scope.cluster_label || scope.reason;
    const location = boundary > 0
      ? `The first evidence gap is between ${path[boundary - 1].label.toLowerCase()} and ${path[boundary].label.toLowerCase()}.`
      : diagnosis?.status === 'Code hypothesis' ? diagnosis.location
      : path.length > 1 ? 'The code path is mapped. A failing step has yet to be verified.'
      : diagnosis?.status === 'Candidate located' ? 'Trace found a related implementation. The failing step still needs evidence.'
      : 'The failing step is still unknown.';
    const edge = boundary > 0 ? pairs.get(path[boundary - 1].id + ' ' + path[boundary].id) : null;
    const evidence = edge
      ? `${edge.co_observed_cases} of ${path[boundary - 1].observed_cases} cases with the previous state also show the next state.`
      : warehouse?.status === 'observed'
        ? `${warehouse.matching_tickets} support tickets matched the taxonomy terms in the selected period. Support data describes what was reported.`
        : '';
    const move = boundary > 0 ? path[boundary].proof : diagnosis?.next_step || 'Open Trace setup and add the owning service, route, or event.';
    const state = result.repo_is_synthetic ? 'Synthetic example'
      : boundary > 0 ? 'Evidence gap located'
      : diagnosis?.status === 'Code hypothesis' ? 'Working hypothesis'
      : 'Cause unverified';
    const keep = new Set([0, path.length - 1, boundary - 1, boundary].filter(index => index >= 0));
    for (let i = 0; keep.size < Math.min(5, path.length); i++) keep.add(i);
    const pathPreview = path.flatMap((stage, index) => keep.has(index) ? [{stage, index}] : []);
    return `<section class="trace-overview panel" aria-labelledby="trace-overview-heading">
      <div class="trace-overview-top"><h2 id="trace-overview-heading">What’s happening</h2>
      <span class="trace-overview-status">${escape(state)}</span></div>
      <p class="trace-overview-lead">${escape(problem)}</p>
      ${path.length > 1 ? `<div class="trace-overview-path"><h3>Journey in code</h3><ol>${pathPreview.map(({stage, index}, i) =>
        `${i && index > pathPreview[i - 1].index + 1 ? '<li class="trace-path-between">Other steps</li>' : ''}
        <li${index === boundary ? ' class="trace-path-gap"' : ''}>${escape(stage.label)}
        ${index === boundary ? '<small>Evidence gap</small>' : ''}</li>`).join('')}</ol></div>` : ''}
      <div class="trace-overview-findings">
        <div><h3>Where to look</h3><p>${escape(location)}</p>${evidence ? `<small>${escape(evidence)}</small>` : ''}</div>
        <div><h3>Next move</h3><p>${escape(move)}</p></div>
      </div>
      </section>`;
  }

  function productJourney(review, runId) {
    if (!review) return '';
    const labels = new Map(review.stages.map(stage => [stage.id, stage.label]));
    const sourceLink = (url, title) => url?.startsWith('https://github.com/ackotech/')
      ? `<a href="${escape(url)}" target="_blank" rel="noreferrer">${escape(title)}</a>` : escape(title);
    return `<section class="panel trace-product-journey" aria-labelledby="product-journey-heading">
      <div class="trace-journey-header"><div><h2 id="product-journey-heading">Product journey</h2>
      <p class="trace-caption">${escape(review.journey)} · Draft for review</p></div>
      <a class="secondary" href="/api/investigations/${escape(runId)}?format=journey-review" download="journey-review.json">Download draft</a></div>
      <dl class="trace-journey-bounds">
        <div><dt>Start</dt><dd>${escape(review.start || 'Start state still needs evidence')}</dd></div>
        <div><dt>End states in code</dt><dd>${escape(review.outcomes.join(' or ') || 'End states still need evidence')}</dd></div>
      </dl>
      ${review.stages.length ? `<h3>States and checks</h3><ol class="trace-journey-stages">${review.stages.map(stage => `<li>
        <strong>${sourceLink(stage.source, stage.label)}</strong><p>${escape(stage.check)}</p>
        ${stage.observed_cases != null ? `<small>${escape(stage.observed_cases)} observed cases</small>` : ''}</li>`).join('')}</ol>`
        : '<p>Trace could not resolve a supported code path. Add the owning repo, route, or event in Trace setup to map the states.</p>'}
      ${review.transitions.length ? `<details><summary>Transitions and branches</summary><ul>${review.transitions.map(edge =>
        `<li>${escape(labels.get(edge.from))} → ${escape(labels.get(edge.to))}
        ${review.branches.filter(branch => branch.from === edge.from && branch.to === edge.to)
          .map(branch => ` · ${sourceLink(branch.ref, branch.condition)}`).join('')}</li>`).join('')}</ul></details>` : ''}
      ${review.handoffs.length ? `<details><summary>API, handler, and database references</summary><ul>${review.handoffs.map(item =>
        `<li>${escape(item.kind)} · ${sourceLink(item.ref, item.label)}</li>`).join('')}</ul></details>` : ''}
      <details><summary>Timing and activation</summary><p>${escape(review.measurements.detail)}</p>
        <ul>${review.readiness.map(item => `<li>${escape(item)}</li>`).join('')}</ul></details>
      <p class="trace-caption">Mapped with Product Journey Mapper</p></section>`;
  }

  function clear() {
    activeRun = undefined;
    selectedId = undefined;
    observer?.disconnect();
  }

  function history(recent, before, selected) {
    const runs = recent?.slice(0, 20) || [];
    document.getElementById('trace-history-list').innerHTML = `${runs.length ? `<ul class="trace-run-list">${runs.map(run => `<li>
      <a href="#trace/${escape(run.id)}"${selected === run.id ? ' aria-current="page"' : ''}>${escape(label(run.scope))}
      <small>${run.parent_id ? 'Revision · ' : ''}${escape(({queued:'Queued', running:'Working', succeeded:'Ready', failed:'Stopped'})[run.status])}</small></a></li>`).join('')}</ul>`
        : recent ? '<p>No saved traces yet.</p>' : '<p role="status">Loading your traces…</p>'}
      ${before || recent?.length > 20 ? `<div class="actions">
        ${before ? '<button type="button" class="secondary" data-trace-before="">Latest</button>' : ''}
        ${recent?.length > 20 ? `<button type="button" class="secondary" data-trace-before="${escape(runs.at(-1).id)}">Older</button>` : ''}</div>` : ''}`;
  }

  function empty() {
    clear();
    root.innerHTML = `${heading('Trace')}<section class="panel trace-empty"><h2>Investigate a customer problem</h2>
      <p>Open a saved Trace from your history, <a href="#pulse">choose a problem in Pulse</a>, or <a href="#home/new-trace">describe a new problem</a>.</p></section>`;
  }

  function guide(scope, run) {
    const original = scope.intent || scope.reason;
    return `<details class="trace-guide"><summary>Trace setup</summary>
      <p>Refine the problem or guide the agent to a source.</p>
      <form class="trace-change-form" data-run="${escape(run?.id || '')}">
        <label>Customer problem<textarea name="intent" rows="3" minlength="12" maxlength="1200" required>${escape(original)}</textarea></label>
        <details ${scope.repository_hint || scope.api_hint || scope.event_hint ? 'open' : ''}><summary>Source hints <small>Optional</small></summary>
          <label>Repository<input name="repository_hint" maxlength="180" value="${escape(scope.repository_hint || '')}" placeholder="Approved repository name"></label>
          <label>API route<input name="api_hint" maxlength="180" value="${escape(scope.api_hint || '')}" placeholder="/gateway/payments/capture"></label>
          <label>Event name<input name="event_hint" maxlength="180" value="${escape(scope.event_hint || '')}" placeholder="payment.captured"></label>
          <p>Hints guide discovery within sources available to Trace.</p>
        </details>
        <button class="secondary">Start revised Trace</button>
      </form>${run?.parent_id ? `<p><a href="#trace/${escape(run.parent_id)}">View previous run</a></p>` : ''}</details>`;
  }

  function ownershipDraft(run) {
    const draft = run.ownership || {};
    const suggestion = run.scope.draft_suggestion || {};
    return `<details class="trace-own"><summary>Ownership${draft.owner_name ? ' · Draft saved' : ''}</summary>
      <form class="trace-ownership-form" data-run="${escape(run.id)}">
        <label>Customer outcome<textarea name="outcome" rows="2" maxlength="320" required>${escape(draft.outcome || suggestion.outcome || '')}</textarea></label>
        <label>Success proof<textarea name="proof" rows="2" maxlength="320" required>${escape(draft.proof || suggestion.proof || '')}</textarea></label>
        <label>Timeframe <small>Optional</small><input name="timeframe" maxlength="100" value="${escape(draft.timeframe || '')}"></label>
        <button class="primary">Save ownership draft</button>
        <p role="status">${draft.owner_name ? `Draft saved · ${escape(draft.owner_name)}` : ''}</p>
      </form></details>`;
  }

  function activityRow(step) {
    const mark = {blocked:'!', running:'·', complete:'✓'}[step.status] || '·';
    return `<li><span aria-hidden="true" class="activity-mark ${step.status === 'blocked' ? 'blocked' : ''}">${mark}</span>${escape(step.label)}</li>`;
  }

  function skillPlan(plan) {
    if (!plan?.steps.length) return '';
    return `<details class="trace-sources"><summary>Skills selected and why</summary>
      <ul>${plan.steps.map(step => `<li><strong>${escape(step.label)}</strong> · ${step.status === 'selected' ? 'Selected' : 'Needs evidence'}<br>${escape(step.reason)}</li>`).join('')}</ul>
      <p>Skills library ${escape(plan.catalog_version)}</p></details>`;
  }

  function repaint(markup, run) {
    const draft = root.querySelector('.trace-change-form');
    const setupWasOpen = root.querySelector('.trace-guide')?.open;
    const focus = draft?.contains(document.activeElement) ? document.activeElement : null;
    root.innerHTML = markup;
    if (draft && run && draft.dataset.run === run.id) {
      root.querySelector('.trace-change-form')?.replaceWith(draft);
      const setup = root.querySelector('.trace-guide');
      if (setup) setup.open = setupWasOpen;
      focus?.focus({preventScroll:true});
    }
  }

  function pending(scope, run) {
    clear();
    repaint(`${heading(label(scope), 'Discovering', scope)}<div class="trace-grid">
      <aside class="panel trace-brief"><h2>Discovery brief</h2><div class="brief-message"><p>${escape(label(scope))}</p></div>
        <p>${escape(scope.lob)} · ${escape(scope.journey)}</p>${run ? guide(scope, run) : ''}</aside>
      <section class="panel trace-worker"><div class="trace-worker-indicator" aria-hidden="true"><i></i><i></i><i></i></div>
        <h2>Discovery agent at work</h2><p id="trace-working-status" role="status">${run?.status === 'running' ? 'Checking available sources' : 'Queued for discovery'}</p>
        <p>You can leave Trace and return to this run.</p>
        <h3>Discovery activity</h3><ul class="trace-activity" id="live-discovery" aria-live="polite">${(run?.activity || []).map(activityRow).join('')}</ul></section>
      </div>`, run);
  }

  function running(status) {
    const target = root.querySelector('#trace-working-status');
    if (target && status === 'running' && target.textContent === 'Queued for discovery') target.textContent = 'Checking available sources';
  }

  function progress(step) {
    root.querySelector('#live-discovery')?.insertAdjacentHTML('beforeend', activityRow(step));
  }

  function failure(scope, message, run) {
    clear();
    repaint(`${heading(label(scope), 'Discovery unavailable', scope)}<div class="trace-grid">
      <aside class="panel trace-brief">${run?.id ? guide(scope, run) : ''}</aside>
      <section class="panel" role="alert"><p>${escape(message)}</p>
      <ul class="trace-activity">${(run?.activity || []).map(activityRow).join('')}</ul></section></div>`, run);
  }

  function render(run) {
    clear();
    activeRun = run;
    const {scope, result} = run;
    const hasDiagram = result.stages.length > 0;
    const label = scope.cluster_label || scope.reason;
    const firstGap = result.stages.find(stage => stage.missing_cases > 0);
    selectedId = (firstGap || result.stages[0])?.id;
    const activity = result.activity || [{label: 'Loaded saved discovery evidence', status: 'complete'}];
    const sources = result.sources || [...new Set(result.stages.flatMap(stage => stage.evidence.map(item => item.source)))];
    const count = scope.ticket_count == null ? '' : `<dt>Tickets in scope</dt><dd>${scope.ticket_count}</dd>`;
    const entry = result.stages.find(stage => stage.id === result.entry_id) || result.stages[0];
    const outcome = result.stages.find(stage => stage.id === result.outcome_id) || result.stages.at(-1);
    const proofScope = result.standalone_examples ? 'Show which states the synthetic examples support.' : 'Show where the linked evidence runs out.';
    const brief = hasDiagram
      ? `For “${label}”, map the journey from ${entry.label.toLowerCase()} to ${outcome.label.toLowerCase()}. ${proofScope}`
      : `For “${label}”, identify the customer states in ${scope.journey.toLowerCase()} and which sources can establish them.`;
    const git = result.git_revision ? `<p class="trace-caption">${escape(result.repository)} · <code>${escape(result.git_revision.slice(0, 12))}</code>${result.repo_is_synthetic ? ' · Synthetic Git fixture' : ''}</p>` : '';
    const review = run.review || {};
    const custom = scope.intent ? '<dt>Origin</dt><dd>Custom problem</dd>' : `<dt>Snapshot period</dt><dd>${escape(scope.start)} to ${escape(scope.end)}</dd>`;
    const github = (result.github_sources || []).filter(item => item.url?.startsWith('https://github.com/ackotech/'));
    const diagnosis = result.diagnosis;
    const warehouse = diagnosis?.warehouse;
    const summary = diagnosis ? `<details class="panel trace-diagnosis"><summary>Evidence behind this explanation</summary>
      <p class="trace-caption">${escape(diagnosis.status)}</p>
      <dl><dt>Problem</dt><dd>${escape(diagnosis.problem)}</dd>
      <dt>Where to look</dt><dd>${escape(diagnosis.location)}</dd>
      <dt>Proposed fix or next check</dt><dd>${escape(diagnosis.next_step)}</dd>
      ${diagnosis.evidence?.some(card => card.url?.startsWith('https://github.com/ackotech/')) ? `<dt>Code references</dt><dd><ul>${diagnosis.evidence
        .filter(card => card.url?.startsWith('https://github.com/ackotech/'))
        .map(card => `<li><a href="${escape(card.url)}" target="_blank" rel="noreferrer">${escape(card.label)}</a></li>`).join('')}</ul></dd>` : ''}
      ${diagnosis.basis ? `<dt>Basis</dt><dd>${escape(diagnosis.basis)}</dd>` : ''}
      ${warehouse ? `<dt>BigQuery support evidence</dt><dd>${warehouse.status === 'observed'
        ? `${escape(warehouse.matching_tickets)} taxonomy matches · ${escape(warehouse.start)} to ${escape(warehouse.end)}. ` : ''}
        ${escape(warehouse.detail)}${warehouse.job_id ? ` <details><summary>Query receipt</summary><code>${escape(warehouse.source)} · ${escape(warehouse.job_id)}</code></details>` : ''}</dd>` : ''}</dl>
      </details>` : '';
    repaint(`${heading(label, github.length ? 'GitHub candidates' : !hasDiagram ? 'Needs sources' : result.status === 'code_only' ? 'Code path only' : 'Ready to review', scope)}
      ${traceOverview(run)}
      ${productJourney(result.product_journey, run.id)}
      ${summary}
      ${github.length ? `<details class="panel trace-evidence-drawer"><summary>Pinned GitHub candidates (${github.length})</summary><ul>${github.map(item =>
        `<li><a href="${escape(item.url)}" target="_blank" rel="noreferrer">${escape(item.label)}</a><p>${escape(item.source)}</p></li>`).join('')}</ul></details>` : ''}
      <section id="trace-conversation" class="panel" aria-label="Trace conversation"></section>
      <details class="trace-evidence-drawer panel"><summary>Evidence, setup and ownership</summary>
      <div class="trace-grid"><aside class="panel trace-brief">
        <h2>Discovery brief</h2><div class="brief-message"><p>${escape(brief)}</p></div>
        <dl><dt>Problem</dt><dd>${escape(scope.intent || scope.reason)}</dd><dt>Portfolio</dt><dd>${escape(scope.lob)}</dd>
        ${custom}${count}<dt>${result.standalone_examples ? 'Synthetic examples' : 'Linked samples'}</dt><dd>${result.sample_cases}</dd></dl>
        ${guide(scope, run)}
        ${ownershipDraft(run)}
        ${skillPlan(result.skill_plan)}
        <details class="trace-sources"><summary>Discovery activity</summary><ul class="trace-activity">${activity.map(activityRow).join('')}</ul></details>
        ${git}${sources.length ? `<details class="trace-sources"><summary>Runtime sources used</summary><ul>${sources.map(source => `<li>${escape(source)}</li>`).join('')}</ul><p>Evidence ${escape(result.evidence_version)}</p></details>` : ''}
      </aside><div class="trace-results"><section class="panel trace-canvas" aria-labelledby="diagram-heading">
        <h2 id="diagram-heading">${hasDiagram ? (scope.id === 'unknown-motor' ? 'Support triage diagram' : 'Customer state diagram') : 'Discovery result'}</h2><p>${escape(result.finding)}</p>
        ${hasDiagram ? `<div class="trace-legend"><span class="fully-observed">Supported</span><span class="partial-observed">Unresolved</span><span class="failed-observed">Observed failure</span></div>
        <div class="diagram-viewport" tabindex="0" role="region" aria-label="Clickable state diagram"><div class="diagram-layout"></div></div>
        <p class="trace-caption">Arrows follow the inspected code. Select a node to see its sources.</p>` : github.length ? '' : '<p class="trace-empty-note">Connect a matching repository or narrow the problem to a supported route.</p>'}
        ${result.limitations?.length ? `<details class="trace-sources"><summary>Evidence coverage and gaps</summary><ul>${result.limitations.map(item => `<li>${escape(item)}</li>`).join('')}</ul></details>` : ''}
      </section>${hasDiagram ? `<section class="panel trace-proof" aria-labelledby="proof-heading"><div class="actions trace-questions">
        ${firstGap ? `<button class="secondary" data-state="${escape(firstGap.id)}">First evidence gap</button>` : ''}
        <button class="secondary" data-state="${escape(outcome.id)}">Outcome proof</button></div><div class="trace-proof-content"></div></section>
        ${result.support_signals?.length ? `<section class="panel"><details><summary>${result.standalone_examples ? 'Synthetic support calls' : 'Linked support calls'}</summary><ul>${result.support_signals.map(call => `<li><code>${escape(call.ref)}</code> · ${escape(call.summary)}</li>`).join('')}</ul></details></section>` : ''}
        <section class="panel"><h2>Does this path look right?</h2><form class="trace-review-form"><label>Review note<textarea name="note" maxlength="320" rows="2">${escape(review.note || '')}</textarea></label>
        <div class="actions"><button class="secondary" type="submit" value="confirmed">Looks right</button><button class="secondary" type="submit" value="needs_correction">Needs correction</button></div>
        <p role="status">${review.verdict === 'confirmed' ? 'Path reviewed.' : review.verdict === 'needs_correction' ? 'Correction recorded.' : ''}</p></form></section>` : ''}</div></div></details>`, run);
    if (!hasDiagram) return;
    draw();
    select(selectedId);
    observer = new ResizeObserver(() => { if (!root.hidden && activeRun) draw(); });
    observer.observe(root.querySelector('.diagram-viewport'));
  }

  function stageClass(stage) {
    if (stage.observed_cases && /\.(failed|rejected|stuck)$/.test(stage.id)) return 'failed-observed';
    if (!stage.observed_cases) return 'partial-observed';
    return stage.missing_cases ? 'partial-observed' : 'fully-observed';
  }

  function draw() {
    const {stages, transitions, sample_cases: samples} = activeRun.result;
    const canvas = root.querySelector('.diagram-layout');
    const viewport = canvas.parentElement;
    const direction = viewport.clientWidth >= 690 ? 'LR' : 'TB';
    const width = direction === 'LR' ? 145 : 172;
    const height = 92;
    if (canvas.dataset.direction === direction) return;
    canvas.dataset.direction = direction;
    const graph = new dagre.graphlib.Graph().setGraph({rankdir: direction, ranksep: direction === 'LR' ? 24 : 29, nodesep: 26, marginx: 10, marginy: 10});
    graph.setDefaultEdgeLabel(() => ({}));
    for (const stage of stages) graph.setNode(stage.id, {width, height});
    for (const edge of transitions) graph.setEdge(edge.from, edge.to);
    dagre.layout(graph);
    const size = graph.graph();
    canvas.style.width = `${size.width}px`;
    canvas.style.height = `${size.height}px`;
    const connectors = transitions.map(edge => {
      const points = graph.edge(edge.from, edge.to).points.map(point => `${point.x},${point.y}`).join(' ');
      return `<polyline points="${points}" marker-end="url(#trace-arrow)"></polyline>`;
    }).join('');
    canvas.innerHTML = `<svg class="diagram-arrows" width="${size.width}" height="${size.height}" aria-hidden="true"><defs><marker id="trace-arrow" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0 0 L7 3.5 L0 7 Z"></path></marker></defs>${connectors}</svg>`;
    for (const stage of stages) {
      const position = graph.node(stage.id);
      const button = document.createElement('button');
      button.className = `diagram-node ${stageClass(stage)}`;
      button.type = 'button';
      button.dataset.state = stage.id;
      button.setAttribute('aria-pressed', stage.id === selectedId);
      Object.assign(button.style, {left: `${position.x - width / 2}px`, top: `${position.y - height / 2}px`, width: `${width}px`, height: `${height}px`});
      const endpoints = activeRun.result.outcome_ids || [activeRun.result.outcome_id];
      const role = stage.id === activeRun.result.entry_id ? 'Start' : endpoints.includes(stage.id)
        ? (/\.(failed|rejected|stuck)$/.test(stage.id) ? 'Failure end' : 'Outcome end') : 'State';
      const eligible = stage.eligible_cases ?? samples;
      button.innerHTML = `<small class="diagram-kind">${role}</small><strong>${escape(stage.label)}</strong><small>${eligible ? `${stage.observed_cases} of ${eligible} observed` : 'No linked observations'}</small>`;
      canvas.append(button);
    }
  }

  function select(id) {
    const result = activeRun?.result;
    const stage = result?.stages.find(item => item.id === id);
    if (!stage) return;
    selectedId = id;
    for (const node of root.querySelectorAll('.diagram-node')) node.setAttribute('aria-pressed', node.dataset.state === id);
    const incoming = result.transitions.filter(edge => edge.to === id && edge.co_observed_cases !== undefined);
    const deps = (result.dependencies || []).filter(item => item.function === stage.function);
    const guards = (result.branches || []).filter(branch => branch.from === id || branch.to === id);
    const eligible = stage.eligible_cases ?? result.sample_cases;
    root.querySelector('.trace-proof-content').innerHTML = `<h2 id="proof-heading">${escape(stage.label)}</h2>
      ${stage.source_ref ? `<p><strong>Git</strong> · ${escape(result.repository)} @ <code>${escape(result.git_revision.slice(0, 12))}</code> · <code>${escape(stage.source_ref)}</code></p><p><strong>Handler</strong> · <code>${escape(stage.function)}</code></p>` : ''}
      ${deps.map(item => `<p><strong>${escape(item.kind)}</strong> · <code>${escape(item.label)}</code> · ${escape(item.ref)}</p>`).join('')}
      ${guards.map(item => `<p><strong>Branch condition</strong> · <code>${escape(item.condition)}</code> · ${escape(item.ref)}</p>`).join('')}
      <p>${escape(stage.proof)}</p><p>${eligible ? `<strong>${stage.observed_cases} of ${eligible}</strong> eligible samples show this state${stage.missing_cases ? ` · ${stage.missing_cases} unknown` : ''}.` : 'Runtime evidence is unavailable for this state.'}</p>
      ${incoming.map(edge => `<p class="trace-caption">Both connected states appear in ${edge.co_observed_cases} sample(s). This does not prove their sequence.</p>`).join('')}
      ${stage.evidence.length ? `<ul>${stage.evidence.map(e => `<li>${escape(e.source)} · <code>${escape(e.reference)}</code></li>`).join('')}</ul>` : '<p>No matching evidence record for this step.</p>'}`;
  }

  root.addEventListener('click', event => {
    const button = event.target.closest('[data-state]');
    if (button) select(button.dataset.state);
  });

  function openEvidence(id) {
    const drawer = root.querySelector('.trace-evidence-drawer');
    if (!drawer || !activeRun?.result.stages.some(stage => stage.id === id)) return;
    drawer.open = true;
    draw();
    select(id);
    root.querySelector('.trace-proof')?.scrollIntoView({block:'start'});
  }

  return {empty, history, pending, progress, running, failure, render, openEvidence};
})();
