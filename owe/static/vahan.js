/* Vahan upload recovery: Journey -> Analyst -> Supervisor -> approval -> Doer -> verified. Every guard is enforced server-side. */
const VH = { st: null, run: null, journey: null, busy: '', err: '', timer: null, won: null, pre: null };
VH.load = async () => {
  VH.st = await api('/api/vahan/state');
  try { const jb = await api('/api/journeybook'); VH.journey = (jb || []).find(x => /vahan/i.test(x.name || x.title || '')) || null; } catch { VH.journey = null; }
};
VH.refreshRun = async () => {
  if (!VH.run) return;
  try { VH.run = await api('/api/vahan/run/' + VH.run.plan.run_id); } catch { return; }
  if (S.route[0] === 'vahan' && !interacting()) render();
  if (!VH.run.tracker.running) { clearInterval(VH.timer); VH.timer = null; VH.st = await api('/api/vahan/state'); if (S.route[0] === 'vahan') render(); }
};
VH.poll = () => { if (!VH.timer) VH.timer = setInterval(VH.refreshRun, 1000); };
VH.plan = async source => {
  VH.busy = source; VH.err = ''; render();
  try { VH.run = await api('/api/vahan/plan', { source }); VH.won = null; VH.pre = null; } catch (e) { VH.err = e.message; }
  VH.busy = ''; render();
};
VH.execute = async () => {
  const approver = $('#vh-by').value.trim(), confirm = ($('#vh-confirm') || {}).value || '';
  VH.err = '';
  try {
    await api('/api/vahan/execute', { run_id: VH.run.plan.run_id, digest: VH.run.plan.digest, approver, confirm });
    VH.run = await api('/api/vahan/run/' + VH.run.plan.run_id); VH.poll();
    setTimeout(() => { const el = $('#vh-track'); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, 150);
  } catch (e) { VH.err = e.message; }
  render();
};
VH.preflight = async () => {
  VH.busy = 'pre'; VH.err = ''; render();
  try { VH.pre = await api('/api/vahan/preflight', { run_id: VH.run.plan.run_id }); } catch (e) { VH.err = e.message; }
  VH.busy = ''; render();
};
VH.open = async id => { VH.run = await api('/api/vahan/run/' + id); VH.won = id; if (VH.run.tracker.running) VH.poll(); render(); };
window.VH = VH;

const vhStages = ['analyst', 'supervisor', 'approved', 'doer', 'verified'];
const vhLabels = ['Analyst flagged', 'Supervisor assigned', 'Approved', 'Doer recovered', 'Verified'];
const vhSecs = t => { try { return Math.max(1, Math.round((Date.parse(t.generated_at) - Date.parse(t.approval.approved_at)) / 1000)); } catch { return null; } };

function vhPipe(plan, t) {
  const executed = t && (t.approval || t.running), done = t && t.complete, run = t && t.running;
  const j = VH.journey, js = j ? (j.status || 'saved').replace(/_/g, ' ') : null;
  const stage = (label, sub, state, glyph) => `<div class="pst ${state}"><span class="dot2">${state === 'done' ? '✓' : glyph}</span><div><b>${label}</b><small>${sub}</small></div></div>`;
  return `<div class="card pipe">
    ${stage('Journey', j ? esc(j.name || j.title) + ' · ' + esc(js) : 'RTO: Vahan Upload', j ? 'done' : 'todo', '1')}
    ${stage('Analyst', plan ? `${plan.stats.eligible.toLocaleString()} eligible failures` : 'find failed uploads', plan ? 'done' : 'active', '2')}
    ${stage('Supervisor', plan ? `${plan.tasks.length} tasks · cap ${VH.st.cap}` : 'assign tasks', plan ? 'done' : 'todo', '3')}
    ${stage('Doer', run ? 'recovering…' : done ? 'recovered' : plan ? 'awaiting approval' : 'recover + re-check', done || (executed && !run) ? 'done' : (run || plan) ? 'active' : 'todo', '4')}
    ${stage('Verified', done ? `${t.verified} of ${t.assigned}` : 'status re-read', done ? 'done' : 'todo', '5')}</div>`;
}

function vhWin(plan, t) {
  const secs = vhSecs(t), conf = Array.from({ length: 36 }, (_, i) =>
    `<span class="conf" style="left:${(i * 2.8 + (i % 5)) % 100}%;background:${['#5834c8', '#1a7f37', '#f5b301', '#e5484d', '#3b82f6'][i % 5]};animation-delay:${(i % 9) * .12}s"></span>`).join('');
  const f = (n, l, last) => `<div class="fstep ${last ? 'last' : ''}"><b>${Number(n).toLocaleString()}</b>${l}</div>`;
  return `<div class="win">${VH.won === t.run_id ? '' : conf}<div class="tick">✓</div>
    <h2>${t.verified} of ${t.assigned} policies recovered and verified</h2>
    <p>${t.simulated ? 'Simulation: synthetic policies, nothing production was called. ' : ''}Each policy was re-driven by the Doer and confirmed by a fresh status read${secs ? ` in ${secs}s` : ''}.</p>
    <div class="funnel">${f(plan.stats.rows_read, 'failed uploads read')}<span class="farrow">→</span>${f(plan.stats.eligible, 'eligible')}<span class="farrow">→</span>${f(t.assigned, 'assigned (cap ' + t.cap + ')')}<span class="farrow">→</span>${f(t.assigned, 'recovered')}<span class="farrow">→</span>${f(t.verified, 'verified', true)}</div></div>`;
}

P.vahan = async () => {
  if (!VH.st) await VH.load();
  const st = VH.st, run = VH.run, t = run && run.tracker, plan = run && run.plan;
  const sim = plan ? plan.source === 'simulation' : false;
  const executed = t && (t.approval || t.running);
  const stats = plan && plan.stats;
  const err = VH.err ? `<div class="banner warn" style="font-size:15px">${esc(VH.err)}</div>` : '';

  const analystStep = `<div class="card step"><h3><span class="num ${plan ? 'done' : ''}">1</span>Analyst: find failed Vahan uploads</h3>
    <p class="sub">Reads the Auto Policy upload-status table in BigQuery and keeps only <b>fresh</b> failures: latest status FAILURE in the last ${st.window_days} days, no newer policy version, not already UPLOADED elsewhere.</p>
    <div class="row">
      <button class="btn primary" ${VH.busy || executed ? 'disabled' : ''} onclick="VH.plan('bigquery')">${VH.busy === 'bigquery' ? '<span class="spin"></span>Reading BigQuery…' : 'Run Analyst on live BigQuery'}</button>
      <button class="btn" ${VH.busy || executed ? 'disabled' : ''} onclick="VH.plan('simulation')">${VH.busy === 'simulation' ? 'Planning…' : 'Use simulation'}</button>
      ${st.bigquery_live ? '<span class="chip ok">BigQuery connected</span>' : '<span class="chip bad">BigQuery not connected: live Analyst unavailable</span>'}
      ${executed ? `<button class="btn ghost" onclick="VH.run=null;VH.won=null;render()">Start a new run</button>` : ''}
    </div>
    ${stats ? `<div class="stats">
      <div class="stat"><b>${stats.rows_read.toLocaleString()}</b>failed uploads read (last ${stats.window_days} days)</div>
      <div class="stat"><b>${stats.eligible.toLocaleString()}</b>eligible to re-drive</div>
      <div class="stat"><b>${stats.rejected.toLocaleString()}</b>rejected by the Analyst</div>
      ${Object.entries(stats.eligible_by_endpoint).map(([k, v]) => `<div class="stat"><b>${v.toLocaleString()}</b>${esc(k)}</div>`).join('')}
    </div>
    ${Object.keys(stats.rejected_reasons).length ? `<p class="sub">Rejected because: ${Object.entries(stats.rejected_reasons).map(([k, v]) => `${esc(k)} (${v})`).join(' · ')}</p>` : ''}` : ''}</div>`;

  const supStep = `<div class="card step ${plan ? '' : 'off'}"><h3><span class="num ${plan ? 'done' : ''}">2</span>Supervisor: assign the tasks</h3>
    ${plan ? `<p class="sub">At most <b>${st.cap}</b> policies per batch, enforced in code. ${plan.overflow} more eligible polic${plan.overflow === 1 ? 'y is' : 'ies are'} left untouched. Batch digest <span class="mono">${esc(plan.digest)}</span>.</p>
    <table><tr><th>Task</th><th>Policy ref (masked)</th><th>Endpoint</th><th>Failed at</th><th>Assignee</th></tr>
    ${plan.tasks.map(x => `<tr><td class="mono">${esc(x.id)}</td><td class="mono">${esc(x.policy_ref)}</td><td>${esc(x.endpoint)}</td><td>${esc(x.failed_at.slice(0, 16).replace('T', ' '))}</td><td>${esc(x.assignee)}</td></tr>`).join('')}</table>` : '<p class="sub">Waiting for the Analyst.</p>'}</div>`;

  const canLive = plan && !sim && st.live_enabled, liveBlocked = plan && !sim && !st.live_enabled;
  const doerStep = `<div class="card step ${plan ? '' : 'off'}"><h3><span class="num ${executed ? 'done' : ''}">3</span>Approve and run the Doer</h3>
    ${plan ? `${sim ? '<div class="mode sim">SIMULATION · synthetic policies and local stand-in services. Nothing production is called.</div>'
      : `<div class="mode live">LIVE · this will send ${plan.tasks.length} recovery request(s) to <b>${esc(st.recovery_host)}</b> and read status from <b>${esc(st.status_host)}</b>.</div>`}
    <p class="sub">The Doer checks each policy is still FAILURE, sends one recovery request, then re-reads the status. A request is only a receipt: a policy counts as recovered only when its status later reads SUCCESS or UPLOADED.</p>
    ${liveBlocked ? '<div class="mode live" style="margin-top:8px">Live recovery is switched off on the server. Start OWE with <span class="mono">OWE_VAHAN_RECOVERY_LIVE=1</span> to enable it.</div>' : ''}
    <div class="row"><button class="btn" ${VH.busy || executed || (!sim && !canLive) ? 'disabled' : ''} onclick="VH.preflight()">${VH.busy === 'pre' ? '<span class="spin"></span>Checking…' : 'Pre-flight: check current status (read-only)'}</button>
      ${VH.pre ? `<span class="chip ${VH.pre.all_failure ? 'ok' : 'bad'}">${VH.pre.rows.map(r => esc(r.task) + ': ' + esc(r.status || r.note || 'unreadable')).join(' · ')}</span>` : ''}</div>
    <div class="row"><input id="vh-by" type="text" placeholder="Approved by (your name)" ${executed ? 'disabled' : ''}>
      ${!sim ? `<input id="vh-confirm" type="text" placeholder="Type RECOVER ${plan.tasks.length}" ${executed || !canLive ? 'disabled' : ''}>` : ''}
      <button class="btn ${sim ? 'primary' : 'ok'}" ${executed || (!sim && !canLive) ? 'disabled' : ''} onclick="VH.execute()">${sim ? 'Approve and run simulation' : `Approve and recover ${plan.tasks.length} policies (live)`}</button></div>` : '<p class="sub">Waiting for the batch.</p>'}</div>`;

  let trackStep = '';
  if (t && executed) {
    const banner = t.error ? `<div class="banner warn">Stopped: ${esc(t.error)}</div>`
      : t.running ? `<div class="banner run"><span class="spin"></span>Recovering… ${t.verified} of ${t.assigned} verified so far</div>`
      : t.complete ? vhWin(plan, t)
      : `<div class="banner warn">${t.verified} of ${t.assigned} verified: the rest need a person</div>`;
    const cell = (r, s) => r.stages[s] ? '<td class="ok">✓</td>' : (s === 'doer' || s === 'verified') && r.outcome === 'in_progress' ? '<td><span class="spin"></span></td>' : '<td class="no">·</td>';
    trackStep = `<div class="card step" id="vh-track"><h3><span class="num ${t.complete ? 'done' : ''}">4</span>Tracker</h3>${banner}
      <table style="margin-top:14px"><tr><th>Task</th><th>Policy ref</th>${vhLabels.map(l => `<th>${l}</th>`).join('')}<th>Outcome</th></tr>
      ${t.rows.map(r => `<tr class="${r.stages.verified ? 'vrow-done' : ''}"><td class="mono">${esc(r.task)}</td><td class="mono">${esc(r.policy_ref)}</td>${vhStages.map(s => cell(r, s)).join('')}<td>${esc(r.outcome.replace(/_/g, ' '))}${r.note ? `<div class="steps-log">${esc(r.note)}</div>` : ''}</td></tr>
      ${r.steps.length ? `<tr><td></td><td colspan="${vhStages.length + 2}" class="steps-log">${r.steps.map(esc).join(' → ')}</td></tr>` : ''}`).join('')}</table>
      <p class="sub" style="margin-top:10px">Run ${esc(t.run_id)} · approved by ${esc((t.approval || {}).approved_by || '—')} · ${t.overflow_untouched} eligible left untouched · policy numbers are masked · every step is in the <a href="#/ledger">Decision ledger</a>.</p></div>`;
    if (t.complete && VH.won !== t.run_id) { setTimeout(() => { VH.won = t.run_id; const el = $('.win'); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' }); }, 200); }
  }
  const recent = st.runs.length ? `<div class="card step"><h3>Recent runs</h3>${st.runs.map(r => `<a class="btn sm" style="margin:2px" href="javascript:VH.open('${esc(r.run_id)}')">${esc(r.run_id)} · ${r.verified}/${r.assigned}${r.simulated ? ' · sim' : ''}</a>`).join('')}</div>` : '';

  return `<div class="vh"><div><h2>Vahan upload recovery</h2><p class="sub">Journey → Analyst → Supervisor → approval → Doer → verification. Up to ${st.cap} policies per batch.</p></div>
    ${vhPipe(plan, t)}${err}<div class="steps">${analystStep}${supStep}${doerStep}${trackStep}${recent}</div></div>`;
};
