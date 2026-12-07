const byId = (id) => document.getElementById(id);
const format = new Intl.NumberFormat('en-IN');
const safe = (value) => String(value).replace(/[&<>"']/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));
const dateLabel = (value) => new Intl.DateTimeFormat('en-IN', {day:'numeric', month:'short', timeZone:'UTC'}).format(new Date(value));
let pulse;
let selected;
let clusterPath = [];
const pulseTraces = new Map();
let traceConnection;
let mode = 'tickets';
let requestNumber = 0;
let signedIn = false;
let activeTab;
let savedTrace;
let traceRequest = 0;
let historyRequest = 0;

async function request(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (response.status === 401 && signedIn) location.replace(loginUrl());
  if (!response.ok) {
    const error = new Error(data.error || 'Something went wrong.');
    error.code = data.code;
    throw error;
  }
  return data;
}

function reportError(error) {
  byId('error').textContent = error.message;
  byId('error').hidden = false;
}

const post = (url, data) => request(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
const settingsWorkspace = createSettingsWorkspace({post});
const traceConversation = createTraceConversation({request, post});

function loginUrl(identityOnly = false) {
  const query = new URLSearchParams({next: location.hash.slice(1)});
  if (identityOnly) query.set('basic', '1');
  return '/auth/login?' + query;
}

function render() {
  const sourceConnected = pulse.source_connected;
  byId('missing-source').hidden = sourceConnected;
  byId('metrics').hidden = !sourceConnected;
  byId('portfolio-workspace').hidden = !sourceConnected;
  byId('period').hidden = !sourceConnected;
  byId('refresh').disabled = !sourceConnected;
  if (!sourceConnected) {
    byId('missing-source-detail').textContent = `${pulse.portfolio} is in the demo catalog. Connect an approved source to publish a Pulse snapshot.`;
    byId('snapshot-time').textContent = 'No saved snapshot';
    return;
  }
  byId('period').textContent = `${dateLabel(pulse.start)} – ${dateLabel(pulse.end)} ${pulse.end.slice(0, 4)} · IST`;
  const snapshotTime = new Intl.DateTimeFormat('en-IN', {dateStyle:'medium', timeStyle:'medium', timeZone:'Asia/Kolkata'});
  const source = pulse.model ? ` · ${pulse.classification} / ${pulse.model}` : '';
  byId('snapshot-time').textContent = `Snapshot ${snapshotTime.format(new Date(pulse.refreshed_at))} IST${source}`;
  byId('metrics').innerHTML = [
    ['Customer tickets', pulse.tickets, 'Eligible tickets in this portfolio'],
    ['Reported escalations', pulse.escalations, 'Linked to tickets in this cohort'],
    ['Open escalations', pulse.pending, 'Latest status in the sample'],
  ].map(([label, number, caption]) => `<section class="metric"><h2>${label}</h2><strong>${format.format(number)}</strong><p>${caption}</p></section>`).join('');

  const ticketMode = mode === 'tickets';
  byId('ticket-mode').setAttribute('aria-pressed', ticketMode);
  byId('escalation-mode').setAttribute('aria-pressed', !ticketMode);
  byId('rank-title').textContent = ticketMode ? 'L1 problems' : 'Reported escalations';
  byId('rank-description').textContent = ticketMode ? 'Ranked by eligible support tickets.' : 'Ranked by reported escalations linked to this cohort.';
  const rows = [...pulse.issues].filter(row => row[mode] > 0).sort((a, b) => b[mode] - a[mode]);
  if (!rows.some(row => row.id === selected)) {
    selected = rows[0]?.id;
    clusterPath = [];
  }
  const peak = rows[0]?.[mode] || 1;
  byId('ranks').innerHTML = rows.length ? `
    <div class="rank-labels" aria-hidden="true"><span>Reason</span><span>${ticketMode ? 'Tickets' : 'Escalations'}</span><span>${ticketMode ? 'Cumulative' : 'Open'}</span></div>
    ${rows.map(row => `<button class="rank" type="button" data-id="${safe(row.id)}" aria-pressed="${row.id === selected}">
      <span class="reason"><strong>${safe(row.reason)}</strong><small>${safe(row.lob)} · ${safe(row.journey)}</small><span class="track" aria-hidden="true"><i style="width:${100 * row[mode] / peak}%"></i></span></span>
      <span class="qty">${row[mode]}${ticketMode ? `<small>${row.share}% share</small>` : ''}</span>
      <span class="cumulative">${ticketMode ? `${row.cumulative}%` : row.pending}</span></button>`).join('')}` : '<p class="empty">No matching records.</p>';
  renderDetail();
}

function selection() {
  const row = pulse.issues.find(item => item.id === selected);
  if (!row) return null;
  const trail = [row];
  for (const [depth, key] of clusterPath.entries()) {
    const child = trail.at(-1).children.find(node => node.path[depth] === key);
    if (!child) break;
    trail.push(child);
  }
  return {row, trail, node: trail.at(-1)};
}

const nodeName = node => node.label || node.reason;
const savedScope = (row, node) => ({issue_id:row.id, path:node.path, portfolio:byId('portfolio').value, snapshot:pulse.refreshed_at});

function renderDetail(focus = false) {
  const active = selection();
  if (!active) {
    byId('detail').textContent = 'Select an L1 problem to see its groups and evidence.';
    return;
  }
  const {row, trail, node} = active;
  clusterPath = node.path;
  const change = `${node.change > 0 ? '+' : ''}${node.change}`;
  const branches = node.children.length ? `<div class="cluster-list"><h3>L${node.level + 1} groups</h3>
    ${node.children.map(child => `<button class="cluster-row" type="button" data-child="${safe(child.path.at(-1))}">
      <span><strong>${safe(nodeName(child))}</strong><small>${child.escalations} escalated · ${child.linked_tickets} with sample evidence</small></span><b>${child.tickets}</b>
    </button>`).join('')}</div>` : '';
  byId('detail').innerHTML = `<nav class="breadcrumbs" aria-label="Problem hierarchy"><span>L0 · ${safe(row.lob)}</span>
    ${trail.slice(0, -1).map((item, index) => `<button type="button" data-depth="${index}">L${item.level} · ${safe(nodeName(item))}</button>`).join('')}</nav>
    <p class="context">L${node.level} · ${safe(row.journey)}</p><h2 id="cluster-heading" tabindex="-1">${safe(nodeName(node))}</h2><dl class="facts">
    <div><dt>Tickets in snapshot</dt><dd>${node.tickets}</dd></div>
    <div><dt>Change vs. prior week</dt><dd>${change}</dd></div>
    <div><dt>Reported escalations</dt><dd>${node.escalations}</dd></div>
    <div><dt>Still open</dt><dd>${node.pending}</dd></div></dl>${branches}
    <section class="coverage"><h3>Evidence coverage</h3><p>${node.linked_tickets} of ${node.tickets} tickets linked to operational samples. ${node.tickets - node.linked_tickets} without a linked sample.</p></section>
    <div class="actions"><button class="primary" id="start" type="button">${pulseTraces.has(traceScopeKey(row, node)) ? 'Open Trace' : 'Start Trace'}</button></div>`;
  if (focus) byId('cluster-heading').focus({preventScroll:true});
}

function traceScopeKey(row, node) {
  return JSON.stringify(savedScope(row, node));
}

function startPulseTrace(row, node) {
  const key = traceScopeKey(row, node);
  const existing = pulseTraces.get(key);
  if (existing) return existing;
  const job = post('/api/investigations', savedScope(row, node)).catch(error => {
    pulseTraces.delete(key);
    throw error;
  });
  pulseTraces.set(key, job);
  return job;
}

async function openDiscovery(start, brief) {
  const currentTrace = ++traceRequest;
  traceConnection?.abort();
  byId('error').hidden = true;
  setRoute('trace');
  showTab('trace');
  traceWorkspace.pending(brief);
  byId('trace-workspace').focus();
  try {
    const run = await start();
    if (currentTrace !== traceRequest || activeTab !== 'trace') return;
    setRoute(`trace/${run.id}`, true);
    loadTraceHistory().catch(reportError);
    viewTrace(run.id, run);
  } catch (error) {
    if (activeTab === 'trace' && currentTrace === traceRequest) traceWorkspace.failure(brief, error.message);
  }
}

const customBrief = intent => ({reason:intent.slice(0, 96), intent, lob:'Custom problem', journey:'Git and source discovery'});

async function streamTrace(run, controller) {
  let replayIndex = 0;
  const response = await fetch(`/api/investigations/${run.id}`, {
    headers:{Accept:'application/x-ndjson'}, signal:controller.signal,
  });
  if (!response.ok) throw new Error((await response.json()).error);
  let buffered = '';
  for await (const chunk of response.body.pipeThrough(new TextDecoderStream())) {
    const lines = (buffered + chunk).split('\n');
    buffered = lines.pop();
    for (const line of lines) {
      if (!line || controller.signal.aborted) continue;
      const event = JSON.parse(line);
      if (event.type === 'activity') {
        if (replayIndex >= (run.activity?.length || 0)) traceWorkspace.progress(event.data);
        replayIndex++;
      }
      if (event.type === 'status') traceWorkspace.running(event.data);
      if (event.type === 'result') return event.data;
    }
  }
}

async function viewTrace(runId, initial) {
  const load = ++traceRequest;
  traceConnection?.abort();
  const controller = new AbortController();
  traceConnection = controller;
  const current = () => activeTab === 'trace' && load === traceRequest && !controller.signal.aborted;
  let run = initial;
  try {
    while (current()) {
      run = run || await request(`/api/investigations/${runId}`, {signal:controller.signal});
      if (!current()) return;
      savedTrace = run;
      if (run.status === 'succeeded') {
        traceWorkspace.render(run);
        traceConversation.mount(run);
        loadTraceHistory().catch(reportError);
        return;
      }
      if (run.status === 'failed') {
        traceWorkspace.failure(run.scope, 'Discovery stopped. You can run it again with the same problem or add guidance.', run);
        return;
      }
      traceWorkspace.pending(run.scope, run);
      run = await streamTrace(run, controller);
      if (run && current()) continue;
    }
  } catch (error) {
    if (current()) traceWorkspace.failure(run?.scope || {reason:'Saved discovery'}, error.message, run);
  }
}

for (const form of document.querySelectorAll('[data-discovery-form]')) {
  form.addEventListener('submit', event => {
    event.preventDefault();
    const intent = form.elements.intent.value.trim();
    openDiscovery(() => post('/api/discovery', {intent}), customBrief(intent));
  });
}

byId('detail').addEventListener('click', event => {
  const button = event.target.closest('button');
  const active = selection();
  if (!button || !active) return;
  const {row, node} = active;
  if (button.dataset.child) {
    clusterPath = [...node.path, button.dataset.child];
    renderDetail(true);
  } else if (button.hasAttribute('data-depth')) {
    clusterPath = node.path.slice(0, Number(button.dataset.depth));
    renderDetail(true);
  } else if (button.id === 'start') {
    openDiscovery(() => startPulseTrace(row, node), {...row, cluster_label:nodeName(node)});
  }
});

async function loadPortfolio(lob) {
  const currentRequest = ++requestNumber;
  const data = await request(`/api/pulse?lob=${encodeURIComponent(lob)}`);
  if (currentRequest !== requestNumber) return;
  pulse = data;
  byId('portfolio').innerHTML = pulse.portfolio_catalog.map(item => `<option value="${safe(item.name)}">${safe(item.name === 'All' ? 'All connected' : item.name)}${item.connected ? '' : ' · Awaiting source'}</option>`).join('');
  byId('portfolio').value = lob;
  selected = undefined;
  clusterPath = [];
  byId('update-status').hidden = true;
  byId('pulse-add-key').hidden = true;
  render();
}

byId('portfolio').addEventListener('change', event => loadPortfolio(event.target.value).catch(reportError));
byId('refresh').addEventListener('click', async () => {
  const refresh = byId('refresh');
  const lob = byId('portfolio').value;
  const currentRequest = ++requestNumber;
  refresh.disabled = true;
  byId('error').hidden = true;
  const status = byId('update-status');
  byId('pulse-add-key').hidden = true;
  status.hidden = false;
  status.textContent = 'Updating in background. The saved snapshot stays visible.';
  try {
    const queued = await post('/api/pulse/refresh', {lob});
    for (let attempt = 0; attempt < 75; attempt++) {
      const job = await request(`/api/pulse/updates/${queued.id}`);
      if (currentRequest !== requestNumber) return;
      if (job.status === 'failed') throw new Error(job.error);
      if (job.status === 'succeeded') {
        pulse = job.snapshot;
        render();
        status.textContent = 'Snapshot updated.';
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 800));
    }
    status.textContent = 'The update is still running. The saved snapshot stays visible.';
  } catch (error) {
    if (currentRequest === requestNumber) {
      status.textContent = error.code === 'model_key_required'
        ? error.message : 'Update did not publish. The saved snapshot is still visible.';
      byId('pulse-add-key').hidden = error.code !== 'model_key_required';
      if (error.code !== 'model_key_required') reportError(error);
    }
  } finally { if (currentRequest === requestNumber) refresh.disabled = !pulse.source_connected; }
});
for (const [id, value] of [['ticket-mode', 'tickets'], ['escalation-mode', 'escalations']]) {
  byId(id).addEventListener('click', () => { mode = value; if (pulse) render(); });
}
byId('ranks').addEventListener('click', event => {
  const row = event.target.closest('[data-id]');
  if (!row) return;
  selected = row.dataset.id;
  clusterPath = [];
  for (const item of byId('ranks').querySelectorAll('[data-id]')) item.setAttribute('aria-pressed', item === row);
  renderDetail();
});
function showTab(tab) {
  if (activeTab !== tab) window.scrollTo(0, 0);
  if (tab !== 'trace') traceConnection?.abort();
  activeTab = tab;
  setSidebar(false);
  byId('home-workspace').hidden = tab !== 'home';
  byId('pulse-workspace').hidden = tab !== 'pulse';
  byId('trace-workspace').hidden = tab !== 'trace';
  byId('agent-setup').hidden = tab !== 'agent';
  byId('home-tab').setAttribute('aria-current', tab === 'home' ? 'page' : 'false');
  byId('pulse-tab').setAttribute('aria-current', tab === 'pulse' ? 'page' : 'false');
  byId('trace-tab').setAttribute('aria-current', tab === 'trace' ? 'page' : 'false');
  byId('agents-tab').setAttribute('aria-current', tab === 'agent' ? 'page' : 'false');
}

function setSidebar(open, restoreFocus = false) {
  byId('workspace-sidebar').classList.toggle('menu-open', open);
  byId('sidebar-toggle').setAttribute('aria-expanded', open);
  byId('sidebar-scrim').hidden = !open;
  if (restoreFocus) byId('sidebar-toggle').focus();
}

byId('sidebar-toggle').addEventListener('click', () => {
  const open = byId('sidebar-toggle').getAttribute('aria-expanded') !== 'true';
  setSidebar(open);
  if (open) byId('workspace-sidebar').querySelector('button:not([hidden]), a:not([hidden])')?.focus();
});
byId('sidebar-scrim').addEventListener('click', () => setSidebar(false, true));
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && byId('sidebar-toggle').getAttribute('aria-expanded') === 'true') setSidebar(false, true);
});

function setRoute(hash, replace = false) {
  const target = hash ? `#${hash}` : location.pathname;
  if (location.hash === `#${hash}` || (!hash && !location.hash && !location.search)) return;
  if (replace) history.replaceState(null, '', target);
  else history.pushState(null, '', target);
}

async function enterPulse(updateRoute = true) {
  if (!signedIn) return;
  if (updateRoute) setRoute('pulse');
  showTab('pulse');
  if (pulse) renderDetail();
  else await loadPortfolio('Motor');
}

async function routeWorkspace() {
  if (!signedIn) return;
  const hash = location.hash.slice(1);
  const settingsRoute = hash.match(/^settings\/(profile|keys|connections|access)$/);
  if (settingsRoute || hash === 'profile') {
    showTab('agent');
    settingsWorkspace.show(settingsRoute?.[1] || 'profile');
    return;
  }
  const historyRoute = hash.match(/^trace(?:\?before=([a-f0-9]{24}))?$/);
  if (historyRoute) {
    ++traceRequest;
    traceConnection?.abort();
    showTab('trace');
    traceWorkspace.empty();
    return loadTraceHistory(historyRoute[1]);
  }
  const runId = hash.match(/^(?:trace\/)?([a-f0-9]{24})$/)?.[1];
  if (runId) {
    showTab('trace');
    traceWorkspace.pending({reason:'Saved discovery', lob:'Evidence', journey:'Loading'});
    loadTraceHistory().catch(reportError);
    return viewTrace(runId);
  }
  if (hash === 'pulse') return enterPulse(false);
  showTab('home');
  if (hash === 'home/new-trace') byId('home-intent').focus();
}

async function loadTraceHistory(before) {
  const token = ++historyRequest;
  const recent = await request('/api/investigations' + (before ? `?before=${before}` : ''));
  if (activeTab !== 'trace' || token !== historyRequest) return;
  const selectedRun = location.hash.match(/^(?:#trace\/|#)([a-f0-9]{24})$/)?.[1];
  traceWorkspace.history(recent, before, selectedRun);
}

byId('pulse-tab').addEventListener('click', () => enterPulse().catch(reportError));
for (const id of ['home-tab', 'settings-home']) {
  byId(id).addEventListener('click', () => { setRoute(''); showTab('home'); });
}
byId('trace-tab').addEventListener('click', () => {
  setRoute(savedTrace ? `trace/${savedTrace.id}` : 'trace');
  routeWorkspace().catch(reportError);
});
byId('trace-workspace').addEventListener('click', event => {
  if (event.target.closest('[data-return-pulse]')) enterPulse().catch(reportError);
  const page = event.target.closest('[data-trace-before]');
  if (page) loadTraceHistory(page.dataset.traceBefore).catch(reportError);
});
byId('trace-workspace').addEventListener('submit', async event => {
  if (event.target.matches('.trace-change-form')) {
    event.preventDefault();
    const data = Object.fromEntries(new FormData(event.target));
    const from = event.target.dataset.run;
    if (from) data.from_run = from;
    const intent = data.intent.trim();
    openDiscovery(() => post('/api/discovery', {...data, intent}), customBrief(intent));
    return;
  }
  if (event.target.matches('.trace-ownership-form')) {
    event.preventDefault();
    const form = event.target;
    const status = form.querySelector('[role=status]');
    event.submitter.disabled = true;
    try {
      const draft = await post('/api/discovery/ownership', {id:form.dataset.run, ...Object.fromEntries(new FormData(form))});
      status.textContent = `Draft saved · ${draft.owner_name}`;
    } catch (error) {
      status.textContent = error.message;
    } finally {
      event.submitter.disabled = false;
    }
    return;
  }
  if (!event.target.matches('.trace-review-form') || !savedTrace) return;
  event.preventDefault();
  const status = event.target.querySelector('[role=status]');
  const runId = savedTrace.id;
  try {
    const reviewed = await post('/api/discovery/review', {id:runId, verdict:event.submitter.value, note:event.target.elements.note.value});
    if (savedTrace?.id === runId) savedTrace = reviewed;
    status.textContent = reviewed.review.verdict === 'confirmed' ? 'Path reviewed.' : 'Correction recorded.';
  } catch (error) { status.textContent = error.message; }
});
window.addEventListener('hashchange', () => routeWorkspace().catch(reportError));
function showBigQuery(catalog) {
  const warehouse = catalog.connections.find(item => item.id === 'bigquery');
  const indicator = byId('home-bigquery');
  indicator.hidden = !warehouse?.can_check;
  if (!warehouse?.can_check) return;
  indicator.classList.toggle('verified', warehouse.status === 'Access verified');
  indicator.textContent = ({
    'Access verified': warehouse.requires_consent ? 'BigQuery access verified' : 'Workspace BigQuery access verified',
    'Access denied': warehouse.requires_consent ? 'You don’t have access to the approved BigQuery view.' : 'Workspace BigQuery access was denied.',
    'Authorization incomplete': 'BigQuery access needs Google authorization.',
    'Checking access': 'Checking your BigQuery access…',
    'Check unavailable': 'BigQuery access couldn’t be checked.',
  })[warehouse.status] || 'Check your BigQuery access';
}

async function watchGoogleAccess(catalog) {
  const isChecking = current => current.connections.some(item => item.can_check && item.status === 'Checking access');
  showBigQuery(catalog);
  let latest = catalog;
  for (let attempt = 0; isChecking(latest) && attempt < 12; attempt++) {
    await new Promise(resolve => setTimeout(resolve, 750));
    latest = await request('/api/settings');
    showBigQuery(latest);
  }
  if (latest !== catalog) settingsWorkspace.updateCatalog(latest);
}

async function initialize() {
  const session = await request('/api/session');
  if (!session.signed_in) {
    const reason = new URLSearchParams(location.search).get('signin');
    if (reason !== 'failed' && reason !== 'signed-out') {
      location.replace(loginUrl());
      return;
    }
    byId('sign-in-message').textContent = reason === 'signed-out'
      ? 'You’re signed out of OWE.' : 'Google couldn’t complete sign-in. Try again with your work account.';
    byId('sign-in-link').href = loginUrl(reason === 'failed');
    byId('sign-in').hidden = false;
    return;
  }
  signedIn = true;
  const githubStatus = new URLSearchParams(location.search).get('github');
  if (githubStatus === 'failed' || githubStatus === 'cancelled' || githubStatus === 'setup') {
    const messages = {failed:'GitHub could not verify access to ACKO repositories. Check your GitHub organization access and reconnect.',
                      cancelled:'GitHub authorization was skipped. You can connect it from Settings.',
                      setup:'The workspace GitHub App needs to be configured.'};
    reportError(new Error(messages[githubStatus]));
  }
  for (const id of ['home-tab', 'pulse-tab', 'trace-tab']) byId(id).hidden = false;
  if (session.auth_mode !== 'demo') {
    const hour = new Date().getHours();
    const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
    const name = session.given_name || (session.name && session.name !== session.email ? session.name.trim().split(/\s+/)[0] : '');
    byId('home-heading').textContent = name ? `${greeting}, ${name}` : greeting;
  }
  byId('logout').hidden = session.auth_mode !== 'google';
  byId('agents-tab').hidden = false;
  const name = session.name || 'OWE account';
  const initials = name.trim().split(/\s+/).slice(0, 2).map(part => part[0]).join('').toUpperCase();
  byId('sidebar-name').textContent = name;
  byId('profile-initial').textContent = initials;
  byId('sidebar-email').textContent = session.email || 'Local demo';
  byId('sidebar-email').title = session.email || '';
  const [status, catalog] = await Promise.all([request('/api/agent-access'), request('/api/settings')]);
  settingsWorkspace.initialize(session, status, catalog);
  watchGoogleAccess(catalog).catch(reportError);
  await routeWorkspace();
}

initialize().catch(reportError);
