/* OWE console — vanilla JS, no build step. */
'use strict';
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const S = { sum: null, data: {}, sel: {}, route: [], busy: false, drawer: null };
const EPOCH = Date.parse('2026-12-05T03:00:00+05:30');
const clock = t => new Date(EPOCH + t * 60000).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false });
const age = m => m == null ? '—' : m < 1 ? '<1 min' : m < 90 ? `${Math.round(m)} min` : `${(m / 60).toFixed(1)} h`;
const dur = m => m == null ? '—' : m < 1 ? `${Math.round(m * 600) / 10}s` : m < 2880 ? `${Math.round(m * 100) / 100}m` : `${(m / 1440).toFixed(1)}d`;
const inr = n => '₹' + Math.round(n || 0).toLocaleString('en-IN');
const pct = n => n == null ? '—' : `${n}%`;
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
function toast(msg, bad) {
  const t = $('#toast'); t.textContent = msg; t.className = 'toast' + (bad ? ' bad' : ''); t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), 3800);
}
async function act(fn, ok) {
  try { const r = await fn(); if (ok) toast(typeof ok === 'function' ? ok(r) : ok); await refresh(true); return r; }
  catch (e) { toast(e.message, true); }
}

/* ---------------- icons & nav ---------------- */
const I = {
  home: 'M3 11l9-7 9 7v9H3zM9 20v-6h6v6', studio: 'M4 5h6v6H4zM14 13h6v6h-6zM10 8h4v8', live: 'M3 12h4l3-7 4 14 3-7h4',
  problems: 'M12 3l9 16H3zM12 10v4M12 17v.5', recovery: 'M4 12a8 8 0 1 0 3-6.3M4 4v4h4', upload: 'M12 16V5M7.5 9.5L12 5l4.5 4.5M5 15v4h14v-4', fixes: 'M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16',
  ledger: 'M5 4h14v16H5zM9 8h6M9 12h6M9 16h4', ask: 'M4 5h16v11H9l-5 4zM8 9h8M8 12h5',
  cases: 'M4 6h16M4 12h16M4 18h10', atlas: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c3 3.5 3 14.5 0 18M12 3c-3 3.5-3 14.5 0 18', agents: 'M12 3l8 4.5v9L12 21l-8-4.5v-9zM12 12l8-4.5M12 12v9M12 12L4 7.5', settings: 'M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM19 12l2-1-1-3-2 .2-1.5-1.5L17 5l-3-1-1 2h-2L10 4 7 5l.5 1.7L6 8.2 4 8 3 11l2 1v0l-2 1 1 3 2-.2 1.5 1.5L7 19l3 1 1-2h2l1 2 3-1-.5-1.7 1.5-1.5 2 .2 1-3z',
};
const icon = k => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${I[k]}"/></svg>`;
const NAV = [
  ['ask', 'Ask OWE', 'ask'], ['cases', 'Casebook', 'cases', () => (window.DX && DX.runningCount()) || 0],
  ['Design and publish'], ['journeys', 'Journeys', 'studio', s => s.journey.draft === 'draft' && !s.journey.active ? '1' : 0], ['atlas', 'Source Atlas', 'atlas'],
  ['Monitor and recover'], ['overview', 'Command Center', 'home'], ['live', 'Live monitor', 'live'], ['problems', 'Problems', 'problems', s => s.kpi.problems_open],
  ['vahan', 'Doer Agent · Vahan', 'upload'],
  ['recovery', 'Recovery inbox', 'recovery', s => s.kpi.inbox + s.kpi.approvals + (s.problems || []).filter(p => p.comms && p.comms.status === 'awaiting_signoff').length, true],
  ['Fix and prove'], ['fixes', 'Code fixes', 'fixes', s => s.kpi.fixes_ready],
  ['Govern'], ['agents', 'Agents & skills', 'agents'], ['ledger', 'Decision ledger', 'ledger'], ['settings', 'Settings', 'settings'],
];
const SHORT = { ask: 'Ask', cases: 'Cases', atlas: 'Atlas', journeys: 'Journeys', overview: 'Command', live: 'Live', problems: 'Problems',
  vahan: 'Doer', recovery: 'Inbox', fixes: 'Fixes', agents: 'Agents', ledger: 'Ledger', settings: 'Settings' };
const navOn = k => { const r = S.route[0] || 'ask'; return r === k || (k === 'journeys' && r === 'studio'); };
function renderNav() {
  const s = S.sum;
  let lane = '';
  $('#nav').innerHTML = NAV.map(n => {
    if (n[0] === 'vahan' && !/vahan/i.test(`${s?.journey?.draft_name || ''} ${s?.journey?.name || ''} ${S.route[0] === 'vahan' ? 'vahan' : ''}`)) return '';
    if (n.length === 1) { lane = n[0]; return `<div class="rail-lane" title="HLD lane: ${n[0]}">${{ 'Design and publish': 'Design', 'Monitor and recover': 'Monitor', 'Fix and prove': 'Fix', Govern: 'Govern' }[n[0]] || n[0]}</div>`; }
    const b = n[3] ? (n[3].length && !s ? 0 : n[3](s)) : 0;
    return `<a href="#/${n[0]}" class="rail-btn ${navOn(n[0]) ? 'on' : ''}" title="${n[1]}${lane ? ' · ' + lane : ''}">${icon(n[2])}<span>${SHORT[n[0]] || n[1]}</span>${b ? `<span class="bdg ${n[4] ? 'bad' : ''}">${b}</span>` : ''}</a>`;
  }).join('');
  if (s) $('.rail-logo').title = `OWE · service ${s.deploy.sha.slice(0, 7)} deployed · ${s.kpi.events.toLocaleString()} source events · ${s.kpi.customers.toLocaleString()} customers`;
}
function renderTop() {
  const s = S.sum; if (!s) return;
  const j = s.journey;
  $('#top').innerHTML = `
    <div class="journey"><span class="kicker">Journey</span><b>${esc(j.name)} ${j.active ? `<span class="chip brand mono">${j.active} · ${esc(j.hash)}</span>` : `<span class="chip warn">${j.draft ? 'draft · not published' : 'not discovered'}</span>`}</b></div>
    <div class="grow"></div>
    <button class="btn sm" onclick="runAnalyst()" ${j.active ? '' : 'disabled'} title="Run Analyst → Supervision → Doer now">✦ Run agents now</button>
    <div class="clock" title="Virtual clock: the demo compresses minutes into seconds">
      <span class="live-dot ${s.paused ? 'off' : ''}"></span><span class="time">${clock(s.t)}</span><span class="muted small">IST</span>
      <button class="btn ghost sm round" onclick="clockAct('${s.paused ? 'play' : 'pause'}')">${s.paused ? '▶' : '❚❚'}</button>
      <div class="seg">${[1, 4, 10].map(v => `<button class="${s.speed === v ? 'on' : ''}" onclick="clockAct('speed',${v})">${v}×</button>`).join('')}</div>
      <button class="btn ghost sm round" onclick="clockAct('forward',30)" title="Fast-forward 30 minutes">+30m</button>
    </div>`;
}
window.clockAct = (action, v) => act(() => api('/api/clock', action === 'speed' ? { action, value: v } : action === 'forward' ? { action, minutes: v } : { action }), action === 'forward' ? 'Fast-forwarded 30 minutes' : null);
window.runAnalyst = () => act(() => api('/api/analyst/run', {}), 'Analyst, Supervision and Doer ran');

/* ---------------- shared components ---------------- */
const chipCls = c => ({ code_defect: 'bad', operational: 'human', unknown: 'warn' }[c] || '');
const clsLabel = c => ({ code_defect: 'Code defect', operational: 'Needs a person', unknown: 'Investigate' }[c] || c);
const statusChip = st => ({ open: '<span class="chip bad">Open</span>', fix_deployed: '<span class="chip info">Fix released</span>', resolved: '<span class="chip ok">Resolved</span>' }[st] || `<span class="chip">${esc(st)}</span>`);
const conf = c => c ? `<span class="meter ${c.level}" title="Confidence ${Math.round(c.score * 100)}%"><i style="width:${Math.round(c.score * 100)}%"></i></span> <span class="small muted">${Math.round(c.score * 100)}%</span>` : '';
const why = id => id ? `<button class="why" onclick="event.stopPropagation();openDecision('${id}')">Why?</button>` : '';
const tierChip = t => t ? `<span class="chip ${{ autonomous: 'ok', assisted: 'info', restricted: 'human' }[t]}">${{ autonomous: 'Autonomous', assisted: 'Assisted', restricted: 'Restricted' }[t]}</span>` : '<span class="muted">—</span>';

function pipeline(p) {
  const st = p.class === 'operational'
    ? [['Detected', true], ['Assigned to a person', p.recovered > 0 || p.open > 0], ['Customers updated', p.comms && p.comms.status === 'sent'], ['Resolved', p.status === 'resolved']]
    : [['Detected', true], ['Doer recovering', p.recovered > 0], ['Fix proposed', !!p.fix_status && p.fix_status !== 'abstained'], ['Released', ['deployed'].includes(p.fix_status)], ['Verified in prod', !!p.fix_verified], ['Resolved', p.status === 'resolved']];
  const nowIdx = st.findIndex(x => !x[1]);
  return `<div class="pipeline">${st.map((x, i) => `<span class="${x[1] ? 'done' : i === nowIdx ? 'now' : ''}">${x[1] ? '✓ ' : ''}${x[0]}</span>`).join('')}</div>`;
}
function problemCard(p) {
  return `<div class="problem ${p.class} ${p.status === 'resolved' ? 'resolved' : ''}" onclick="go('problems/${p.id}')">
    <div class="row"><span class="chip mono">${p.id}</span><span class="chip ${chipCls(p.class)}">${clsLabel(p.class)}</span>${p.segment ? `<span class="chip brand">${esc(p.segment.text)} · ${p.segment.lift}× lift</span>` : ''}${statusChip(p.status)}<span class="grow" style="flex:1"></span>${conf(p.confidence)}</div>
    <div class="t">${esc(p.title)}</div>
    <div class="hl">${esc(p.headline)}</div>
    <div class="stat-row"><span><b>${p.open}</b> stuck now</span><span><b>${p.recovered}</b> recovered</span><span><b>${inr(p.premium_at_risk)}</b> premium waiting</span><span>oldest <b>${age(p.oldest_min)}</b></span>${p.tickets ? `<span><b>${p.tickets}</b> contacted support</span>` : ''}<span>owner <b>${esc(p.owner)}</b></span></div>
    ${pipeline(p)}
  </div>`;
}

/* ---------------- graph ---------------- */
function layout(states, edges) {
  const start = states.find(s => s.kind === 'start') || states[0];
  const rank = { [start.id]: 0 }, q = [start.id];
  while (q.length) { const c = q.shift(); edges.filter(e => e.from === c).forEach(e => { if (rank[e.to] == null) { rank[e.to] = rank[c] + 1; q.push(e.to); } }); }
  const pos = {}, used = {};
  states.forEach(s => {
    const r = rank[s.id] ?? 0; let row = ['exception', 'closed'].includes(s.kind) ? 1 : 0;
    while (used[`${r}:${row}`]) row++;
    used[`${r}:${row}`] = 1; pos[s.id] = { x: 16 + r * 182, y: 22 + row * 112 };
  });
  return pos;
}
function graph(states, edges, o = {}) {
  const pos = layout(states, edges), W = 150, H = 68;
  const maxX = Math.max(...Object.values(pos).map(p => p.x)) + W + 24, maxY = Math.max(...Object.values(pos).map(p => p.y)) + H + 30;
  const risk = new Set((o.findings || []).map(f => f.state));
  const hotEdge = new Set((o.findings || []).map(f => f.state));
  const ed = edges.map(e => {
    const a = pos[e.from], b = pos[e.to]; if (!a || !b) return '';
    const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2, mx = (x1 + x2) / 2;
    const d = `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2 - 4},${y2}`;
    const n = o.flow ? o.flow[e.id] || 0 : e.observed;
    const cls = hotEdge.has(e.from) && o.findings && !o.live ? 'edge hot' : o.live && n ? 'edge flow' : 'edge';
    const label = o.live ? (n ? n.toLocaleString() : '')
      : e.stats && e.stats.n ? `p50 ${dur(e.stats.p50)} (p95 ${dur(e.stats.p95)}, n=${e.stats.n})`
      : (n ? `${n.toLocaleString()} observed` : '');
    return `<path class="${cls}" d="${d}" marker-end="url(#arr)"/>${label ? `<text class="elabel" x="${mx}" y="${(y1 + y2) / 2 - 5}" text-anchor="middle">${label}</text>` : ''}`;
  }).join('');
  const nd = states.map(s => {
    const p = pos[s.id], live = o.live ? (o.live[s.id] || 0) : null, bad = o.overdue ? (o.overdue[s.id] || 0) : 0;
    const term = o.terminal ? (o.terminal[s.id] || 0) : 0;
    const sub = o.live ? (s.kind === 'success' || s.kind === 'closed' ? `${term.toLocaleString()} reached` : `${live} in state`) : (s.sla_value != null ? `p50 ${s.sla_value} ${esc(s.sla_unit)}* · ${esc(s.owner || '')}` : esc(s.owner || s.kind));
    return `<g class="node ${s.kind} ${o.sel === s.id ? 'sel' : ''} ${bad ? 'hot' : ''} ${s.escalation_node && !o.live ? 'esc' : ''} ${s.validity && !s.validity.valid && !o.live ? 'gap' : ''}" transform="translate(${p.x},${p.y})" onclick="${o.click || ''}('${s.id}')">
      <rect width="${W}" height="${H}"/>
      <text class="nl" x="12" y="22">${esc(s.label.length > 20 ? s.label.slice(0, 19) + '…' : s.label)}</text>
      <text class="ns" x="12" y="40">${sub}</text>
      ${bad ? `<text class="nc" x="12" y="56" fill="var(--bad)">${bad} need attention</text>` : o.live ? '' : s.validity && !s.validity.valid ? `<text class="nc" x="12" y="56" fill="var(--bad)">✕ not operational</text>` : `<text class="ns" x="12" y="56">${s.guardrail ? ({ autonomous: '● Autonomous', assisted: '● Assisted', restricted: '● Restricted' }[s.guardrail.tier]) : s.kind}${s.escalation_node ? ' <tspan class="esc-mark">▲ re-check</tspan>' : ''}</text>`}
      ${risk.has(s.id) && !o.live ? `<g transform="translate(${W - 14},-8)"><circle r="10" class="risk-flag"/><text x="0" y="4" text-anchor="middle" fill="#fff" font-weight="700" font-size="12">!</text></g>` : ''}
    </g>`;
  }).join('');
  return `<div class="graph-wrap"><svg class="graph" viewBox="0 0 ${maxX} ${maxY}"><defs><marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10z" fill="#9d95c4"/></marker></defs>${ed}${nd}</svg></div>`;
}

/* ---------------- pages ---------------- */
const P = {};

P.overview = async () => {
  const s = S.sum;
  if (!s.journey.active) return onboarding(s);
  const k = s.kpi;
  const probs = s.problems || [];
  const comms = probs.filter(p => p.comms && p.comms.status === 'awaiting_signoff');
  return `
  <div class="page-h"><div><span class="kicker">Command Center</span><h1>${esc(s.journey.intent)}</h1>
    <p>Every customer is tracked through the published journey. Agents find who is stuck and why, recover them, fix the code, and prove it with fresh source evidence.</p></div></div>
  <div class="kpis">
    <div class="kpi bad link" onclick="go('live/attention')"><div class="l">Customers needing attention</div><div class="v">${k.attention}</div><div class="s">${inr(k.premium_at_risk)} premium waiting · ${k.tickets} called support</div></div>
    <div class="kpi ${k.promise_kept >= 95 ? 'ok' : ''}"><div class="l">Promise kept (paid → PDF delivered)</div><div class="v">${pct(k.promise_kept)}</div><div class="s">${k.completed_6h} delivered in the last 6 h</div></div>
    <div class="kpi brand link" onclick="go('recovery')"><div class="l">Recovered by agents</div><div class="v">${k.auto_recovered}</div><div class="s">${pct(k.automation_rate)} automated · ${k.human_recovered} by people</div></div>
    <div class="kpi"><div class="l">Median time to recover</div><div class="v">${k.median_recovery == null ? '—' : age(k.median_recovery)}</div><div class="s">assignment → proof from source</div></div>
    <div class="kpi link" onclick="go('fixes')"><div class="l">Code fixes awaiting review</div><div class="v">${k.fixes_ready}</div><div class="s">learned from Git, tests passing</div></div>
    <div class="kpi link ${k.inbox ? 'bad' : ''}" onclick="go('recovery')"><div class="l">Human inbox</div><div class="v">${k.inbox + k.approvals + comms.length}</div><div class="s">${k.escalated} escalated · ${comms.length} customer updates to sign off</div></div>
  </div>
  <div class="grid g-main">
    <div class="stack">
      <div class="card"><div class="card-h"><h2>Problems, precisely</h2><span class="muted small">ranked by customers stuck now</span><div class="grow"></div><a href="#/problems" class="small">All problems →</a></div>
        ${probs.length ? probs.slice(0, 6).map(problemCard).join('') : `<div class="empty">No problems detected. The Analyst runs every ${'5'} virtual minutes.</div>`}
      </div>
      <div class="card"><div class="card-h"><h2>Journey flow</h2><div class="legend"><span><i style="background:var(--brand-2)"></i>started</span><span><i style="background:var(--ok)"></i>delivered</span><span><i style="background:var(--bad)"></i>SLA breached</span><span><i style="background:var(--warn)"></i>recovered</span></div></div>${flowChart(s.series)}</div>
    </div>
    <div class="stack">
      <div class="card"><div class="card-h"><h2>The loop, live</h2><div class="grow"></div><a class="small" href="#/agents">Skills →</a></div>${loopMini(s)}</div>
      <div class="card"><div class="card-h"><h2>Activity</h2><span class="muted small">every line links to its decision</span></div><ul class="feed">${s.feed.slice(0, 40).map(f => `<li><span class="tm">${clock(f.t)}</span><span class="ic ${f.kind}"></span><span>${esc(f.text)} ${f.ref ? refLink(f.ref) : ''}</span></li>`).join('')}</ul></div>
    </div>
  </div>`;
};
function refLink(ref) {
  if (/^P-/.test(ref)) return `<a href="#/problems/${ref}">${ref}</a>`;
  if (/^F-/.test(ref)) return `<a href="#/fixes/${ref}">${ref}</a>`;
  if (/^D-/.test(ref)) return `<button class="why" onclick="openDecision('${ref}')">${ref}</button>`;
  if (/^A-/.test(ref)) return `<a href="#/recovery">${ref}</a>`;
  return '';
}
function onboarding(s) {
  const d = s.journey.draft;
  return `<div class="hero"><div>
      <span class="kicker" style="color:#cbbdff">ACKO OWE · Journey Resolution</span>
      <h1>Every stalled customer reaches the promised outcome — and every decision explains itself.</h1>
      <p>OWE reads your service code and source systems, drafts the customer journey with evidence, then requires node and journey approvals before publication and monitoring.</p>
      <div class="row" style="margin-top:16px"><button class="btn primary" onclick="discover()">${d ? 'Continue to Journey Studio' : '✦ Discover the journey from code'}</button>
      <span style="color:#ddd4ff" class="small">${s.kpi.events.toLocaleString()} source events from ${s.kpi.customers.toLocaleString()} customers in the last 6 h are already flowing.</span></div>
    </div><div class="steps">
      ${[['Source discovery', 'Git, events and bounded warehouse evidence'], ['Journey Mapping Agent', 'Drafts states, proposed times, owners and guardrail tiers'], ['Journey Manager (you)', 'Save and approve every node, then approve the saved journey'], ['Publisher', 'Explicitly publish the approved version to start monitoring']].map((x, i) => `<div class="step"><span class="n">${i + 1}</span><div><b>${x[0]}</b><span>${x[1]}</span></div></div>`).join('')}
    </div></div>
    <div class="card"><h2>What happens next</h2><p class="muted">Monitor and recover: source events → state machine → Analyst → Supervision → Doer Agent or Human Specialist → verified by fresh source evidence. Code defects go to the Code-Fix Agent, which learns the fix from Git history and proves it with tests before an engineer approves the release.</p></div>`;
}
window.discover = async () => {
  if (!S.sum.journey.draft) await act(() => api('/api/journey/discover', {}), 'Journey Mapping Agent drafted the journey from code');
  go('studio');
};
function loopMini(s) {
  const k = s.kpi, j = s.journey;
  const box = (t, sub, cls = '', live = '') => `<div class="hbox ${cls}"><b>${t}</b><span>${sub}</span>${live ? `<span class="live">${live}</span>` : ''}</div>`;
  return `<div class="hld" style="grid-template-columns:1fr 1fr">
    ${box('State machine', `${k.in_flight} runs in flight · ${k.overdue} overdue`, 'sys', `<span class="chip ok">${j.active}</span>`)}
    ${box('Analyst Agent', `${k.problems_open} open problem(s)`, '', `<span class="chip ${k.problems_open ? 'bad' : 'ok'}">${k.problems_open}</span>`)}
    ${box('Supervision Agent', `${k.escalated} escalated · SLA tracked`, '')}
    ${box('Doer Agent', `${k.auto_recovered} recovered with proof`, '', `<span class="chip brand">${k.approvals ? k.approvals + ' to approve' : 'auto'}</span>`)}
    ${box('Human Specialist', `${k.inbox} in inbox`, 'human', k.inbox ? `<span class="chip human">${k.inbox}</span>` : '')}
    ${box('Code-Fix → Release', `${k.fixes_ready} awaiting review`, '', k.fixes_ready ? `<span class="chip info">${k.fixes_ready}</span>` : '')}
  </div><p class="small muted" style="margin:10px 0 0">A run advances only when its system of record proves the next state — never on an action receipt.</p>`;
}
function flowChart(series) {
  if (!series.length) return '<div class="empty">Collecting…</div>';
  const W = 760, H = 150, n = series.length, bw = W / n;
  const max = Math.max(4, ...series.map(x => Math.max(x.started, x.completed, x.breached, x.recovered)));
  const y = v => H - 18 - (v / max) * (H - 30);
  const line = (k, c) => `<polyline fill="none" stroke="${c}" stroke-width="2" points="${series.map((x, i) => `${i * bw + bw / 2},${y(x[k])}`).join(' ')}"/>`;
  const bars = series.map((x, i) => `<rect x="${i * bw + bw * .2}" y="${y(x.breached)}" width="${bw * .28}" height="${H - 18 - y(x.breached)}" fill="var(--bad)" opacity=".75"><title>${clock(x.b * 15)} · ${x.breached} breached</title></rect><rect x="${i * bw + bw * .52}" y="${y(x.recovered)}" width="${bw * .28}" height="${H - 18 - y(x.recovered)}" fill="var(--warn)" opacity=".75"><title>${x.recovered} recovered</title></rect>`).join('');
  const ticks = series.filter((_, i) => i % 4 === 0).map(x => `<text x="${series.indexOf(x) * bw + bw / 2}" y="${H - 3}" font-size="10" fill="var(--ink-3)" text-anchor="middle">${clock(x.b * 15)}</text>`).join('');
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">${bars}${line('started', 'var(--brand-2)')}${line('completed', 'var(--ok)')}${ticks}</svg>`;
}

/* ---- Journeys: Journey Manager workspace (review nodes → save → approve → publish) ---- */
const TIER = { autonomous: ['Autonomous', 'Doer acts alone'], assisted: ['Assisted', 'Doer drafts · person signs'], restricted: ['Restricted', 'Person only'] };
const TRANK = { autonomous: 0, assisted: 1, restricted: 2 };
const UNIT = { seconds: 1 / 60, minutes: 1, hours: 60, days: 1440 };
const RULE_TITLE = r => (S.data.journey?.rubric?.rules || []).find(x => x.id === r) || { title: r, why: '' };
const nodeStatus = st => st.approval ? 'approved' : st.draft_status === 'saved' ? 'saved' : 'unsaved';
const STATUS_CHIP = { approved: '<span class="chip ok">✓ Approved</span>', saved: '<span class="chip info">Draft saved</span>', unsaved: '<span class="chip warn">Not saved</span>' };
const JM = { tab: 'review', open: null, checks: {} };
const reviewable = st => ['start', 'step', 'exception'].includes(st.kind);

function gates(j, d) {
  const states = d ? d.states : [], ok = states.filter(x => x.approval).length;
  const mapped = states.length > 0;
  const g = [
    ['Source discovery', d?.warehouse_evidence ? 'Production BigQuery' : 'Ask OWE → Brief → sources', 'done'],
    ['Journey Mapping Agent', d ? `${states.length} nodes · ${d.edges.length} transitions` : 'Draft from code + events', mapped ? 'done' : 'now'],
    ['Node review', d ? `${ok} of ${states.length} nodes approved` : 'Approve every node', !mapped ? '' : ok === states.length ? 'done' : 'now'],
    ['Save journey', d?.journeybook_id ? `Saved · ${d.journeybook_id}` : 'Version into history', !mapped ? '' : d.saved_digest ? 'done' : ok === states.length ? 'now' : ''],
    ['Approve journey', d?.journey_approval ? 'Approved by Journey Manager' : 'Separate final review', !mapped ? '' : d.journey_approval ? 'done' : d.saved_digest && ok === states.length ? 'now' : ''],
    ['Publish', j.active ? `${j.active.id} live` : 'Starts monitoring', !d ? '' : d.status === 'published' ? 'done' : d.status === 'approved' ? 'now' : ''],
  ];
  return `<div class="gates">${g.map((x, i) => `<div class="gate ${x[2]}"><span class="n">${x[2] === 'done' ? '✓' : i + 1}</span><div><b>${x[0]}</b><span>${esc(x[1])}</span></div></div>`).join('')}</div>`;
}

function tierPicker(st) {
  const g = st.guardrail; if (!g) return '<span class="muted small">—</span>';
  const floor = g.floor || 'restricted';
  const overridden = TRANK[g.tier || floor] < TRANK[floor];
  return `<div class="tiers">${Object.keys(TIER).map(t => {
    const below = TRANK[t] < TRANK[floor];
    const why = below
      ? `Below the code-evidence floor (${(g.rubric || []).map(r => RULE_TITLE(r).title).join(', ') || 'rubric'} recommends ${TIER[floor][0]}). You can still pick it: the choice records a Journey Manager override that shows at approval.`
      : TIER[t][1];
    return `<button class="tb ${t} ${g.tier === t ? 'on' : ''}" title="${esc(why)}" onclick="event.stopPropagation();editState('${st.id}','tier','${t}')">${below ? '⚠︎ ' : ''}${TIER[t][0]}</button>`;
  }).join('')}</div><div class="tier-why">${(g.rubric || []).map(r => `<span class="rule r-${RULE_TITLE(r).floor || ''}">${esc(RULE_TITLE(r).title)}</span>`).join('')}${g.recommended && g.tier !== g.recommended ? `<span class="muted"> · agent recommended ${TIER[g.recommended][0]}</span>` : ''}${overridden ? `<span class="chip warn" title="${esc((g.override || {}).note || 'Looser than the code-evidence floor')}">⚠ human override of the ${TIER[floor][0]} floor</span>` : ''}</div>`;
}

function ownerCell(st) {
  const cands = [...new Set([...Object.values(st.owner_candidates || {}).flatMap(i => (i.top_five || []).map(x => x.author)), st.owner_handle].filter(Boolean))];
  return `<input class="cell-in" type="text" list="dl-owners-${esc(st.id)}" value="${esc(st.owner || '')}" placeholder="Select or enter" onclick="event.stopPropagation()" onchange="editState('${st.id}','owner',this.value)">
    <datalist id="dl-owners-${esc(st.id)}">${[...TEAMS, ...cands].map(x => `<option value="${esc(x)}">`).join('')}</datalist>
    <div class="cell-sub" title="${esc(cands.join(', '))}">${cands.length ? 'Git: ' + esc(cands[0]) + (cands.length > 1 ? ` +${cands.length - 1}` : '') : 'No Git signal'}</div>`;
}
const TEAMS = ['Motor Growth', 'Payments', 'Payments Operations', 'Policy Platform', 'Policy Operations', 'Document Services', 'Customer Experience', 'Claims Operations', 'KYC Operations'];

function targetCell(st) {
  if (!reviewable(st)) return `<span class="muted small">Terminal · no target</span>`;
  const unit = st.sla_unit || 'minutes';
  return `<div class="tgt"><input class="cell-in tnum" type="number" min="0.01" step="any" value="${esc(st.sla_value ?? '')}" onclick="event.stopPropagation()" onchange="setTarget('${st.id}', this.value, this.nextElementSibling.value)">
    <select class="cell-in" onclick="event.stopPropagation()" onchange="setTarget('${st.id}', this.previousElementSibling.value, this.value)">${Object.keys(UNIT).map(u => `<option ${u === unit ? 'selected' : ''}>${u}</option>`).join('')}</select></div>
    <div class="cell-sub">${st.stats?.p50 != null ? `measured p50 · n=${st.stats.n}` : st.sla_value == null ? 'Target unset' : 'estimate · not measured'}*</div>`;
}

function checksCell(st, j) {
  const c = JM.checks[st.id] || (JM.checks[st.id] = { ...(st.review_checks || {}) });
  const short = { evidence: 'Evidence', timing: 'Clock & target', recovery: 'Owner & tier' };
  return `<div class="checks"><span class="ck-l">Reviewed</span>${(j.review_checks || []).map(x => `<label class="${c[x.id] ? 'on' : ''}" title="${esc(x.label)}" onclick="event.stopPropagation()"><input type="checkbox" ${c[x.id] ? 'checked' : ''} ${st.approval ? 'disabled' : ''} onchange="JMcheck('${st.id}','${x.id}',this.checked)"><span>${short[x.id] || esc(x.label)}</span></label>`).join('')}</div>`;
}

function evidenceCell(st, d) {
  const code = (st.emitters || [])[0], prod = (st.production_sources || [])[0];
  if (d.warehouse_evidence && prod) return `<div class="ev"><span class="evk">BigQuery proof</span><span><span class="mono">${esc(prod.table)}</span><br><span class="small muted">${esc(prod.proof)}</span></span></div>`;
  return `${code ? `<div class="ev"><span class="evk">Code</span><span><b>${esc(code.fn)}()</b> <span class="mono">${esc(code.file)}:${code.line}</span></span></div>` : '<div class="ev"><span class="evk warn">Code</span><span class="muted">No emitting code verified</span></div>'}
    ${prod ? `<div class="ev"><span class="evk">Proof</span><span class="mono">${esc(prod.table)}</span></div>` : '<div class="ev"><span class="evk warn">Proof</span><span class="muted">No production source bound yet</span></div>'}`;
}

function decisionCell(st, d) {
  const s = nodeStatus(st), pub = d.status === 'published';
  const c = JM.checks[st.id] || (JM.checks[st.id] = { ...(st.review_checks || {}) }), allChecked = (S.data.journey.review_checks || []).every(x => c[x.id]);
  if (st.approval) return `${STATUS_CHIP.approved}<div class="cell-sub mono">${esc(st.approval.id)}</div>`;
  return `${STATUS_CHIP[s]}<div class="dec">
      <button class="btn sm" ${pub || s === 'saved' ? 'disabled' : ''} onclick="event.stopPropagation();saveNode('${st.id}')">Save draft</button>
      <button class="btn sm primary" ${pub || !allChecked ? 'disabled' : ''} title="${allChecked ? ((st.validity || {}).valid ? 'Saves and approves this node configuration' : 'Blocked by the validity policy: ' + esc((st.validity || {}).definition || 'this node is not operational')) : 'Tick the three review checks first'}" onclick="event.stopPropagation();approveNode('${st.id}')">Approve</button></div>`;
}

function curlBlock(c, what, preview) {
  if (preview && c?.runtime_verified !== true) {
    return `<pre class="curl"><code>${esc(preview.curl)}</code></pre><p class="small muted">${esc(preview.scope)}</p>`;
  }
  if (!c?.value) return `<p class="small muted">${esc(c?.note || `No ${what} binding found for this node.`)}</p>`;
  const fields = (c.parameters || []).map(p => `<li><span class="mono">${esc(p.name)}</span> (${esc(p.location)}) · ${esc(p.source)}${p.value == null ? '' : ` <code>${esc(p.value)}</code>`}</li>`).join('');
  return `${c.runtime_verified === true ? `<code class="curl">${esc(c.value)}</code>`
    : `<p class="small muted">${c.host_tier === 'fixture' ? 'Demo fixture. Production binding required.' : 'Runtime check required.'}</p>`}
    ${c.scope ? `<p class="small muted">${esc(c.scope)}</p>` : ''}
    <p class="small muted">Route evidence <span class="mono">${esc(c.route_evidence || 'unbound')}</span></p>
    ${fields ? `<ul class="small">${fields}</ul>` : '<p class="small muted">Remap this draft to see current parameter sources.</p>'}`;
}

const validityChip = st => (st.validity || {}).valid
  ? '<span class="chip ok">operational</span>'
  : '<span class="chip bad">not operational</span>';

function nodeDetail(st, d) {
  const g = st.guardrail || {};
  const sp = st.sla_percentiles || {};
  const esc_ = st.escalation_node;
  const noAction = !(st.recovery_curl || {}).value;  // autonomy/agent needs something to run
  const { verification_preview, recovery_preview } = S.data.journey || {};
  return `<div class="nd">
    <div class="nd-col">
      <h4>What this node means</h4>
      <label class="small muted">Label</label><input type="text" value="${esc(st.label)}" onchange="editState('${st.id}','label',this.value)">
      <h4>Operational definition ${validityChip(st)}</h4>
      <p class="small" style="margin-top:2px">${esc(st.validity?.definition || 'Not composed yet — re-run discovery at a pinned commit.')}</p>
      ${(st.validity?.missing || []).length ? `<ul class="small muted" style="margin:2px 0 0;padding-left:18px">${st.validity.missing.map(m => `<li>${esc(m)}</li>`).join('')}</ul>` : ''}
      <p class="small" style="margin-top:8px">${esc(st.lineage?.summary || '')}</p>
      <p class="small muted">From ${esc((st.lineage?.incoming || []).join(', ') || 'journey start')} → ${esc((st.lineage?.outgoing || []).join(', ') || 'promise terminal')}</p>
      <h4>Identity</h4>
      <ul class="nkv"><li><span>journey</span><b class="mono">${esc(st.journey_id || d.journey_id || '—')}</b></li>
      <li><span>node</span><b class="mono">${esc(st.node_id || st.id)}</b></li>
      <li><span>commit</span><b class="mono">${esc((d.sha || '').slice(0, 7) || 'unbound')}</b></li></ul>
      <h4>Clock</h4>
      <ul class="nkv"><li><span>Starts</span><b>${esc(st.clock_start)}</b></li><li><span>Stops on</span><b>${esc(st.stop_condition)}</b></li><li><span>Races</span><b>${esc(st.race_condition)}</b></li>
      <li><span>Basis</span><b>${esc(st.sla_basis || '—')}</b></li></ul>
    </div>
    <div class="nd-col">
      <h4>SLA percentile &amp; re-check</h4>
      <label class="small muted">SLA target basis</label>
      <select class="cell-in" onchange="event.stopPropagation();editState('${st.id}','sla_percentile',this.value)">
        ${['p50', 'p60', 'p90', 'custom'].map(x => `<option value="${x}" ${(st.sla_percentile || 'p50') === x ? 'selected' : ''}>${x === 'custom' ? 'custom · keep the edited target' : `observed ${x}`}</option>`).join('')}
      </select>
      <p class="small muted" style="margin-top:6px">Observed dwell in the sample: p50 ${dur(sp.p50)} · p60 ${dur(sp.p60)} · p90 ${dur(sp.p90)} · p95 ${dur(sp.p95)} · n=${sp.n ?? 0}</p>
      <p class="small">Target <b>${esc(st.sla_value ?? '—')} ${esc(st.sla_unit || '')}*</b> · basis “${esc(st.sla_basis || '')}”</p>
      <h4>Escalation</h4>
      <label class="esc-toggle"><input type="checkbox" ${esc_ ? 'checked' : ''} onchange="event.stopPropagation();editState('${st.id}','escalation_node',this.checked)"><span><b>Escalation node</b> — the Analyst re-checks stuck runs here</span></label>
      <p class="small muted" style="margin-top:6px">${esc(st.escalation_reason || '')}</p>
      <label class="small muted" style="margin-top:8px">Next-best SLA (min) — re-check cadence once the primary target is breached</label>
      <input class="cell-in" type="number" min="0.01" step="any" value="${st.next_best_sla ?? ''}" ${esc_ ? '' : 'disabled title="Escalation nodes only"'}
        onchange="event.stopPropagation();editState('${st.id}','next_best_sla', this.value === '' ? null : Number(this.value))">
    </div>
    <div class="nd-col">
      <h4>Evidence</h4>
      <ul class="evidence">
        ${(st.emitters || []).map(r => `<li><span class="k">Code</span><span><b>${esc(r.fn)}()</b> emits it · <span class="mono">${esc(r.file)}:${r.line}@${esc((d.sha || '').slice(0, 7))}</span></span></li>`).join('')}
        ${d.warehouse_evidence ? '' : `<li><span class="k">Demo feed</span><span>${esc(st.source?.name)} · <span class="mono small">${esc(st.source?.table)}</span></span></li>`}
        ${(st.production_sources || []).slice(0, 3).map(p => `<li><span class="k">Prod proof</span><span><span class="mono small">${esc(p.table)}</span><br><span class="small muted">${esc(p.proof)} · ${esc(p.trust || '')}</span></span></li>`).join('') || '<li><span class="k">Prod proof</span><span class="muted">Gap: bind a production source before go-live.</span></li>'}
        <li><span class="k">Sample</span><span>${st.stats?.entered ?? 0} runs entered · ${st.stats?.stalled_pct ?? 0}% never left within 60 min</span></li>
        <li><span class="k">Retry safety</span><span>${st.retry_safety?.safe_to_repeat ? '<b>safe to repeat</b>' : '<b>not safe to repeat</b>'} · tier ${esc(st.retry_safety?.tier || '—')}${st.retry_safety?.idempotent_line ? ` · idempotency guard <span class="mono">${esc(st.retry_safety.evidence)}</span>` : ''}</span></li>
      </ul>
      <details class="small"><summary>Evidence tier per property</summary>
        <ul class="nkv wide">${Object.entries(st.evidence_tiers || {}).map(([k, v]) => `<li><span>${esc(k)}</span><b>${esc(String(v))}</b></li>`).join('')}</ul></details>
      ${Object.entries(st.owner_candidates || {}).map(([file, info]) => `<details><summary class="small">Owner signals · ${esc(file)}</summary><p class="small muted">Git contributors: ${esc((info.top_five || []).map(x => `${x.author} (${x.commits})`).join(', ') || 'unavailable')}. Last commits: ${esc((info.last_three || []).map(x => x.sha.slice(0, 7)).join(', ') || '—')}. Candidates only.</p></details>`).join('')}
      ${(st.notes || []).map(n => `<div class="banner risk" style="margin-top:8px"><span>!</span><div>${esc(n)}</div></div>`).join('')}
    </div>
    <div class="nd-col">
      <h4>Recovery</h4>
      <label class="small muted">Recovery owner</label><input type="text" list="dl-owners-${esc(st.id)}" value="${esc(st.recovery_owner || '')}" onchange="editState('${st.id}','recovery_owner',this.value)">
      <p class="small" style="margin-top:8px"><b>${TIER[g.tier]?.[0] || '—'}</b> · ${esc(g.reason || '')}</p>
      ${g.action ? `<p class="small muted">Action: <span class="mono">${esc(g.action)}</span>${g.evidence ? ` · evidence <span class="mono">${esc(g.evidence)}</span>` : ''}</p>` : '<p class="small muted">No automated action: a person recovers this node.</p>'}
      <ul class="rules">${(g.rubric || []).map(r => `<li><b>${esc(RULE_TITLE(r).title)}</b><span>${esc(RULE_TITLE(r).why)}</span></li>`).join('')}</ul>
      <label class="small muted" style="margin-top:10px">Who runs the recovery curl</label>
      <select class="cell-in" ${noAction ? `disabled title="No recovery action exists for the agent to run; compose one first"` : ''} onchange="event.stopPropagation();editState('${st.id}','recovery_automation',this.value)">
        <option value="human" ${st.recovery_automation === 'human' ? 'selected' : ''}>Human (default)</option>
        <option value="ai_agent" ${st.recovery_automation === 'ai_agent' ? 'selected' : ''}>AI agent${g.floor && g.floor !== 'autonomous' ? ' · recorded override of the rubric recommendation' : ''}</option>
      </select>
      <p class="small muted" style="margin-top:4px">${esc(st.recovery_automation_basis || '')}</p>
      <h4 class="curl-h">Verification curl</h4>
      ${curlBlock(st.verification_curl, 'verification', verification_preview)}
      <h4 class="curl-h">Recovery curl</h4>
      ${curlBlock(st.recovery_curl, 'recovery', recovery_preview?.states.includes(st.id) ? recovery_preview : null)}
    </div></div>`;
}

function rubricCard(j) {
  const R = j.rubric; if (!R) return '';
  return `<details class="card rubric" ${JM.rubricOpen ? 'open' : ''} ontoggle="JM.rubricOpen=this.open"><summary><b>Who may act on a stuck customer?</b><span class="muted small"> The guardrail rubric recommends a floor per node from code evidence. You can pick any tier; a choice looser than the floor records a Journey Manager override that shows at approval.</span></summary>
    <div class="rb-tiers">${R.tiers.map(t => `<div class="rb-t ${t.id}"><b>${t.title}</b><span class="who">${esc(t.who)}</span><span>${esc(t.when)}</span></div>`).join('')}</div>
    <table class="rb-rules"><thead><tr><th>Rule</th><th>Minimum tier</th><th>Why</th></tr></thead><tbody>${R.rules.filter(r => r.id !== 'terminal').map(r => `<tr><td><b>${esc(r.title)}</b></td><td>${tierChip(r.floor)}</td><td class="small">${esc(r.why)}</td></tr>`).join('')}</tbody></table></details>`;
}

function gateNotice(title, errors) {
  return errors.length ? `<div class="banner risk" role="status"><span>✕</span>
    <div><b>${esc(title)}</b>${errors.map(esc).join('<br>')}</div></div>` : '';
}

P.studio = async () => {
  const j = S.data.journey = await api('/api/journey');
  setTimeout(() => window.renderTop(), 0);
  const d = j.draft, s = S.sum;
  if (!d) return `<div class="page-h"><div><span class="kicker">Design and publish · Journey Manager</span><h1>Journeys</h1><p>Start from a problem in Ask OWE, or map the demo service straight from code.</p></div></div>${gates(j, d)}
    <div class="card"><label class="small muted">Customer promise</label><textarea id="intent" rows="2">${esc(s.journey.intent)}</textarea><div class="row" style="margin-top:10px"><button class="btn primary" onclick="doDiscover()">✦ Map the journey from code</button><span class="muted small">Repo ${esc(j.repo.name)} · deployed ${j.repo.deployed.slice(0, 7)}</span></div></div>`;
  const states = d.states, pub = d.status === 'published';
  const gaps = (d.source_gaps || []).map(gap => `<li>${esc(gap)}</li>`).join('');
  if (!states.length) return `<div class="page-h"><div><h1>${esc(d.journey_name)}</h1><p>No operational states found</p></div></div>
    ${gates(j, d)}<div class="card"><h2>Source evidence needed</h2><ul>${gaps}</ul>
    <div class="row"><a href="${d.discovery ? '#/cases/' + esc(d.discovery.case) : '#/ask'}">${d.discovery ? 'Back to case' : 'Open Ask OWE'} →</a>
    <button class="btn" onclick="saveJourney()" ${d.journeybook_id ? 'disabled' : ''}>${d.journeybook_id ? 'Saved' : 'Save draft'}</button></div></div>`;
  const okN = states.filter(x => x.approval).length, all = okN === states.length;
  const blocked = states.filter(x => x.validity && !x.validity.valid).length;
  const saved = !!d.saved_digest, approved = !!d.journey_approval;
  const tab = JM.tab;
  const approvalErrors = j.approval_errors || [];
  const activationErrors = j.activation_errors || [];
  const next = pub ? 'Published. Editing any node starts a new draft.' : blocked ? `${states.length - okN} left · ${blocked} not operational (no bound proof signal and verification curl — they cannot be approved).` : !all ? `Review each node: tick the checks, then Approve. ${states.length - okN} left.` : !saved ? 'All nodes approved. Save the journey to history.' : approvalErrors.length ? 'Review the approval requirements above.' : !approved ? 'Saved. Approve the journey configuration.' : activationErrors.length ? 'Journey configuration approved.' : 'Approved. Publish to start monitoring.';
  return `<div class="page-h"><div><span class="kicker">Design and publish · Journey Manager</span><h1>${esc(d.journey_name || s.journey.name)}</h1><p class="clamp" title="${esc(d.intent)}" onclick="this.classList.toggle('full')">${esc(d.intent)}</p></div><div class="grow"></div>
    <span class="chip ${pub ? 'ok' : approved ? 'info' : 'warn'}">${esc((d.status || 'draft').replaceAll('_', ' '))}</span>${why(d.decision)}</div>
  ${gates(j, d)}
  ${all && saved ? gateNotice('Journey approval blocked', approvalErrors) : ''}
  ${gateNotice('Publishing blocked', activationErrors)}
  ${d.journey_name === 'RTO: Vahan Upload' && !pub ? `<div class="card row" style="gap:10px;align-items:center">
    <span class="small muted" style="flex:1">${d.warehouse_evidence ? 'Nodes are bound to production BigQuery evidence.' : 'Replace simulator evidence with production BigQuery evidence for these nodes.'} The Analyst works on the same BigQuery data.</span>
    ${d.warehouse_evidence ? '' : `<button class="btn" onclick="rebuildVahan('${esc(d.journeybook_id || '')}', this)">Rebuild from BigQuery</button>`}
    <button class="btn primary" onclick="go('vahan')">Continue to Analyst →</button></div>` : ''}
  ${gaps ? `<details class="card"><summary>Source gaps outside the journey map</summary><ul>${gaps}</ul></details>` : ''}
  ${d.findings.map(f => `<div class="banner risk"><span>⚠</span><div><b>Code risk: ${esc(f.title)}</b>${esc(f.detail)} <span class="mono">${esc(f.at.file)}:${f.at.line}</span></div></div>`).join('')}
  ${!activationErrors.length ? gateNotice('Publisher blocked', d.problems || []) : ''}
  <div class="jm-bar card">
    <div class="jm-prog"><div class="row between"><b>${okN} of ${states.length} nodes approved</b>${blocked ? `<span class="chip bad" title="Validity policy v1: these nodes have no bound proof signal and no verification curl; the approval gate refuses them.">${blocked} not operational</span>` : ''}<span class="small muted">${esc(next)}</span></div><div class="bar"><i style="width:${Math.round(okN * 100 / states.length)}%"></i></div></div>
    <div class="jm-acts">
      <button class="btn" onclick="reviewMonitor()">Analyst monitoring</button>
      <button class="btn" onclick="saveJourney()" ${pub || (saved && d.journeybook_id) ? 'disabled' : ''}>${saved ? '✓ Saved' : 'Save journey'}</button>
      <button class="btn primary" onclick="approveJourneyDirect()" ${pub || approved ? 'disabled' : ''}>${approved ? '✓ Journey approved' : 'Approve journey'}</button>
      <button class="btn ok" onclick="publishJourney()" ${pub || !approved || activationErrors.length ? 'disabled' : ''}>${pub ? '✓ Published' : 'Publish'}</button>
    </div></div>
  <div class="tabs jm-tabs">${[['review', `Node review <span class="chip">${okN}/${states.length}</span>`], ['map', 'Journey map'], ['sources', d.warehouse_evidence ? 'BigQuery evidence' : 'Sources & code'], ['edits', `Changes <span class="chip">${d.edits.length}</span>`]].map(([k, l]) => `<button class="${tab === k ? 'on' : ''}" onclick="JM.tab='${k}';render()">${l}</button>`).join('')}</div>
  ${tab === 'review' ? `${rubricCard(j)}
  <div class="jm-list"><div class="jm-head"><span>Node</span><span>Owner</span><span>Target*</span><span>Who recovers</span><span>Decision</span></div>
    ${states.map((st, i) => `<div class="jm-node ${JM.open === st.id ? 'open' : ''} ${nodeStatus(st)}" id="row-${esc(st.id)}" style="--i:${i}">
      <div class="jm-main" onclick="JMtoggle('${st.id}')">
        <div class="nl"><span class="num">${i + 1}</span><div><b>${esc(st.label)}</b><div class="cell-sub"><span class="kind k-${esc(st.kind)}">${esc(st.kind)}</span><span class="mono">${esc(st.id)}</span>${st.validity && !st.validity.valid ? '<span class="chip bad" title="' + esc(st.validity.definition || 'Not operational') + '">not operational</span>' : ''}${st.escalation_node ? '<span class="chip ok">▲ escalation</span>' : ''}${d.findings.some(f => f.state === st.id) ? '<span class="risk">⚠ code risk</span>' : ''}</div></div></div>
        <div>${reviewable(st) ? ownerCell(st) : `<span class="small muted">${esc(st.owner || '—')}</span>`}</div>
        <div>${targetCell(st)}</div>
        <div>${reviewable(st) ? tierPicker(st) : '<span class="muted small">Final state · no recovery</span>'}</div>
        <div class="jm-dec">${decisionCell(st, d)}</div>
      </div>
      <div class="jm-sub"><div class="jm-ev">${evidenceCell(st, d)}<span class="conf ${esc(st.confidence)}">● ${esc(st.confidence)} confidence</span><button class="lnk" onclick="JMtoggle('${st.id}')">${JM.open === st.id ? 'Hide details ▴' : 'Lineage, clock & evidence ▾'}</button></div>${checksCell(st, j)}</div>
      ${JM.open === st.id ? nodeDetail(st, d) : ''}
    </div>`).join('')}</div>
  <p class="small muted" style="margin-top:8px">* Proposed from measured p50 or a labelled estimate; not a documented customer SLA. Approving a node confirms its configuration; it never grants a tool. Any edit after approval re-opens that node and the journey.</p>` : ''}
  ${tab === 'map' ? `<div class="card"><div class="card-h"><h2>Journey map</h2><span class="muted small">${states.length} nodes · ${d.edges.length} transitions · ${d.sample.cases ?? 0} sample cases · click a node to review it</span></div>
    ${graph(states, d.edges, { sel: JM.open, findings: d.findings, click: 'JMpick' })}<p class="small muted" style="margin:6px 0 0">Edge labels show the observed hop time: p50 (p95, n). Green-stroked nodes are escalation nodes — the Analyst re-checks stuck runs there on the node's SLA, then on its next-best SLA. ● shows each node's recovery tier.</p></div>` : ''}
  ${tab === 'sources' ? sourcesCard(j) : ''}
  ${tab === 'edits' ? `<div class="card"><h2>Changes to the agent's draft</h2>${d.edits.length ? `<ul class="evidence">${d.edits.slice().reverse().map(e => `<li><span class="k">${clock(e.t)}</span><span><b>${esc(e.state)}</b> · ${Object.entries(e.diff).map(([k, v]) => `${k} ${esc(v.before)} → <b>${esc(v.after)}</b>`).join(', ')} <span class="muted small">by ${esc(e.by)}</span></span></li>`).join('')}</ul>` : '<p class="muted">No edits yet. The draft is exactly what the Journey Mapping Agent proposed.</p>'}
    ${j.versions.length ? `<h3 style="margin-top:14px">Published versions</h3><ul class="evidence">${j.versions.slice().reverse().map(v => `<li><span class="k mono">${v.id}</span><span>${esc(v.hash)} · ${clock(v.published_t)} · ${esc(v.approved_by)} ${why(v.approval)}</span></li>`).join('')}</ul>` : ''}</div>` : ''}`;
};
function sourcesCard(j) {
  const source = j.draft?.warehouse_evidence;
  if (source) {
    const job = `https://console.cloud.google.com/bigquery?project=${encodeURIComponent(source.billing_project)}&j=${encodeURIComponent(`bq:${source.location}:${source.job_id}`)}&page=queryresults`;
    return `<div class="card"><h2>Production BigQuery</h2><p class="mono">${esc(source.table)}</p>
      <p class="small muted">${source.window_days} days of observed transitions · latest status ${esc(source.latest_at)}</p>
      <a href="${esc(job)}" target="_blank" rel="noopener">Open BigQuery evidence job</a></div>`;
  }
  return `<div class="card"><div class="card-h"><h2>Systems of record</h2><span class="muted small">demo feeds and the production tables they stand in for</span><div class="grow"></div><a class="small" href="#/agents/source-discovery">Knowledge pack →</a></div>
    <table><thead><tr><th>System of record</th><th>Binding</th><th>Events</th><th>Freshness</th></tr></thead><tbody>
    ${j.sources.map(s => `<tr><td><b>${esc(s.name)}</b><div class="small muted">proves ${esc(s.prefix)}*</div></td><td class="mono small">${esc(s.table)}</td><td>${s.events.toLocaleString()}</td><td>${s.last_t == null ? '—' : `<span class="chip ${s.fresh ? 'ok' : 'warn'}">last ${clock(s.last_t)}</span>`}</td></tr>`).join('')}</tbody></table>
    <h3 style="margin-top:14px">Code: ${esc(j.repo.name)}</h3>
    <ul class="evidence">${j.repo.log.slice(0, 9).map(c => `<li><span class="k mono">${c.short}</span><span>${esc(c.subject)} <span class="muted small">· ${esc(c.author)} · ${c.date.slice(0, 10)}</span> ${c.sha === j.repo.deployed ? '<span class="chip ok">deployed</span>' : ''}</span></li>`).join('')}</ul></div>`;
}
window.JM = JM;
window.JMtoggle = id => { JM.open = JM.open === id ? null : id; render(); };
window.JMpick = id => { JM.open = id; JM.tab = 'review'; render().then(() => setTimeout(() => $('#row-' + CSS.escape(id))?.scrollIntoView({ block: 'center', behavior: 'smooth' }), 40)); };
window.pickState = window.JMpick;
window.JMcheck = (id, k, v) => { (JM.checks[id] = JM.checks[id] || {})[k] = v; render(); };
window.setTarget = (id, v, unit) => { const n = Number(v); if (!(n > 0)) return toast('Enter a positive target', true); editState(id, 'sla_min', Math.round(n * UNIT[unit] * 1000) / 1000); };
window.doDiscover = () => act(() => api('/api/journey/discover', { intent: $('#intent').value }), r => r.states.length ? 'Draft ready: review each node' : 'No operational states found');
window.editState = (id, field, value) => (delete JM.checks[id], act(() => api('/api/journey/edit', { state: id, changes: { [field]: field === 'sla_min' ? Number(value) : value } }), 'Change recorded on the draft · save or approve the node'));
window.saveNode = id => act(() => api('/api/journey/node/save', { state: id }), r => r.ok ? 'Node saved as draft' : (r.errors || []).join('; '));
window.reviewMonitor = () => {
  const journey = S.data.journey, draft = journey.draft;
  const dialog = document.createElement('dialog');
  const published = draft.status === 'published';
  dialog.innerHTML = `<h3>Analyst monitoring</h3>
    <p>Review the monitored path, status adapters and deadlines in seconds.</p>
    <label>Monitor settings<textarea rows="18" cols="72" spellcheck="false" ${published ? 'readonly' : ''}></textarea></label>
    <div class="row"><button class="btn close">Close</button>
    ${published ? '' : '<button class="btn primary save">Save settings</button>'}</div>`;
  const field = dialog.querySelector('textarea');
  field.value = JSON.stringify(draft.analyst_monitor || {}, null, 2);
  dialog.querySelector('.close').onclick = () => dialog.close();
  const save = dialog.querySelector('.save');
  if (save) save.onclick = async () => {
    try {
      const settings = JSON.parse(field.value);
      if (!settings || Array.isArray(settings) || typeof settings !== 'object') throw new Error('Enter a monitor settings object.');
      const result = await api('/api/journey/save', {analyst_monitor: settings, expected_digest: journey.review_digest});
      if (!result.ok) throw new Error(result.errors.join(', '));
      dialog.close(); toast('Monitor settings saved for journey approval'); await refresh(true);
    } catch (error) { toast(error.message, true); }
  };
  dialog.onclose = () => dialog.remove();
  document.body.append(dialog);
  dialog.showModal();
};
window.saveJourney = () => act(async () => { const r = await api('/api/journey/save', {}); const d = S.data.journey?.draft; if (r.ok && d && d.states.every(x => x.approval)) { await flow('manager', 'manager', 'Saved to Journeys'); go('journeys/' + r.id); } return r; }, r => r.ok ? `Journey saved as ${r.id}` : (r.errors || []).join('; '));
window.approveNode = id => act(() => api('/api/journey/node/approve', { state: id, checks: JM.checks[id] || {} }), r => {
  if (!r.ok) return (r.errors || []).join('; ');
  const st = S.data.journey.draft.states, i = st.findIndex(x => x.id === id), nx = st.slice(i + 1).concat(st.slice(0, i)).find(x => !x.approval && x.id !== id);
  JM.open = nx ? nx.id : null; return nx ? `Approved · next: ${nx.label}` : 'Node approved';
});
window.approveJourney = () => act(async () => { const r = await api('/api/journey/approve', { note: '' }); if (r.ok) await flow('manager', 'publisher', 'Journey approved'); return r; }, r => r.ok ? 'Journey configuration approved' : (r.errors || []).join('; '));
/* Direct approval: one explicit attestation by the Journey Manager covers the review checks for every
   remaining node, then each node is approved, the journey is saved and approved. All gates still apply
   (validity policy, digest binding, ledger records); a node that fails stops the run and says why. */
window.approveJourneyDirect = () => {
  const j = S.data.journey, d = j.draft;
  if (!d || d.status === 'published' || d.journey_approval) return;
  const pending = d.states.filter(x => !x.approval), checks = j.review_checks || [];
  if (!pending.length && d.saved_digest && !(j.approval_errors || []).length) return window.approveJourney();
  const dialog = document.createElement('dialog');
  dialog.className = 'jm-attest';
  dialog.innerHTML = `<h3>Approve this journey</h3>
    <p>${pending.length ? `${pending.length} node${pending.length > 1 ? 's' : ''} not yet individually approved.` : 'All nodes are approved.'} You can approve everything in one step. Each node is still checked against the validity policy and recorded in the ledger under your name.</p>
    <label class="attest"><input type="checkbox"><span>I have reviewed every node: ${checks.map(x => esc(x.label)).join('; ') || 'meaning, evidence, owner, clock and recovery tier'}.</span></label>
    <div class="row"><button class="btn close">Cancel</button><button class="btn primary go" disabled>Approve journey</button></div>`;
  const box = dialog.querySelector('input'), go_ = dialog.querySelector('.go');
  box.onchange = () => { go_.disabled = !box.checked; };
  dialog.querySelector('.close').onclick = () => dialog.close();
  go_.onclick = async () => {
    go_.disabled = true; go_.textContent = 'Approving…';
    try {
      const all = Object.fromEntries(checks.map(x => [x.id, true]));
      for (const st of pending) {
        const r = await api('/api/journey/node/approve', { state: st.id, checks: all });
        if (!r.ok) throw new Error(`${st.label}: ${(r.errors || []).join('; ')}`);
      }
      const sv = await api('/api/journey/save', {});
      if (!sv.ok) throw new Error((sv.errors || []).join('; '));
      const ap = await api('/api/journey/approve', { note: 'Approved directly by the Journey Manager.' });
      if (!ap.ok) throw new Error((ap.errors || []).join('; '));
      dialog.close(); toast('Journey approved'); await flow('manager', 'publisher', 'Journey approved'); await refresh(true);
    } catch (e) { toast(e.message, true); go_.disabled = false; go_.textContent = 'Approve journey'; await refresh(true); }
  };
  dialog.onclose = () => dialog.remove();
  document.body.append(dialog); dialog.showModal();
};
window.rebuildVahan = (id, btn) => { if (btn) { btn.disabled = true; btn.textContent = 'Reading BigQuery…'; }
  return act(() => api('/api/journey/rebuild-vahan', { journeybook_id: id }), r => r.ok ? `Rebuilt from BigQuery as ${r.id} · ${Array.isArray(r.nodes) ? r.nodes.length : r.nodes} nodes · approve the new version` : (r.errors || []).join('; ')); };
window.publishJourney = () => act(async () => { const r = await api('/api/journey/publish', {}); if (r.ok) { await flow('publisher', 'monitor', `${r.version.id} is live`); go('overview'); } return r; }, r => r.ok ? `Published ${r.version.id} · monitoring started` : (r.errors || []).join('; '));

/* ---- Journeys: list of journeys and saved versions (its own screen) ---- */
const JB = { search: '' };
window.renderJourneyBook = () => {};
async function loadJourneyBook() { try { S.data.journeybook = await api('/api/journeybook'); } catch { S.data.journeybook = S.data.journeybook || []; } }
const baseStudioJM = P.studio;
P.studio = async () => { await loadJourneyBook(); return baseStudioJM(); };
const tierMix = states => { const r = states.filter(reviewable); const n = t => r.filter(x => x.guardrail?.tier === t).length; return `<span class="mix"><i class="restricted" style="flex:${n('restricted')}"></i><i class="assisted" style="flex:${n('assisted')}"></i><i class="autonomous" style="flex:${n('autonomous')}"></i></span><span class="small muted">${n('restricted')} person · ${n('assisted')} signed · ${n('autonomous')} auto</span>`; };
const stChip = st => `<span class="chip ${st === 'published' ? 'ok' : st === 'approved' ? 'info' : 'warn'}">${esc(String(st || 'draft').replaceAll('_', ' '))}</span>`;
function nextAction(d) {
  if (!d) return '';
  if (!d.states.length) return `<button class="btn" onclick="go('studio')">Review source gaps →</button>`;
  const all = d.states.every(x => x.approval);
  if (d.status === 'published') return `<button class="btn" onclick="go('overview')">Open monitoring →</button>`;
  if (d.status === 'approved') return `<button class="btn ok" onclick="publishJourney()"
    ${S.data.journey?.activation_errors?.length ? 'disabled' : ''}>Publish</button>`;
  return `<button class="btn primary" onclick="approveJourneyDirect()">Approve journey</button>`;
  return `<button class="btn primary" onclick="go('studio')">${all ? 'Save journey' : 'Continue review'} →</button>`;
}
P.journeys = async () => {
  await loadJourneyBook();
  S.data.journey = await api('/api/journey');
  setTimeout(() => window.renderTop(), 0);
  const all = S.data.journeybook || [], d = S.data.journey.draft, selected = all.find(x => x.id === S.route[1]);
  if (S.route[1] && selected) return versionPage(selected, d);
  const groups = {}; all.forEach(x => (groups[x.identity] = groups[x.identity] || []).push(x));
  const rows = Object.values(groups).map(v => v.sort((p, q) => q.version - p.version)).filter(v => !JB.search || `${v[0].name} ${v[0].status}`.toLowerCase().includes(JB.search.toLowerCase()))
    .sort((p, q) => q[0].saved_t - p[0].saved_t);
  setTimeout(() => { const i = $('#jb-q'); if (i) i.oninput = () => { JB.search = i.value; render().then(() => { const n = $('#jb-q'); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }); }; }, 0);
  const okN = d ? d.states.filter(x => x.approval).length : 0;
  return `<div class="page-h"><div><span class="kicker">Design and publish</span><h1>Journeys</h1></div><div class="grow"></div><button class="btn primary" onclick="go('ask')">＋ New journey from a problem</button></div>
    ${d && d.status !== 'published' ? `<div class="jl-draft card" onclick="go('studio')">
      <div class="jl-l"><span class="kicker">Working draft</span><h2>${esc(d.journey_name || d.discovery?.title || S.sum?.journey?.name || 'Current draft')}</h2>
        <div class="row" style="gap:8px">${stChip(d.status)}<span class="small muted">${d.states.length} nodes · ${d.edges.length} transitions${d.discovery ? ` · from case “${esc(d.discovery.title || d.discovery.case)}”` : ''}</span></div></div>
      <div class="jl-p"><div class="row between"><b>${okN}/${d.states.length}</b><span class="small muted">nodes approved</span></div><div class="bar"><i style="width:${d.states.length ? Math.round(okN * 100 / d.states.length) : 0}%"></i></div>${tierMix(d.states)}</div>
      <div onclick="event.stopPropagation()">${nextAction(d)}</div></div>` : ''}
    ${gateNotice('Publishing blocked', S.data.journey.activation_errors || [])}
    <div class="row between" style="margin:22px 0 10px"><h2 style="margin:0">All journeys <span class="muted small">${Object.keys(groups).length} journey${Object.keys(groups).length === 1 ? '' : 's'} · ${all.length} version${all.length === 1 ? '' : 's'}</span></h2><input id="jb-q" type="text" placeholder="Search journeys" value="${esc(JB.search)}" style="max-width:260px"></div>
    ${rows.length ? `<div class="jl-grid">${rows.map(v => { const x = v[0], st = x.snapshot?.states || [], live = v.find(y => y.status === 'published'); return `<button class="jl-card" onclick="go('journeys/${esc(x.id)}')">
      <div class="row between"><span class="small muted">v${x.version}${v.length > 1 ? ` · ${v.length} versions` : ''}</span>${stChip(x.status)}</div>
      <b>${esc(x.name)}</b><span class="small muted">${x.nodes} nodes · saved ${clock(x.saved_t)}${live && live !== x ? ` · v${live.version} live` : ''}</span>${st.length ? tierMix(st) : ''}
      <span class="jl-vers">${v.slice().reverse().map(y => `<i class="${esc(y.status)}" title="v${y.version} · ${esc(y.status.replaceAll('_', ' '))}">v${y.version}</i>`).join('')}</span></button>`; }).join('')}</div>`
      : `<div class="card empty" style="padding:40px">No saved journeys yet. Start from a problem in Ask${d ? '' : `, or <a href="#/studio">map the demo service from code</a>`}.</div>`}`;
};
function versionDiff(a, b) {
  if (!b) return [];
  const A = Object.fromEntries((a.snapshot?.states || []).map(x => [x.id, x])), B = Object.fromEntries((b.snapshot?.states || []).map(x => [x.id, x]));
  const out = [];
  for (const id of Object.keys(A)) {
    const x = A[id], y = B[id];
    if (!y) { out.push(`<b>${esc(x.label)}</b> added`); continue; }
    const ch = [];
    if (x.label !== y.label) ch.push(`renamed from “${esc(y.label)}”`);
    if (x.owner !== y.owner) ch.push(`owner ${esc(y.owner)} → ${esc(x.owner)}`);
    if (x.sla_value !== y.sla_value || x.sla_unit !== y.sla_unit) ch.push(`target ${esc(y.sla_value ?? '—')} ${esc(y.sla_unit || '')} → ${esc(x.sla_value ?? '—')} ${esc(x.sla_unit || '')}`);
    if (x.guardrail?.tier !== y.guardrail?.tier) ch.push(`tier ${esc(y.guardrail?.tier)} → ${esc(x.guardrail?.tier)}`);
    if (ch.length) out.push(`<b>${esc(x.label)}</b>: ${ch.join(', ')}`);
  }
  Object.keys(B).filter(id => !A[id]).forEach(id => out.push(`<b>${esc(B[id].label)}</b> removed`));
  return out;
}
function versionPage(selected, cur) {
  const d = selected.snapshot || {}, states = d.states || [], isCur = cur && cur.journeybook_id === selected.id;
  const warehouse = d.warehouse_evidence;
  const versions = (S.data.journeybook || []).filter(x => x.identity === selected.identity).sort((p, q) => q.version - p.version);
  const prev = versions.find(x => x.version === selected.version - 1), diff = versionDiff(selected, prev);
  const draftHere = cur && cur.journey_id === selected.identity && !cur.journeybook_id && cur.status !== 'published';
  return `<div class="page-h"><div><span class="kicker"><a href="#/journeys">Journeys</a> / ${esc(selected.name)}</span><h1>${esc(selected.name)} <span class="muted" style="font-weight:500">v${selected.version}</span></h1></div><div class="grow"></div>${stChip(isCur ? cur.status : selected.status)}${isCur ? nextAction(cur) : ''}</div>
    ${isCur ? gates(S.data.journey, cur) : ''}
    ${isCur && cur.states.every(node => node.approval) ? gateNotice('Journey approval blocked', S.data.journey.approval_errors || []) : ''}
    ${isCur ? gateNotice('Publishing blocked', S.data.journey.activation_errors || []) : ''}
    <div class="jv">
      <aside class="jv-hist card"><h3>This journey’s history</h3>
        ${draftHere ? `<button class="jv-v draft" onclick="go('studio')"><span class="dot"></span><div><b>Working draft</b><span>${cur.states.filter(x => x.approval).length}/${cur.states.length} nodes approved</span></div></button>` : ''}
        ${versions.map(v => `<button class="jv-v ${v.id === selected.id ? 'on' : ''} ${esc(v.status)}" onclick="go('journeys/${esc(v.id)}')"><span class="dot"></span><div><b>v${v.version} · ${esc(v.status.replaceAll('_', ' '))}</b><span>saved ${clock(v.saved_t)} · ${v.nodes} nodes</span><span class="mono">${esc(v.id)}</span></div></button>`).join('')}
      </aside>
      <div class="jv-main">
        <div class="kpis" style="grid-template-columns:repeat(3,1fr)">
          <div class="kpi"><div class="l">Nodes</div><div class="v">${states.length}</div><div class="s">${(d.edges || []).length} transitions · ${states.filter(x => x.approval).length} approved</div></div>
          <div class="kpi"><div class="l">Who recovers</div><div class="v" style="font-size:15px;margin:10px 0 6px">${tierMix(states)}</div></div>
          <div class="kpi"><div class="l">Version digest</div><div class="v mono" style="font-size:15px;margin:8px 0">${esc((selected.digest || '').slice(0, 12))}</div><div class="s">${warehouse ? 'query' : 'code'} ${esc((selected.sha || '').slice(0, 7) || '—')}</div></div></div>
        ${d.source_gaps?.length ? `<details class="card"><summary>Source gaps outside the journey map</summary>
          <ul>${d.source_gaps.map(gap => `<li>${esc(gap)}</li>`).join('')}</ul></details>` : ''}
        ${prev ? `<div class="card jv-diff"><h3>Changes since v${prev.version}</h3>${diff.length ? `<ul>${diff.map(x => `<li>${x}</li>`).join('')}</ul>` : '<p class="muted small">No node changes.</p>'}</div>` : ''}
        <div class="card flush"><table class="jm-table"><thead><tr><th>Node</th>${warehouse ? '<th>BigQuery proof</th>' : ''}<th>Owner</th><th>Target*</th><th>Who recovers</th>${warehouse ? '' : '<th>Why</th>'}<th>Status</th></tr></thead><tbody>${states.map(x => `<tr><td><b>${esc(x.label)}</b><div class="cell-sub mono">${esc(x.id)}</div></td>${warehouse ? `<td><div class="small mono">${esc(x.source?.table || '')}</div><div class="cell-sub">${esc(x.production_sources?.[0]?.proof || '')}</div></td>` : ''}<td>${esc(x.owner || '—')}</td><td>${x.sla_value == null ? `<span class="muted">${reviewable(x) ? 'Unset' : 'Terminal'}</span>` : `${esc(x.sla_value)} ${esc(x.sla_unit)}`}</td><td>${tierChip(x.guardrail?.tier)}</td>${warehouse ? '' : `<td class="small">${(x.guardrail?.rubric || []).map(r => esc(RULE_TITLE(r).title)).join(', ')}</td>`}<td>${x.approval ? STATUS_CHIP.approved : STATUS_CHIP[x.draft_status === 'saved' ? 'saved' : 'unsaved']}</td></tr>`).join('')}</tbody></table></div>
        <p class="small muted" style="margin-top:8px">* Observed p50 or a labelled estimate, not a documented SLA.</p>
        ${isCur && cur.status !== 'published' ? `<a class="btn" href="#/studio">← Back to node review</a>` : ''}
      </div></div>`;
}

/* ---- Live monitor ---- */
P.live = async () => {
  const filter = S.route[1] || 'attention';
  const [j, runs] = await Promise.all([api('/api/journey'), api('/api/runs?' + new URLSearchParams({ status: filter === 'all' ? '' : filter, state: S.sel.liveState || '', q: S.sel.q || '' }))]);
  if (!j.active) return `<div class="empty card">Publish a journey in Journey Studio to start monitoring.</div>`;
  return `<div class="page-h"><div><span class="kicker">Monitor</span><h1>Live monitor</h1><p>The state machine records only proven states. Red numbers are runs past their SLA or in an exception.</p></div></div>
  <div class="card">${graph(j.active.states, j.active.edges, { live: j.live, overdue: j.overdue, flow: j.flow, terminal: j.terminal, sel: S.sel.liveState, click: 'pickLive' })}</div>
  <div class="card flush" style="margin-top:16px"><div class="row" style="padding:12px 14px">
    <div class="seg">${[['attention', 'Need attention'], ['active', 'In flight'], ['completed', 'Delivered'], ['all', 'All']].map(([k, l]) => `<button class="${filter === k ? 'on' : ''}" onclick="go('live/${k}')">${l}</button>`).join('')}</div>
    ${S.sel.liveState ? `<span class="chip brand">state: ${esc(S.sel.liveState)} <a href="javascript:pickLive(null)">✕</a></span>` : ''}
    <input type="text" placeholder="Search order or customer" value="${esc(S.sel.q || '')}" onchange="S.sel.q=this.value;render()"><span class="muted small">${runs.total} runs</span></div>
    <table><thead><tr><th>Order</th><th>Customer</th><th>State</th><th>In state</th><th>Payment</th><th>Problem</th><th>Owner</th></tr></thead><tbody>
    ${runs.runs.map(r => `<tr class="click" onclick="openRun('${r.id}')"><td class="mono">${r.id}</td><td>${esc(r.customer)} <span class="muted small">${inr(r.premium)}</span>${r.ticket ? ' <span class="chip warn">called</span>' : ''}</td>
      <td>${esc(r.state)} ${r.overdue ? '<span class="chip bad">overdue</span>' : r.status === 'exception' ? '<span class="chip human">exception</span>' : r.status === 'completed' ? '<span class="chip ok">delivered</span>' : ''}</td>
      <td>${age(S.sum.t - r.entered)}</td><td class="small">${esc(r.method)}${r.add_ons ? ` · ${r.add_ons} add-on${r.add_ons > 1 ? 's' : ''}` : ''}</td><td>${r.problem ? `<a href="#/problems/${r.problem}" onclick="event.stopPropagation()">${r.problem}</a>` : ''}</td><td class="small">${r.assignment ? esc(r.assignment) : ''}</td></tr>`).join('') || `<tr><td colspan="7" class="empty">Nothing here.</td></tr>`}
    </tbody></table></div>`;
};
window.pickLive = id => { S.sel.liveState = id; render(); };

/* ---- Problems ---- */
P.problems = async () => {
  const list = (S.sum.problems || []);
  const id = S.route[1] || (list[0] || {}).id;
  if (!list.length) return `<div class="page-h"><div><span class="kicker">Analyst Agent</span><h1>Problems</h1></div></div><div class="card empty">${S.sum.journey.active ? 'No problems detected yet.' : 'Publish the journey to start detection.'}</div>`;
  const p = id ? await api('/api/problems/' + id) : null;
  return `<div class="page-h"><div><span class="kicker">Analyst Agent</span><h1>Problems</h1><p>Each problem names the stuck step, the customer segment that explains it (with lift against everyone who passed the same step), the cause in code or business rules, and the impact.</p></div></div>
  <div class="split"><div class="card flush">${list.map(x => `<div class="list-item ${x.id === id ? 'on' : ''}" onclick="go('problems/${x.id}')"><div class="row"><span class="chip mono">${x.id}</span><span class="chip ${chipCls(x.class)}">${clsLabel(x.class)}</span>${statusChip(x.status)}</div><b style="margin-top:6px">${esc(x.title)}</b><span class="small muted">${x.open} stuck · ${x.recovered} recovered · ${inr(x.premium_at_risk)}</span></div>`).join('')}</div>
  <div>${p ? problemDetail(p) : ''}</div></div>`;
};
function problemDetail(p) {
  const rc = p.root_cause, f = p.fix_detail;
  const lt = (p.lift_table || []).map(r => `<div class="lift"><span>${esc(r.dim.replace('_', ' '))} = <b>${esc(r.value)}</b></span><span class="bar" title="${Math.round(r.coverage * 100)}% of stuck vs ${Math.round(r.baseline * 100)}% baseline"><i style="width:${Math.round(r.coverage * 100)}%"></i><u style="left:${Math.round(r.baseline * 100)}%"></u></span><span class="small"><b>${r.lift}×</b> lift</span></div>`).join('');
  return `<div class="card">
    <div class="row"><span class="chip mono">${p.id}</span><span class="chip ${chipCls(p.class)}">${clsLabel(p.class)}</span>${statusChip(p.status)}<span style="flex:1"></span>${conf(p.confidence)} ${why(p.decision)}</div>
    <div class="headline">${esc(p.title)}</div><p>${esc(p.headline)}</p>
    ${pipeline({ ...p, open: p.open_runs.length, recovered: (p.recovered_runs || []).length, fix_status: f && f.status })}
    <div class="grid g3" style="margin-top:14px">
      <div class="kpi"><div class="l">Stuck now</div><div class="v">${p.open_runs.length}</div><div class="s">of ${p.affected.length} affected</div></div>
      <div class="kpi"><div class="l">Premium waiting</div><div class="v">${inr(p.premium_at_risk)}</div><div class="s">oldest ${age(p.oldest_min)}</div></div>
      <div class="kpi ok"><div class="l">Recovered with proof</div><div class="v">${(p.recovered_runs || []).length}</div><div class="s">${p.assignments.map(([k, n]) => `${n} ${k[0]} ${k[1]}`).slice(0, 2).join(' · ')}</div></div>
    </div>
    <h3 style="margin-top:18px">Hypothesis</h3><div class="hypo">${esc(p.hypothesis)}</div>
    ${rc ? `<h3 style="margin-top:16px">Root cause in code</h3><div class="codebox"><span class="meta">${esc(rc.file)}:${rc.line}  ${esc(rc.fn)}()</span>${rc.kind === 'error' ? `<span class="del">${esc(rc.code)}</span><span class="meta">${esc(rc.error)}: ${esc(rc.message)}</span>` : `<span class="meta">sibling ${esc(rc.sibling.fn)}() publishes ${esc(rc.missing.join(', '))} — this path never does</span>`}</div>` : ''}
    <h3 style="margin-top:16px">What separates stuck customers</h3><div class="small muted">Bar = share of stuck runs · black tick = share of all runs through “${esc(p.state_label)}”</div>${lt}
    ${p.tickets && p.tickets.length ? `<h3 style="margin-top:16px">Customer voice (Pulse)</h3>${p.tickets.slice(0, 3).map(t => `<div class="quote">“${esc(t.text)}” <span class="small muted">— ${esc(t.channel)} · ${esc(t.id)} · ${esc(t.order)}</span></div>`).join('')}` : ''}
    ${p.comms ? commsBox(p) : ''}
    ${f ? `<h3 style="margin-top:16px">Engineering fix</h3><div class="row"><a class="btn" href="#/fixes/${f.id}">${f.id} · ${esc(f.title)}</a><span class="chip ${f.status === 'deployed' ? 'ok' : f.status === 'ready_for_review' ? 'info' : 'warn'}">${esc(f.status.replace(/_/g, ' '))}</span>${p.post_deploy ? `<span class="small">post-deploy: ${p.post_deploy.ok} healthy / ${p.post_deploy.stuck} stuck ${p.fix_verified ? '<span class="chip ok">verified</span>' : ''}</span>` : ''}</div>` : p.class === 'code_defect' ? `<div class="row" style="margin-top:12px"><button class="btn" onclick="act(()=>api('/api/problems/${p.id}/fix',{}),'Code-Fix Agent finished')">Ask Code-Fix Agent</button></div>` : ''}
  </div>
  <div class="card flush" style="margin-top:16px"><table><thead><tr><th>Order</th><th>Customer</th><th>State</th><th>Waiting</th><th>Payment</th></tr></thead><tbody>
  ${p.runs.slice(0, 25).map(r => `<tr class="click" onclick="openRun('${r.id}')"><td class="mono">${r.id}</td><td>${esc(r.customer)} ${r.ticket ? '<span class="chip warn">called</span>' : ''}</td><td>${esc(r.state)} ${r.status === 'completed' ? '<span class="chip ok">delivered</span>' : r.overdue || r.status === 'exception' ? '<span class="chip bad">stuck</span>' : ''}</td><td>${age(S.sum.t - r.entered)}</td><td class="small">${esc(r.method)} · ${r.add_ons} add-ons</td></tr>`).join('')}</tbody></table></div>`;
}
function commsBox(p) {
  const c = p.comms;
  return `<h3 style="margin-top:16px">Proactive customer update <span class="chip info">Assisted tier</span></h3><div class="comms">
    ${c.status === 'awaiting_signoff' ? `<textarea id="comms-${p.id}" rows="3">${esc(c.text)}</textarea><div class="row" style="margin-top:8px"><button class="btn primary sm" onclick="signComms('${p.id}',true)">Approve & send to ${c.customers.length} customer(s)</button><button class="btn sm" onclick="signComms('${p.id}',false)">Reject</button><span class="small muted">${esc(c.channel)} · drafted by Supervision Agent</span> ${why(c.decision)}</div>`
      : `<b>${c.status === 'sent' ? `Sent to ${c.customers.length} customer(s) by ${esc(c.signed_by)}` : c.status === 'withdrawn' ? 'Withdrawn — every customer recovered before sign-off' : 'Rejected by ' + esc(c.signed_by)}</b><p class="small" style="margin-top:6px">${esc(c.text)}</p>`}</div>`;
}
window.signComms = (pid, approve) => act(() => api(`/api/problems/${pid}/comms`, { approve, text: ($('#comms-' + pid) || {}).value }), approve ? 'Customer update sent' : 'Draft rejected');

/* ---- Recovery ---- */
P.recovery = async () => {
  const d = await api('/api/assignments');
  const A = d.assignments, now = S.sum.t;
  const approvals = A.filter(a => a.status === 'awaiting_approval');
  const doer = A.filter(a => a.executor === 'doer' && a.status === 'awaiting_proof');
  const verified = A.filter(a => a.status === 'verified').slice(0, 12);
  const inbox = A.filter(a => a.executor === 'human' && ['open', 'escalated'].includes(a.status)).sort((a, b) => a.due_t - b.due_t);
  const proof = A.filter(a => a.executor === 'human' && a.status === 'awaiting_proof');
  const comms = (S.sum.problems || []).filter(p => p.comms && p.comms.status === 'awaiting_signoff');
  const due = a => { const m = a.due_t - now; return `<span class="due ${m < 0 ? 'late' : ''}">${m < 0 ? `${age(-m)} late` : `due in ${age(m)}`}</span>`; };
  const groups = {};
  inbox.forEach(a => { (groups[a.problem || a.state] = groups[a.problem || a.state] || []).push(a); });
  return `<div class="page-h"><div><span class="kicker">Supervision Agent</span><h1>Recovery</h1><p>Every stuck customer has exactly one live owner. The Doer acts inside its guardrail tier; people get what needs judgement. Nothing closes until the source system proves the next state.</p></div></div>
  <div class="lanes">
    <div><div class="lane-h"><h2>Doer Agent</h2><span class="chip brand">${doer.length} awaiting proof</span></div>
      ${approvals.length ? `<div class="banner info"><span>✋</span><div><b>${approvals.length} Assisted-tier action(s) need sign-off</b><div class="row" style="margin-top:6px">${approvals.slice(0, 6).map(a => `<button class="btn sm" onclick="act(()=>api('/api/assignments/${a.id}/approve',{}),'Approved — Doer acting')">Approve ${a.run}</button>`).join('')}</div></div></div>` : ''}
      ${doer.slice(0, 10).map(a => `<div class="task doer"><div class="row between"><span class="tt">${esc(a.title)}</span>${due(a)}</div><div class="small muted">${a.run} · ${esc(a.customer)} · attempt ${a.attempt} · ${a.problem || ''}</div><div class="small mono">${a.receipts.map(r => r.receipt).join(', ')}</div><div class="small">Receipt is not proof — waiting for “${esc(a.state_label)}” to move. ${why(a.decision_action || a.decision)}</div></div>`).join('') || '<div class="empty">Doer queue is empty.</div>'}
      <h3 style="margin-top:14px">Recently verified</h3>${verified.map(a => `<div class="task" style="padding:7px 11px"><span class="chip ok">✓</span> <b>${a.run}</b> <span class="small muted">${esc(a.proof.state)} proven by ${esc(a.proof.source)} at ${clock(a.proof.t)} · ${a.executor === 'doer' ? 'Doer' : esc(a.done_by || a.assignee)}</span></div>`).join('') || '<div class="muted small">None yet.</div>'}
    </div>
    <div><div class="lane-h"><h2>Human inbox</h2><span class="chip human">${inbox.length} open</span><span class="chip bad">${inbox.filter(a => a.level > 0).length} escalated</span></div>
      ${Object.entries(groups).map(([g, items]) => `<div class="card" style="padding:12px 14px;margin-bottom:10px"><div class="row between"><b>${esc(items[0].title)}</b><span class="small muted">${g} · ${items.length} customer(s) · ${esc(items[0].team)} <button class="btn sm" onclick="doneAll('${items.map(a => a.id).join(',')}')">Mark all done</button></span></div>
        <ol>${(items[0].steps || []).map(s => `<li>${esc(s)}</li>`).join('')}</ol>
        ${items.slice(0, 8).map(a => `<div class="task ${a.level ? 'esc' : 'human'}"><div class="row between"><span><b>${a.run}</b> · ${esc(a.customer)} <span class="muted small">${esc(a.phone)} · ${inr(a.premium)}</span></span>${due(a)}</div>
          <div class="row between" style="margin-top:4px"><span class="small">${esc(a.assignee)}${a.level ? ` <span class="chip bad">L${a.level + 1} escalation</span>` : ''} ${a.ticket ? '<span class="chip warn">customer called</span>' : ''}</span><span><button class="btn ok sm" onclick="act(()=>api('/api/assignments/${a.id}/complete',{}),'Marked done — waiting for source evidence')">Mark done</button> ${why(a.decision)}</span></div></div>`).join('')}
        ${items.length > 8 ? `<div class="small muted">+${items.length - 8} more</div>` : ''}</div>`).join('') || '<div class="card empty">Inbox zero.</div>'}
      ${proof.length ? `<h3>Done by people, awaiting proof</h3>${proof.slice(0, 8).map(a => `<div class="task"><b>${a.run}</b> <span class="small muted">${esc(a.done_by)} marked done ${clock(a.done_t)} — waiting for source evidence</span></div>`).join('')}` : ''}
    </div>
    <div><div class="lane-h"><h2>Customer updates</h2><span class="chip info">Assisted tier</span></div>
      ${comms.map(p => `<div class="comms"><b>${p.id}: ${p.comms.customers.length} paid customer(s) waiting</b><p class="small" style="margin:6px 0">${esc(p.comms.text)}</p><div class="row"><button class="btn primary sm" onclick="signComms('${p.id}',true)">Approve & send</button><button class="btn sm" onclick="signComms('${p.id}',false)">Reject</button>${why(p.comms.decision)}</div></div>`).join('') || '<div class="muted small" style="margin-bottom:12px">No drafts awaiting sign-off.</div>'}
      <h3 style="margin-top:12px">Notifications sent</h3><ul class="feed">${d.notifications.slice(0, 20).map(n => `<li><span class="tm">${clock(n.t)}</span><span><b>${esc(n.to)}</b> · <span class="muted">${esc(n.channel)}</span><br>${esc(n.text)}</span></li>`).join('') || '<li class="muted">None yet.</li>'}</ul>
    </div>
  </div>`;
};

window.doneAll = ids => act(async () => { for (const id of ids.split(',')) await api(`/api/assignments/${id}/complete`, {}); }, 'Marked done — waiting for source evidence');

/* ---- Fixes ---- */
P.fixes = async () => {
  const fixes = await api('/api/fixes');
  if (!fixes.length) return `<div class="page-h"><div><span class="kicker">Code-Fix Agent</span><h1>Code fixes</h1></div></div><div class="card empty">No code defects yet. When the Analyst classifies a problem as a code defect with confidence ≥ 70%, the Code-Fix Agent learns the fix from Git.</div>`;
  const f = fixes.find(x => x.id === S.route[1]) || fixes.find(x => x.status === 'ready_for_review') || fixes[0];
  const prob = (S.sum.problems || []).find(p => p.id === f.problem) || {};
  return `<div class="page-h"><div><span class="kicker">Code-Fix Agent → Engineer → Release</span><h1>Code fixes</h1><p>The agent finds the commit that introduced the regression, re-applies the minimal inverse to today's code, clones a regression test from the repo's own tests, and proves fail-before / pass-after. A named engineer approves the release; the Analyst verifies it on real customers.</p></div></div>
  <div class="split"><div class="card flush">${fixes.map(x => `<div class="list-item ${x.id === f.id ? 'on' : ''}" onclick="go('fixes/${x.id}')"><div class="row"><span class="chip mono">${x.id}</span><span class="chip ${x.status === 'deployed' ? 'ok' : x.status === 'ready_for_review' ? 'info' : x.status === 'abstained' ? 'warn' : ''}">${esc(x.status.replace(/_/g, ' '))}</span></div><b style="margin-top:6px">${esc(x.title)}</b><span class="small muted">${x.problem}${x.branch ? ' · ' + esc(x.branch) : ''}</span></div>`).join('')}</div>
  <div>${f.status === 'abstained' ? `<div class="card"><h2>${esc(f.id)}: agent abstained</h2><p>${esc(f.abstain_reason)}</p>${why(f.decision)}</div>` : fixDetail(f, prob)}</div></div>`;
};
function diffBox(text) {
  return `<div class="codebox">${text.split('\n').map(l => `<span class="${l.startsWith('+') && !l.startsWith('+++') ? 'add' : l.startsWith('-') && !l.startsWith('---') ? 'del' : l.startsWith('@@') ? 'hunk' : /^(diff|index|---|\+\+\+)/.test(l) ? 'meta' : ''}">${esc(l) || ' '}</span>`).join('')}</div>`;
}
function fixDetail(f, prob) {
  const steps = [['Learned from Git', true], ['Bug reproduced by test', f.tests.reproduced], ['Patched & all tests pass', f.tests.after.ok], ['Engineer approved', !!f.approval], ['Released', f.status === 'deployed'], ['Verified on customers', !!prob.fix_verified]];
  const ni = steps.findIndex(s => !s[1]);
  const i = f.introducing;
  return `<div class="card"><div class="row"><span class="chip mono">${f.id}</span><span class="chip">${f.problem}</span><span class="mono small">${esc(f.branch)} @ ${f.commit.slice(0, 7)}</span><span style="flex:1"></span>${conf(f.confidence)} ${why(f.decision)}</div>
    <div class="headline">${esc(f.title)}</div><p class="muted">${esc(f.change)}</p>
    <div class="pipeline">${steps.map((s, k) => `<span class="${s[1] ? 'done' : k === ni ? 'now' : ''}">${s[1] ? '✓ ' : ''}${s[0]}</span>`).join('')}</div>
    ${f.status === 'ready_for_review' ? `<div class="banner info" style="margin-top:14px"><span>👩‍💻</span><div style="flex:1"><b>Engineering review</b>Approving merges ${esc(f.branch)} into main and deploys it. The running service switches to the new commit; the Analyst verifies on the next customers in the affected segment.
      <textarea id="fix-note" rows="2" style="margin-top:8px" placeholder="Review note (optional)"></textarea>
      <div class="row" style="margin-top:8px"><button class="btn primary" onclick="launchFix('${f.id}')">Approve & launch fix</button><button class="btn danger" onclick="rejectFix('${f.id}')">Reject</button></div></div></div>` : ''}
    ${f.status === 'deployed' ? `<div class="banner ok" style="margin-top:14px"><span>🚀</span><div><b>Released as ${esc(f.merged_sha.slice(0, 7))} at ${clock(f.deployed_t)}</b>${prob.fix_verified ? 'Verified: new customers in the segment pass this step within SLA.' : 'Post-deploy verification in progress — waiting for new customers in the affected segment.'}</div></div>` : ''}
  </div>
  <div class="grid g2" style="margin-top:16px">
    <div class="card"><h2>Learned from</h2><div class="row"><span class="chip mono">${i.sha.slice(0, 7)}</span><b>${esc(i.subject)}</b></div><p class="small muted">${esc(i.author)} · ${i.date.slice(0, 16).replace('T', ' ')}</p>${diffBox(i.diff)}</div>
    <div class="card"><h2>Proposed change</h2>${diffBox(f.diff)}</div>
  </div>
  <div class="card" style="margin-top:16px"><h2>Test evidence</h2><table><thead><tr><th>Test</th><th>Before patch</th><th>After patch</th></tr></thead><tbody>
    ${f.tests.after.cases.map(c => { const b = f.tests.before.cases.find(x => x.name === c.name); return `<tr><td class="mono small">${esc(c.name)}</td><td>${b ? (b.ok ? '<span class="chip ok">pass</span>' : '<span class="chip bad">fail</span>') : '—'}</td><td>${c.ok ? '<span class="chip ok">pass</span>' : '<span class="chip bad">fail</span>'}</td></tr>`; }).join('')}
  </tbody></table><p class="small muted" style="margin-top:8px">Ran in an isolated worktree with the repository's own unittest suite (${f.tests.after.seconds}s).</p></div>`;
}
window.launchFix = id => act(() => api(`/api/fixes/${id}/launch`, { note: ($('#fix-note') || {}).value || '' }), 'Fix merged and deployed — verifying on customers');
window.rejectFix = id => act(() => api(`/api/fixes/${id}/reject`, { note: ($('#fix-note') || {}).value || '' }), 'Fix rejected');

/* ---- Ledger ---- */
P.ledger = async () => {
  const skill = S.sel.ledgerSkill || '';
  const d = await api('/api/ledger?' + new URLSearchParams({ skill }));
  const skills = ['', 'journey-mapping', 'source-discovery', 'publisher', 'analyst', 'supervision', 'doer', 'code-fix', 'release', 'human'];
  return `<div class="page-h"><div><span class="kicker">Explainability</span><h1>Decision ledger</h1><p>Append-only record of every agent and human decision: reasoning, evidence, confidence, alternatives considered, the policy applied and every tool call — including blocked ones.</p></div></div>
  <div class="card flush"><div class="row" style="padding:12px 14px"><div class="seg">${skills.map(s => `<button class="${s === skill ? 'on' : ''}" onclick="S.sel.ledgerSkill='${s}';render()">${s || 'All'}</button>`).join('')}</div><span class="muted small">${d.total} decisions</span></div>
  <table><thead><tr><th>Time</th><th>Decision</th><th>By</th><th>Kind</th><th>Confidence</th><th>Outcome</th></tr></thead><tbody>
  ${d.items.map(x => `<tr class="click" onclick="openDecision('${x.id}')"><td class="mono small">${clock(x.t)}<br><span class="muted">${x.id}</span></td><td><b>${esc(x.title)}</b><div class="small muted">${esc((x.summary || '').slice(0, 160))}</div></td><td class="small">${esc(x.actor)}${x.skill_version ? `<br><span class="muted mono">${esc(x.skill)}@${x.skill_version}</span>` : ''}</td><td><span class="chip">${esc(x.kind)}</span></td><td>${conf(x.confidence)}</td><td><span class="chip ${['denied', 'blocked', 'rejected'].includes(x.outcome) ? 'bad' : ['verified', 'approved', 'active', 'deployed'].includes(x.outcome) ? 'ok' : ''}">${esc(x.outcome || '')}</span></td></tr>`).join('')}
  </tbody></table></div>`;
};
window.openDecision = async id => {
  const d = await api('/api/ledger/' + id);
  if (!d) return;
  drawer(`<div><span class="kicker">${esc(d.id)} · ${esc(d.kind)}</span><h2 style="margin:4px 0 0;font-size:17px">${esc(d.title)}</h2><div class="small muted">${esc(d.actor)}${d.skill_version ? ` · <span class="mono">${esc(d.skill)}@${d.skill_version}</span>` : ''} · ${clock(d.t)}</div></div>`,
    `<section><p>${esc(d.summary)}</p>${d.confidence ? `<div>Confidence ${conf(d.confidence)} <span class="chip">${d.confidence.level}</span></div>` : ''}</section>
    ${d.reasoning && d.reasoning.length ? `<section><h3>Reasoning</h3><ol class="reasoning">${d.reasoning.map(r => `<li>${esc(r)}</li>`).join('')}</ol></section>` : ''}
    ${d.evidence && d.evidence.length ? `<section><h3>Evidence</h3><ul class="evidence">${d.evidence.map(e => `<li><span class="k">${esc(e.type)}</span><span><b>${esc(e.label || '')}</b> ${e.type === 'decision' && e.ref ? `<button class="why" onclick="openDecision('${e.ref}')">${e.ref}</button>` : `<span class="mono small">${esc(e.ref || '')}</span>`}</span></li>`).join('')}</ul></section>` : ''}
    ${d.alternatives && d.alternatives.length ? `<section><h3>Alternatives considered</h3><ul class="evidence">${d.alternatives.map(a => `<li><span class="k">rejected</span><span><b>${esc(a.option)}</b> — ${esc(a.why_not)}</span></li>`).join('')}</ul></section>` : ''}
    ${d.policy && d.policy.length ? `<section><h3>Policy & guardrails applied</h3><ul class="evidence">${d.policy.map(p => `<li><span class="k">rule</span><span>${esc(p)}</span></li>`).join('')}</ul></section>` : ''}
    ${d.tool_calls && d.tool_calls.length ? `<section><h3>Tool calls</h3><ul class="evidence">${d.tool_calls.map(t => `<li><span class="k">${t.allowed ? 'granted' : '<span style="color:var(--bad)">denied</span>'}</span><span class="mono small">${esc(t.tool)}${t.args ? '(' + t.args.map(esc).join(', ') + ')' : ''}</span> ${t.side_effect ? '<span class="chip warn">side effect</span>' : ''}</li>`).join('')}</ul></section>` : ''}
    <section><h3>Outcome</h3><span class="chip">${esc(d.outcome || '—')}</span> ${d.subject ? `<span class="small muted">subject ${esc(d.subject.type)} ${d.subject.id ? refLink(d.subject.id) || esc(d.subject.id) : ''}</span>` : ''}</section>`);
};

/* ---- Run drawer ---- */
window.openRun = async id => {
  const d = await api('/api/runs/' + id);
  const o = d.order, r = d.run;
  const items = [];
  d.events.forEach(e => items.push({ t: e.t, cls: '', html: `<b>${esc(e.name)}</b> <span class="small muted">proven by ${esc(e.source)}</span><div class="small mono">${esc(e.handler)}() · ${esc(e.file)}:${e.line}@${esc(e.sha)}</div>` }));
  d.errors.forEach(e => items.push({ t: e.t, cls: 'err', html: `<b>${esc(e.type)}</b> in ${esc(e.handler)}() <span class="small mono">${esc(e.file)}:${e.line}</span><div class="small">${esc(e.message)}</div>` }));
  d.assignments.forEach(a => a.history.forEach(h => items.push({ t: h.t, cls: a.executor === 'doer' ? 'act' : 'hum', html: `<span class="small">${esc(a.id)} · ${esc(h.what)}</span> ${h.ref ? why(h.ref) : ''}` })));
  if (o.ticket) items.push({ t: o.ticket.t, cls: 'hum', html: `<b>Customer contacted support</b> (${esc(o.ticket.channel)} ${esc(o.ticket.id)})<div class="quote">“${esc(o.ticket.text)}”</div>` });
  items.sort((a, b) => a.t - b.t);
  if (r && ['active', 'exception'].includes(r.status)) items.push({ t: S.sum.t, cls: 'wait', html: `<b>Waiting in “${esc(r.state)}”</b> for ${age(S.sum.t - r.entered)}${d.sla ? ` · SLA ${d.sla} min` : ''} ${r.overdue ? '<span class="chip bad">overdue</span>' : r.evidence_pending ? '<span class="chip warn">evidence pending (source lag)</span>' : ''}` });
  drawer(`<div><span class="kicker">Customer run</span><h2 style="margin:4px 0 0;font-size:17px">${esc(o.id)} · ${esc(o.customer)}</h2><div class="row small" style="margin-top:4px"><span class="chip">${inr(o.premium)}</span><span class="chip">${esc(o.payment_method)}</span><span class="chip">${o.add_ons} add-ons</span><span class="chip">${esc(o.vehicle)}</span><span class="chip">${esc(o.city)}</span>${r ? `<span class="chip ${r.status === 'completed' ? 'ok' : r.overdue ? 'bad' : ''}">${esc(r.status)}</span>` : ''}</div></div>`,
    `${d.problem ? `<section><div class="banner risk"><span>!</span><div><b>${d.problem.id}: ${esc(d.problem.title)}</b><a href="#/problems/${d.problem.id}" onclick="closeDrawer()">Open problem →</a></div></div></section>` : ''}
     <section><h3>Timeline</h3><ul class="timeline">${items.map(x => `<li class="${x.cls}"><div class="tm">${clock(x.t)}</div>${x.html}</li>`).join('')}</ul></section>
     <section><p class="small muted">Green = state proven by its system of record. Purple = Doer action (receipt only). Amber = person. Red = service error.</p></section>`);
};

/* ---- Agents & skills ---- */
function analystMonitor(monitor) {
  const messages = {
    awaiting_policy: 'Approve and publish a journey with Analyst monitoring to begin tracking cases.',
    awaiting_assessments: 'The policy is published. Waiting for the first case assessments.',
    external_worker: 'This policy uses an external monitoring worker. Its case history is available in that worker’s database.',
    unavailable: 'Analyst case history is temporarily unavailable.'
  };
  const policy = monitor.policy;
  if (!policy) {
    return `<section class="card analyst-monitor"><h2>Case monitoring</h2><p class="muted">${esc(messages[monitor.status])}</p></section>`;
  }
  const status = [
    ['On Track', 'On track', 'ok'],
    ['SLA Breach Risk', 'At risk', 'warn'],
    ['SLA Breached', 'Breached', 'bad']
  ];
  const time = new Intl.DateTimeFormat('en-IN', {
    timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
  });
  const displayTime = iso => iso ? `<time datetime="${esc(iso)}" title="${esc(iso)}">${time.format(new Date(iso))}</time>` : '—';
  const rows = status.flatMap(([key, , tone]) => monitor.examples.filter(row => row.classification === key).map(row => `
    <tr>
      <td><span class="chip ${tone}">${esc(row.classification)}</span></td>
      <td><span class="mono small" title="${esc(row.case_id || row.case_ref)}">${esc((row.case_id || row.case_ref).slice(0, 16))}…</span></td>
      <td class="mono small">${esc(row.node_id || '—')}</td>
      <td>${displayTime(row.checked_at)}<span class="cell-sub muted">Check ${esc(row.generation)}</span></td>
      <td>${displayTime(row.due_at)}</td>
      <td>${displayTime(row.next_check?.at)}<span class="cell-sub mono">${esc(row.next_check?.escalation_node_id || '')}</span></td>
      <td>${row.pending_handoff ? `Pending · rev ${esc(row.revision)}` : '—'}</td>
    </tr>`)).join('');
  const cards = [...status.map(([key, label, tone]) => [monitor.counts[key] || 0, label, tone]),
    [monitor.checks, 'SQLite assessments', ''], [monitor.handoffs, 'Pending Supervisor handoffs', '']];
  return `<section class="card analyst-monitor">
    <div class="card-h"><h2>Case monitoring</h2><div class="grow"></div>
      ${policy.fixture_only ? `<span class="chip info">Simulation · ${S.sum?.paused ? 'clock paused' : 'demo clock'}</span>` : ''}
    </div>
    <p class="small muted">Policy ${esc(policy.version)} · ${esc(policy.node_info.length)} monitored transitions · ${esc(policy.escalation_nodes.length)} escalation spans · ${esc(policy.customer_sla.approved_sla_s ?? policy.customer_sla.p50_s)}s customer SLA · <a href="/api/journey/analyst-policy?version=${encodeURIComponent(policy.version)}" target="_blank" rel="noopener">View Mapper payload ↗</a></p>
    ${monitor.status === 'monitoring' ? `
      <div class="analyst-kpis">${cards.map(([value, label, tone]) => `<div class="kpi ${tone}"><div class="v">${Number(value).toLocaleString('en-IN')}</div><div class="l">${esc(label)}</div></div>`).join('')}</div>
      ${rows ? `<h3>Latest case check by SLA status <span class="small muted">· IST</span></h3>
        <div class="analyst-table"><table><thead><tr><th>SLA status</th><th>Case</th><th>Trigger node</th><th>Last checked</th><th>SLA deadline</th><th>Next escalation check</th><th>Supervisor inbox</th></tr></thead><tbody>${rows}</tbody></table></div>` :
        '<p class="small muted">No current cases with an SLA classification.</p>'}
    ` : `<p class="muted">${esc(messages[monitor.status])}</p>`}
  </section>`;
}


function skillWorkflow(skill) {
  if (!skill.workflow_diagram) return '';
  const diagram = esc(skill.workflow_diagram);
  return `<section class="card skill-workflow" aria-labelledby="skill-workflow-title">
    <div class="card-h">
      <h2 id="skill-workflow-title">Workflow</h2>
      <div class="grow"></div>
      <a class="small" href="${diagram}" target="_blank" rel="noopener">Open full size ↗</a>
    </div>
    <div class="skill-workflow-viewport" tabindex="0" aria-label="Workflow diagram">
      <img src="${diagram}" alt="${esc(skill.title)} workflow, showing inputs, decisions and outputs" decoding="async">
    </div>
  </section>`;
}

P.agents = async () => {
  const name = S.route[1];
  if (name) {
    const isAnalyst = name === 'analyst';
    const [s, monitor] = await Promise.all([
      api('/api/skills/' + name),
      isAnalyst ? api('/api/analyst/monitor').catch(() => ({status: 'unavailable'})) : null
    ]);
    return `<div class="page-h"><div><span class="kicker"><a href="#/agents">Agents & skills</a> / ${esc(s.name)}</span><h1>${esc(s.title)}</h1>
      <p>${isAnalyst ? 'Track individual cases against the published journey policy and review cases flagged for the Supervisor.' : esc(s.description)}</p></div></div>
    ${isAnalyst ? analystMonitor(monitor) : ''}
    <div class="grid g-main"><div class="stack">
      ${skillWorkflow(s)}
      <div class="card md">${md(isAnalyst ? s.body.replace(/^# Analyst Agent/m, '# Problem diagnosis') : s.body)}</div>
    </div>
    <div class="stack"><div class="card"><h2>${isAnalyst ? 'Diagnosis skill contract' : 'Contract'}</h2><dl class="kv"><dt>Version</dt><dd class="mono">${esc(s.version)}</dd><dt>HLD box</dt><dd>${esc(s.hld_box)}</dd><dt>Role</dt><dd>${esc(s.role)}</dd><dt>Autonomy</dt><dd>${esc(s.autonomy)}</dd><dt>Maintainers</dt><dd>${(s.maintainers || []).map(esc).join('<br>')}</dd><dt>Path</dt><dd class="mono small">${esc(s.path)}/SKILL.md</dd></dl>
      <h3 style="margin-top:14px">Granted tools (enforced)</h3><div class="row">${s.tools.map(t => `<span class="chip mono">${esc(t)}</span>`).join('')}</div>
      <h3 style="margin-top:14px">Guardrails</h3><ul class="evidence">${s.guardrails.map(g => `<li><span class="k">rule</span><span>${esc(g)}</span></li>`).join('')}</ul>
      <h3 style="margin-top:14px">Abstains when</h3><ul class="evidence">${s.abstains_when.map(g => `<li><span class="k">stop</span><span>${esc(g)}</span></li>`).join('')}</ul>
      <h3 style="margin-top:14px">Outputs</h3><ul class="evidence">${s.outputs.map(g => `<li><span class="k">out</span><span>${esc(g)}</span></li>`).join('')}</ul></div>
      <div class="card"><h2>Evals</h2><ul class="evidence">${(s.evals || []).map(e => `<li><span class="k mono">${esc(e.id)}</span><span class="mono small">${esc(JSON.stringify(e.expect))}</span></li>`).join('')}</ul><p class="small muted">Run by <span class="mono">tests/test_owe_platform.py</span>.</p></div>
      <div class="row"><button class="btn" onclick="S.sel.ledgerSkill='${esc(s.name)}';go('ledger')">See this skill's decisions →</button></div></div></div>`;
  }
  const d = S.data.skills = await api('/api/skills');
  const byName = Object.fromEntries(d.skills.map(s => [s.name, s]));
  const lanes = [...new Set(d.hld.map(h => h.lane))];
  return `<div class="page-h"><div><span class="kicker">Architecture</span><h1>Agents & skills</h1><p>Every agent is a skill package — <span class="mono">SKILL.md</span> contract, implementation and evals — loaded at boot. Tool grants are enforced by the runtime, not by prompts, and every decision records the skill version that made it.</p></div></div>
  <div class="card">${lanes.map(l => `<div class="hld"><div class="lane-t">${esc(l)}</div>${d.hld.filter(h => h.lane === l).map(h => { const s = h.skill && byName[h.skill]; return `<div class="hbox ${h.human ? 'human' : s ? '' : 'sys'}" ${s ? `onclick="go('agents/${s.name}')"` : ''}><b>${esc(h.box)}</b><span>${esc(h.text)}</span>${s ? `<span class="live"><span class="chip brand mono">${s.decisions}</span></span><div class="small mono" style="margin-top:6px;color:var(--brand)">${esc(s.name)}@${esc(s.version)}</div>` : h.human ? '<div class="small" style="margin-top:6px;color:var(--human)">human in the loop</div>' : '<div class="small muted" style="margin-top:6px">platform core</div>'}</div>`; }).join('')}</div>`).join('')}</div>
  <div class="card flush" style="margin-top:16px"><div style="padding:12px 14px"><h2>Tool registry</h2><p class="small muted">Side-effecting tools are flagged and audited. A skill calling a tool not in its SKILL.md is blocked and recorded in the ledger.</p></div>
  <table><thead><tr><th>Tool</th><th>Side effect</th><th>Granted to</th><th>Description</th></tr></thead><tbody>${d.tools.map(t => `<tr><td class="mono">${esc(t.name)}</td><td>${t.side_effect ? '<span class="chip warn">yes</span>' : '<span class="chip">read</span>'}</td><td class="small">${d.skills.filter(s => s.tools.includes(t.name)).map(s => esc(s.name)).join(', ') || '<span class="muted">engine only</span>'}</td><td class="small">${esc(t.doc)}</td></tr>`).join('')}</tbody></table></div>`;
};
function md(src) {
  const lines = src.split('\n'); let out = '', list = null;
  const inline = s => esc(s).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>').replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<u>$1</u>');
  const close = () => { if (list) { out += `</${list}>`; list = null; } };
  for (const l of lines) {
    let m;
    if ((m = l.match(/^(#{1,3}) (.*)/))) { close(); out += `<h${m[1].length}>${inline(m[2])}</h${m[1].length}>`; }
    else if ((m = l.match(/^\s*(\d+)\. (.*)/))) { if (list !== 'ol') { close(); out += '<ol>'; list = 'ol'; } out += `<li>${inline(m[2])}</li>`; }
    else if ((m = l.match(/^\s*[*-] (.*)/))) { if (list !== 'ul') { close(); out += '<ul>'; list = 'ul'; } out += `<li>${inline(m[1])}</li>`; }
    else if (!l.trim()) close();
    else if (list) out = out.replace(/<\/li>$/, ' ' + inline(l.trim()) + '</li>');
    else out += `<p>${inline(l)}</p>`;
  }
  close(); return out;
}

/* ---- Settings ---- */
P.settings = async () => {
  const s = S.settings = await api('/api/settings');
  const num = (k, label, help) => `<div><label class="small muted">${label}</label><input type="number" value="${s[k]}" onchange="saveSetting('${k}', Number(this.value))"><div class="small muted">${help}</div></div>`;
  return `<div class="page-h"><div><span class="kicker">Workspace</span><h1>Settings</h1><p>Operational knobs. Guardrail tiers are not here on purpose: they are approved by the Journey Manager and locked into each published journey version.</p></div></div>
  <div class="grid g2"><div class="card"><h2>Recovery</h2><div class="grid g2">
    ${num('doer_recovery_sla', 'Doer recovery SLA (min)', 'Time for proof after a Doer action.')}
    ${num('human_recovery_sla', 'Human recovery SLA (min)', 'Per escalation level.')}
    ${num('doer_max_attempts', 'Doer attempts before a person', 'Reset when a fix is released.')}
    ${num('analyst_every', 'Analyst cadence (min)', 'Virtual minutes between runs.')}</div>
    <label class="row" style="margin-top:14px"><input type="checkbox" ${s.auto_code_fix ? 'checked' : ''} onchange="saveSetting('auto_code_fix', this.checked)"> Code-Fix Agent runs automatically on code defects (confidence ≥ 70%)</label>
    <label class="row" style="margin-top:8px"><input type="checkbox" ${s.demo_specialists ? 'checked' : ''} onchange="saveSetting('demo_specialists', this.checked)"> Demo autopilot: specialists clear their inbox after a realistic delay</label>
    <h3 style="margin-top:16px">Escalation ladder</h3><p>${s.escalation.map(esc).join(' → ')}</p>
    <table><tbody>${Object.entries(s.people).map(([t, p]) => `<tr><td><b>${esc(t)}</b></td><td class="small">${p.map(esc).join(' → ')}</td></tr>`).join('')}</tbody></table></div>
  <div class="stack"><div class="card"><h2>Source freshness</h2><p class="small muted">Some systems of record land late. A run is only called overdue once the proving source is complete past its deadline; until then it is “evidence pending”. Production lag measured on 5 Dec 2026: SureOS comms ~1–6 h, SES email events ~3.6 days.</p>
    ${Object.entries(s.source_lag).map(([k, v]) => `<div class="row" style="margin-top:8px"><span style="width:200px">${esc(k)}</span><input type="number" value="${v}" style="width:90px" onchange="saveLag('${esc(k)}', Number(this.value))"><span class="small muted">demo minutes</span></div>`).join('')}</div>
    <div class="card"><h2>People</h2><div class="grid g2"><div><label class="small muted">Journey Manager</label><input type="text" value="${esc(s.journey_manager)}" onchange="saveSetting('journey_manager', this.value)"></div><div><label class="small muted">Engineering reviewer</label><input type="text" value="${esc(s.engineer)}" onchange="saveSetting('engineer', this.value)"></div></div></div>
    <div class="card"><h2>Simulation</h2><p class="small muted">The demo runs the real service code from the Git repo on a virtual clock. Resetting rebuilds the repo, six hours of history and an unpublished journey.</p><button class="btn danger" onclick="resetDemo()">Reset demo</button></div></div></div>`;
};
window.saveSetting = (k, v) => act(() => api('/api/settings', { [k]: v }), 'Saved');
window.saveLag = (k, v) => act(() => api('/api/settings', { source_lag: { ...S.settings.source_lag, [k]: v } }), 'Saved');
window.resetDemo = () => { if (confirm('Reset the demo? All state will be rebuilt.')) act(() => api('/api/reset', { confirm: true }), 'Demo reset'); };

/* ---------------- stage transitions: one moment of motion between HLD stages ---------------- */
const STAGES = [['ask', 'Ask'], ['discovery', 'Brief & Discovery'], ['mapping', 'Journey Mapping'], ['manager', 'Journey Manager'], ['publisher', 'Publish'], ['monitor', 'Monitor']];
window.flow = (from, to, label) => new Promise(done => {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return done();
  const fi = STAGES.findIndex(x => x[0] === from), ti = STAGES.findIndex(x => x[0] === to);
  let o = $('#flow'); if (!o) { o = document.createElement('div'); o.id = 'flow'; document.body.appendChild(o); }
  o.innerHTML = `<div class="flow-card"><div class="flow-track">${STAGES.map((s, i) => `<div class="fs ${i < fi ? 'done' : i === fi ? 'from' : i === ti ? 'to' : i < ti ? 'pass' : ''}"><span class="dotc"></span><b>${s[1]}</b></div>`).join('<i class="fl"></i>')}</div>
    <div class="flow-beam" style="--from:${fi};--to:${ti};--n:${STAGES.length}"></div>
    <div class="flow-msg"><b>${esc(STAGES[ti]?.[1] || '')}</b>${label ? `<span>${esc(String(label).slice(0, 90))}</span>` : ''}</div></div>`;
  o.className = 'on';
  clearTimeout(o._t); o._t = setTimeout(() => { o.className = 'out'; setTimeout(() => { o.className = ''; done(); }, 260); }, 1500);
});
window.flow.close = () => { const o = $('#flow'); if (o) o.className = ''; };

/* ---------------- drawer, routing, loop ---------------- */
function drawer(head, body) {
  const d = $('#drawer');
  d.innerHTML = `<div class="dh"><div style="flex:1">${head}</div><button class="btn ghost" onclick="closeDrawer()" aria-label="Close">✕</button></div><div class="db">${body}</div>`;
  d.classList.add('open'); d.setAttribute('aria-hidden', 'false'); $('#scrim').hidden = false;
}
window.closeDrawer = () => { $('#drawer').classList.remove('open'); $('#drawer').setAttribute('aria-hidden', 'true'); $('#scrim').hidden = true; };
$('#scrim').onclick = closeDrawer;
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeDrawer(); });
window.go = path => { location.hash = '#/' + path; };
window.act = act; window.api = api; window.S = S;

let renderSeq = 0;
async function render() {
  const page = S.route[0] || 'ask';
  const fn = P[page] || P.ask || P.overview;
  const seq = ++renderSeq;
  try {
    const html = await fn();
    if (seq !== renderSeq) return;
    const main = $('#main'), y = window.scrollY, swap = S.lastPage !== page;
    S.lastPage = page;
    const put = () => { main.innerHTML = html; if (swap) { main.classList.remove('enter'); void main.offsetWidth; main.classList.add('enter'); } else { main.classList.remove('enter'); window.scrollTo(0, y); } };
    put();
  } catch (e) { $('#main').innerHTML = `<div class="card empty">Could not load: ${esc(e.message)}</div>`; }
}
function interacting() {
  const a = document.activeElement;
  return a && $('#main').contains(a) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(a.tagName);
}
async function refresh(force) {
  try { S.sum = await api('/api/summary'); } catch { return; }
  if (!S.settings) S.settings = await api('/api/settings').catch(() => ({}));
  renderTop(); renderNav();
  const page = S.route[0] || 'ask';
  if (interacting() || window.getSelection().toString()) return;
  if (force || ['overview', 'live', 'recovery', 'problems'].includes(page)) {
    await render();
  } else if (page === 'agents' && S.route[1] === 'analyst') {
    const panel = $('#main .analyst-monitor');
    if (!panel) return;
    const monitor = await api('/api/analyst/monitor').catch(() => ({status: 'unavailable'}));
    if (panel.isConnected) panel.outerHTML = analystMonitor(monitor);
  }
}
function route() {
  S.route = (location.hash.replace(/^#\/?/, '') || 'ask').split('/');
  renderNav(); render(); window.scrollTo(0, 0);
}
window.addEventListener('hashchange', route);
(async () => { await refresh(); route(); setInterval(refresh, 2000); })();
