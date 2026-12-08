/* Ask OWE · Casebook · Source Atlas — pages inside the OWE console (uses app.js: S, P, api, esc, toast, drawer, go). */
'use strict';
(() => {
const D = {
  cases: [], health: null, models: null, case: null, caseId: null, events: [], open: new Set(), tab: 'trace',
  q: '', f: 'all', es: null, stick: true, atlas: null, aQ: '', aKind: '', aStatus: '', aTag: '', aTab: 'sources',
  provider: 'bifrost', model: null,
};
const PAGES = ['ask', 'cases', 'atlas'];
const isDx = () => PAGES.includes(S.route[0] || 'ask');
const bytes = n => { n = Number(n || 0); const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return (i ? n.toFixed(n < 10 ? 1 : 0) : n) + ' ' + u[i]; };
const ago = iso => { if (!iso) return ''; const s = (Date.now() - Date.parse(iso)) / 1000; return s < 60 ? 'just now' : s < 3600 ? Math.floor(s / 60) + 'm ago' : s < 86400 ? Math.floor(s / 3600) + 'h ago' : Math.floor(s / 86400) + 'd ago'; };
const dur = s => { s = Math.max(0, Math.round(s)); return s < 60 ? s + 's' : Math.floor(s / 60) + 'm ' + (s % 60) + 's'; };
const later = fn => setTimeout(fn, 0);
const ORIGIN = { bigquery: 'Live BigQuery', atlas: 'Source Atlas', cache: 'Query cache', events: 'Event catalog', code: 'Code' };
const oName = k => D.health?.demo && k === 'bigquery' ? 'Demo warehouse' : (ORIGIN[k] || k);
const oCls = k => D.health?.demo && k === 'bigquery' ? 'demo' : k;
const dxApi = async (path, body) => { try { return await api('/api/dx/' + path, body); } catch (e) { toast(e.message, true); throw e; } };

window.DX = { runningCount: () => D.cases.filter(c => c.running).length };

/* ------------------------------------------------------------------ data */
async function loadCases() { try { D.cases = (await api('/api/dx/cases')).cases; } catch { /* keep */ } }
async function loadHealth() {
  try { D.health = await api('/api/dx/health'); } catch { return; }
  const H = D.health, dot = $('#rail-dot');
  if (dot) { dot.className = 'dot ' + (H.llm?.ok && H.bigquery?.ok ? 'ok' : H.llm?.ok || H.bigquery?.ok ? 'warn' : 'bad'); $('#rail-status').title = `${H.demo ? 'Demo data' : 'Live BigQuery'} · AI ${H.llm?.ok ? 'connected' : 'not connected'}`; }
}
async function loadModels() {
  try {
    D.models = await api('/api/dx/models');
    if (!D.model) D.model = D.models.default;
  } catch (e) {
    // Never leave the composer on "Loading models…": show the failure and a Retry button instead.
    D.models = { providers: [], models: [], default: '', key_set: true, failed: true, error: 'Could not load models: ' + e.message };
  }
}

/* ------------------------------------------------------------------ top bar for dx pages */
const baseTop = window.renderTop;
window.renderTop = function () {
  if (['studio', 'journeys'].includes(S.route[0])) {
    const H = D.health, ok = H && H.llm?.ok && H.bigquery?.ok, jd = S.data.journey?.draft;
    $('#top').innerHTML = `<div class="dx-top"><div class="dx-crumbs">Design and publish <span>/</span> ${S.route[0] === 'studio' && jd ? `<a href="#/journeys">Journeys</a> <span>/</span> <b>${esc(jd.journey_name || '')}</b>` : S.route[1] ? `<a href="#/journeys">Journeys</a> <span>/</span> <b>Version ${esc(S.route[1])}</b>` : '<b>Journeys</b>'}</div><div class="grow"></div>
      <button class="dx-conn" onclick="DX.connections()"><span class="dot ${!H ? '' : ok ? 'ok' : H.llm?.ok || H.bigquery?.ok ? 'warn' : 'bad'}"></span>${H ? (H.demo ? 'Demo data' : 'Live') + ' · ' + (H.llm?.ok ? 'AI connected' : 'AI not connected') : 'Connections'}</button></div>`;
    return;
  }
  if (!isDx()) return baseTop();
  const page = S.route[0] || 'ask', c = page === 'cases' && D.case;
  const H = D.health, ok = H && H.llm?.ok && H.bigquery?.ok;
  const conn = `<button class="dx-conn" onclick="DX.connections()"><span class="dot ${!H ? '' : ok ? 'ok' : H.llm?.ok || H.bigquery?.ok ? 'warn' : 'bad'}"></span>${H ? (H.demo ? 'Demo data' : 'Live') + ' · ' + (H.llm?.ok ? 'AI connected' : 'AI not connected') : 'Connections'}</button>`;
  let h = '';
  if (page === 'ask') h = `<div class="dx-crumbs">Design and publish <span>/</span> <b>New problem</b></div>`;
  if (page === 'atlas') h = `<div class="dx-crumbs">Design and publish <span>/</span> <b>Source Atlas</b></div>`;
  if (page === 'cases') h = c ? `<div class="dx-crumbs">Casebook <span>/</span> <b>${esc(c.problem?.title || c.first_message)}</b></div>${statusChip(c.status)}`
    : `<div class="dx-crumbs">Casebook <span>/</span> <b>All cases</b></div>`;
  h += `<div class="grow"></div>`;
  if (c) h += `<span class="chip mono">${esc(c.id)}</span><button class="btn sm" onclick="DX.pin()">${c.pinned ? '★ Pinned' : '☆ Pin'}</button>
      ${c.handoff ? `<a class="btn sm" href="/api/dx/cases/${c.id}/handoff" target="_blank">Hand-off JSON</a>` : ''}
      ${(c.decisions || []).length ? `<button class="btn sm" onclick="openDecision('${c.decisions.at(-1)}')">✦ Ledger</button>` : ''}
      <button class="btn sm ghost" onclick="DX.archive()">Archive</button>`;
  $('#top').innerHTML = `<div class="dx-top">${h}${conn}</div>`;
};
const statusChip = s => `<span class="chip ${{ capturing: 'info', discovering: 'info', ready: 'ok', failed: 'bad', interrupted: 'bad', stopped: 'warn' }[s] || ''}">${esc(s || '')}</span>`;

/* ------------------------------------------------------------------ composer + Provider/Model selector */
function composer(mode) {
  const ph = mode === 'new' ? 'Describe the problem in your own words. e.g. “Car insurance customers who paid by UPI aren’t getting their policy since Tuesday.”'
    : mode === 'running' ? 'Add context or steer the agent while it works…' : 'Ask a follow-up, answer a question, or ask it to dig deeper…';
  const hint = mode === 'new' ? 'Enter to start · Brief and Source Discovery run automatically' : mode === 'running' ? 'Goes to the running agent' : 'Starts another discovery pass with full context';
  return `<div class="dx-composer"><textarea id="dx-in" rows="2" placeholder="${esc(ph)}"></textarea>
    <div class="dx-bar">${selector()}<span class="hint">${hint}</span><div class="grow"></div>
      <button class="btn primary dx-send" id="dx-send" data-mode="${mode}"></button></div></div>`;
}
function selector() {
  const M = D.models;
  if (!M) return `<span class="hint">Loading models…</span>`;
  if (M.failed) return `<span class="hint">${esc(M.error)}</span><button class="btn sm" onclick="DX.retryModels()">Retry</button>`;
  if (!M.key_set || M.error && !M.models.length) return `<button class="btn sm" onclick="DX.connections()"><span class="dot bad"></span> Connect Bifrost</button>`;
  const cur = (S.route[0] === 'cases' && D.case?.model) || D.model || M.default;
  const q = M.models.filter(m => m.qualified), nq = M.models.filter(m => !m.qualified);
  const opt = m => `<option value="${esc(m.id)}" ${m.id === cur ? 'selected' : ''}>${m.qualified ? '✓ ' : ''}${esc(m.id)}${m.configured_only ? ' (OpenCode config)' : ''}</option>`;
  const curM = M.models.find(m => m.id === cur);
  return `<span class="dx-sel" title="Shared Provider + Model selector; validated server-side and pinned on the case">
      <select id="dx-prov">${M.providers.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}</select>
      <select id="dx-model">${q.length ? `<optgroup label="Qualified for OWE agents">${q.map(opt).join('')}</optgroup>` : ''}${nq.length ? `<optgroup label="Other models">${nq.map(opt).join('')}</optgroup>` : ''}</select>
      ${curM ? `<span class="dx-q ${curM.qualified ? 'ok' : 'no'}" title="${esc(curM.why)}">${curM.qualified ? 'qualified' : 'unverified'}</span>` : ''}
      <button class="btn sm ghost" onclick="DX.checkModel()" title="Run a live tool-call test through Bifrost">Check</button>
      ${cur !== M.default ? `<button class="btn sm ghost" onclick="DX.setDefault()">Make default</button>` : ''}</span>`;
}
function wireComposer() {
  const ta = $('#dx-in'), b = $('#dx-send'); if (!ta) return;
  const upd = () => {
    const running = b.dataset.mode === 'running', has = ta.value.trim().length > 0;
    if (running && !has) { b.className = 'btn dx-send stop'; b.style.color = '#fff'; b.textContent = '■ Stop'; b.disabled = false; }
    else { b.className = 'btn primary dx-send'; b.style.color = ''; b.textContent = b.dataset.mode === 'new' ? 'Start →' : 'Send →'; b.disabled = !has; }
  };
  ta.addEventListener('input', () => { ta.style.height = 'auto'; ta.style.height = Math.min(220, ta.scrollHeight) + 'px'; upd(); });
  ta.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); } });
  b.onclick = () => (b.dataset.mode === 'running' && !ta.value.trim()) ? DX.stop() : submit();
  const ms = $('#dx-model'); if (ms) ms.onchange = () => { D.model = ms.value; if (D.case) D.case.model = ms.value; refreshComposer(); };
  upd();
}
function refreshComposer() {
  const wrap = $('#dx-composer-slot'); if (!wrap) return;
  const ta = $('#dx-in'), keep = ta ? ta.value : '', focus = document.activeElement === ta;
  wrap.innerHTML = composer(wrap.dataset.mode);
  $('#dx-in').value = keep; wireComposer(); if (focus) $('#dx-in').focus();
}
async function submit() {
  const ta = $('#dx-in'), text = ta.value.trim(); if (!text) return;
  const mode = $('#dx-send').dataset.mode;
  const sel = { provider: $('#dx-prov')?.value || 'bifrost', model: $('#dx-model')?.value || D.model };
  ta.value = '';
  try {
    if (mode === 'new') {
      const fx = window.flow && flow('ask', 'discovery', V.picked ? V.picked.reason : text);
      const r = await dxApi('cases', { message: text, ...sel, voc: V.picked ? { id: V.picked.id, rank: V.picked.rank, lob: V.picked.lob, journey: V.picked.journey, type: V.picked.type, reason: V.picked.reason, tickets: V.picked.tickets, day: V.data?.meta?.day } : undefined });
      V.picked = null; await loadCases(); await fx; go('cases/' + r.id);
    } else {
      const r = await dxApi(`cases/${D.caseId}/message`, { text, ...sel });
      toast(r.delivered === 'to running agent' ? 'Sent to the running agent' : 'Starting another discovery pass');
      setTimeout(refreshCase, 300);
    }
  } catch { ta.value = text; }
}

/* ------------------------------------------------------------------ Ask OWE + Voice of Customer */
const V = { data: null, days: 14, lob: 'All', sort: 'volume', q: '', day: null, loading: false, err: null, picked: null, t0: 0, open: null };
window.V_all = () => { V.all = !V.all; renderVoc(); };
const LOAD_STEPS = ['Listening to support conversations', 'Grouping by line of business and journey', 'Ranking the top 10% of customer pain', 'Writing a journey goal for each'];
const fmtN = n => n == null ? '—' : n >= 1e5 ? (n / 1e3).toFixed(0) + 'k' : n >= 1e4 ? (n / 1e3).toFixed(1) + 'k' : Number(n).toLocaleString('en-IN');
const LOBC = { Auto: '#6c47e0', Health: '#14a37f', Embedded: '#e0812b', Electronics: '#2f80ed', Travel: '#d6457a', Roadside: '#8a6d1d', 'ACKO Drive': '#5a6b85', Life: '#9b51e0', Other: '#9a96b8' };

P.ask = async () => {
  later(async () => {
    syncCtx();
    $('#dx-composer-slot').innerHTML = composer('new'); wireComposer();
    if (V.picked) { const t = $('#dx-in'); t.value = V.picked.statement; t.dispatchEvent(new Event('input')); }
    if (!D.models) { await loadModels(); refreshComposer(); }
    renderVoc(); if (!V.data || V.stale) loadVoc(!V.data);
  });
  return `<div class="dx dx-ask">
    <div class="dx-hero"><div class="dx-hero-top"><div><h1>What’s going wrong for customers?</h1>
      <p>Describe it, or pick a live pain point below. OWE turns it into a journey you can monitor.</p></div>
      <div class="dx-flowmini">${['Ask', 'Brief', 'Discovery', 'Journey', 'Approve', 'Publish'].map((x, i) => `<span class="${i === 0 ? 'on' : ''}">${x}</span>`).join('<i></i>')}</div></div>
      <div id="dx-picked"></div>
      <div id="dx-composer-slot" data-mode="new"></div></div>
    <div id="dx-voc"></div>
  </div>`;
};

async function loadVoc(first, refresh) {
  V.loading = true; V.err = null; V.t0 = Date.now(); renderVoc();
  const tick = setInterval(() => { if (!V.loading) return clearInterval(tick); const el = $('#voc-step'); if (el) { const i = Math.min(LOAD_STEPS.length - 1, Math.floor((Date.now() - V.t0) / 1400)); el.dataset.i = i; el.querySelectorAll('li').forEach((li, k) => li.className = k < i ? 'done' : k === i ? 'now' : ''); } }, 300);
  try {
    const qs = new URLSearchParams({ days: V.days, ...(refresh || first ? { refresh: '1' } : {}), ...(V.day ? { day: V.day } : {}) });
    const [r] = await Promise.all([api('/api/dx/voc?' + qs), new Promise(ok => setTimeout(ok, first ? 2600 : 900))]);
    V.data = r; V.stale = false;
  } catch (e) { V.err = e.message; }
  V.loading = false; clearInterval(tick); renderVoc(true);
}

function vocLoader() {
  return `<div class="voc-load"><div class="radar"><span></span><span></span><span></span><i></i>
      ${Array.from({ length: 9 }, (_, k) => `<b style="--a:${k * 40}deg;--d:${(k % 3) * .4}s"></b>`).join('')}</div>
    <div><h2>Fetching what customers are struggling with right now</h2><p class="muted">Reading the last ${V.days} days of support tickets from BigQuery. This can take a little while.</p>
      <ol id="voc-step" class="voc-steps">${LOAD_STEPS.map((s, i) => `<li class="${i ? '' : 'now'}">${s}</li>`).join('')}</ol></div></div>
    <div class="voc-grid">${Array.from({ length: 4 }, () => '<div class="voc-card skel"><i></i><i></i><i></i></div>').join('')}</div>`;
}

function sparkTrend(T) {
  if (!T || !T.dates?.length) return '';
  const W = 520, H = 170, dates = T.dates, n = dates.length, lobs = Object.keys(T.lobs).sort((a, b) => T.lobs[b].reduce((x, y) => x + y, 0) - T.lobs[a].reduce((x, y) => x + y, 0));
  const stack = dates.map((_, i) => { let acc = 0; return lobs.map(l => { const v = T.lobs[l][i] || 0; const r = [acc, acc + v]; acc += v; return r; }); });
  const max = Math.max(...stack.map(s => s.at(-1)[1])) || 1, x = i => i * (W / (n - 1)), y = v => H - 16 - v / max * (H - 24);
  const areas = lobs.map((l, li) => `<path d="M${stack.map((s, i) => `${x(i)},${y(s[li][1])}`).join(' L')} L${stack.map((s, i) => `${x(i)},${y(s[li][0])}`).reverse().join(' L')} Z" fill="${LOBC[l] || '#aaa'}" opacity=".78"><title>${l}</title></path>`).join('');
  const cut = n - V.days;
  return `<svg viewBox="0 0 ${W} ${H}" class="voc-trend">${cut > 0 ? `<rect x="${x(cut)}" y="0" width="${W - x(cut)}" height="${H - 14}" fill="var(--brand-bg)" opacity=".7"/>` : ''}${areas}
    <text x="2" y="${H - 2}" class="ax">${dates[0].slice(5)}</text><text x="${W - 2}" y="${H - 2}" class="ax" text-anchor="end">${dates.at(-1).slice(5)}</text>${cut > 0 ? `<text x="${x(cut) + 4}" y="11" class="ax">this window</text>` : ''}</svg>
    <div class="legend">${lobs.map(l => `<span><i style="background:${LOBC[l]}"></i>${l}</span>`).join('')}</div>`;
}

function calendar(T, hist) {
  const per = {}; (T?.dates || []).forEach((d, i) => per[d] = Object.values(T.lobs).reduce((a, v) => a + (v[i] || 0), 0));
  const stored = new Set((hist || []).map(h => h.day));
  const today = new Date(new Date().toLocaleString('en-US', { timeZone: 'Asia/Kolkata' }));
  const days = []; for (let k = 34; k >= 0; k--) { const d = new Date(today); d.setDate(d.getDate() - k); days.push(d.toISOString().slice(0, 10)); }
  const pad = (new Date(days[0] + 'T00:00:00').getDay() + 6) % 7, max = Math.max(1, ...Object.values(per));
  const cur = V.data?.meta?.day;
  return `<div class="cal"><div class="cal-h">${['M', 'T', 'W', 'T', 'F', 'S', 'S'].map(x => `<span>${x}</span>`).join('')}</div><div class="cal-g">${'<span></span>'.repeat(pad)}${days.map(d => {
    const v = per[d], has = stored.has(d), lvl = v ? Math.ceil(v / max * 4) : 0;
    return `<button class="c l${lvl} ${has ? 'has' : ''} ${d === cur ? 'cur' : ''}" ${has ? `onclick="DX.vocDay('${d}')"` : 'disabled'} title="${d}${v ? ' · ' + v.toLocaleString('en-IN') + ' tickets' : ''}${has ? ' · insight board saved' : ''}">${+d.slice(8)}</button>`; }).join('')}</div>
    <div class="cal-f"><span><i class="l1"></i><i class="l2"></i><i class="l3"></i><i class="l4"></i> tickets/day</span><span><i class="dot"></i> saved board</span></div></div>`;
}

function vocStory(p) {
  const o = p.outcomes || [], top = o[0], n = fmtN(p.tickets);
  const trend = p.change_pct == null ? '' : p.change_pct === 0 ? ' Volume is flat.' : ` Volume is ${p.change_pct > 0 ? 'up' : 'down'} ${Math.abs(p.change_pct)}% on the previous period.`;
  const closed = top ? ` Support mostly closed these as <b>${esc(top.label)}</b>${o[1] ? ` or <b>${esc(o[1].label)}</b>` : ''}.` : '';
  const back = p.reopen_pct >= 5 ? ` ${p.reopen_pct}% came back after being closed.` : '';
  return `<b>${n}</b> ${esc(p.lob_group)} customers reached out during <b>${esc(p.journey)}</b> about <b>${esc(p.type.toLowerCase())}</b> — “${esc(p.reason)}”.${closed}${back}${trend}`;
}

function vocCard(p) {
  const up = p.change_pct > 0, mv = p.movement;
  return `<div class="voc-card ${V.open === p.id ? 'open' : ''}" style="--c:${LOBC[p.lob_group] || '#888'}" onclick="DX.vocOpen('${p.id}')">
    <div class="vc-top"><span class="vc-rank">#${p.rank}</span><span class="vc-lob">${esc(p.lob_group)}</span><span class="vc-j">${esc(p.journey)}</span><span class="grow"></span>
      ${mv === 'new' ? '<span class="chip brand">new</span>' : mv ? `<span class="chip ${mv > 0 ? 'bad' : 'ok'}">${mv > 0 ? '▲' : '▼'} ${Math.abs(mv)}</span>` : ''}</div>
    <div class="vc-t">${esc(p.reason)}</div><div class="vc-s">${esc(p.type)}</div>
    <p class="vc-p">${vocStory(p)}</p>
    <div class="vc-m"><div><b>${fmtN(p.tickets)}</b><span>tickets</span></div>
      <div class="${p.change_pct == null ? '' : up ? 'bad' : 'ok'}"><b>${p.change_pct == null ? '—' : (up ? '↑' : '↓') + Math.abs(p.change_pct) + '%'}</b><span>vs prev</span></div>
      <div><b>${p.reopen_pct}%</b><span>reopened</span></div><div><b>${esc(p.resolve_p50 || '—')}</b><span>to resolve</span></div></div>
    <div class="vc-bar"><i style="width:${Math.min(100, p.share_pct * 6)}%"></i><span>${p.share_pct}% of all tickets</span></div>
    ${V.open === p.id ? `<div class="vc-more"><div class="vc-out">${p.outcomes.map(o => `<span>${esc(o.label)} <b>${fmtN(o.n)}</b></span>`).join('')}</div>
      <pre class="vc-goal">${esc(p.statement)}</pre></div>` : ''}
    <div class="vc-act"><button class="btn sm" onclick="event.stopPropagation();DX.vocUse('${p.id}')">Edit as problem</button><button class="btn sm primary" onclick="event.stopPropagation();DX.vocStart('${p.id}', this)">Map this journey →</button></div></div>`;
}

function renderVoc(animate) {
  const el = $('#dx-voc'); if (!el) return;
  const R = V.data;
  const head = `<div class="voc-h"><div><span class="kicker">Voice of customer</span><h2>Top 10% customer pain</h2></div><div class="grow"></div>
    <div class="seg">${[7, 14].map(d => `<button class="${V.days === d ? 'on' : ''}" onclick="DX.vocDays(${d})">${d} days</button>`).join('')}</div>
    ${R ? `<span class="chip ${R.meta.mode === 'live' ? 'ok' : 'warn'}" title="${esc(R.meta.fallback_reason || R.meta.source)}">${R.meta.mode === 'live' ? '● Live BigQuery' : '◐ Snapshot'} · ${esc(R.meta.day || '')}</span>` : ''}
    <button class="btn sm ghost" onclick="DX.vocRefresh()" ${V.loading ? 'disabled' : ''} title="Re-run the query">↻</button></div>`;
  if (V.loading && !R) return el.innerHTML = `<section class="voc">${head}${vocLoader()}</section>`;
  if (V.err && !R) return el.innerHTML = `<section class="voc">${head}<div class="card empty">Could not load customer pain: ${esc(V.err)} <button class="btn sm" onclick="DX.vocRefresh()">Retry</button></div></section>`;
  if (!R) return el.innerHTML = '';
  const T = R.totals, lobs = R.lobs.filter(l => l.lob !== 'Other');
  let list = R.problems.filter(p => (V.lob === 'All' || p.lob_group === V.lob) && (!V.q || `${p.reason} ${p.type} ${p.journey} ${p.lob}`.toLowerCase().includes(V.q.toLowerCase())));
  if (V.sort === 'rising') list = list.slice().sort((a, b) => (b.change_pct ?? -999) - (a.change_pct ?? -999));
  if (V.sort === 'reopen') list = list.slice().sort((a, b) => b.reopen_pct - a.reopen_pct);
  const rising = R.problems.filter(p => p.change_pct > 10).length, maxL = Math.max(...lobs.map(l => l.tickets));
  const hadFocus = document.activeElement?.id === 'voc-q';
  el.innerHTML = `<section class="voc ${animate ? 'in' : ''}">${head}
    ${V.loading ? `<div class="voc-refresh"><span class="dx-dots"><i></i><i></i><i></i></span> Refreshing live data…</div>` : ''}
    ${R.stored ? `<div class="banner info"><div>Viewing the saved board for <b>${esc(R.meta.day)}</b>. <a href="javascript:DX.vocDay(null)">Back to today</a></div></div>` : ''}
    ${(() => { const top = R.problems[0]; if (!top || R.stored) return ''; const up = top.change_pct > 0;
      return `<div class="voc-hot" style="--c:${LOBC[top.lob_group] || '#6c47e0'}">
        <div class="vh-l"><span class="vh-tag"><i></i>Solve this first</span>
          <h3>${esc(top.reason)}</h3><div class="vh-sub">${esc(top.lob_group)} · ${esc(top.journey)} · ${esc(top.type)}</div>
          <p><b>${fmtN(top.tickets)}</b> customers asked support about this in ${V.days} days — <b>${top.share_pct}%</b> of every ticket${top.change_pct ? `, <b class="${up ? 'up' : ''}">${up ? 'up' : 'down'} ${Math.abs(top.change_pct)}%</b>` : ''}.</p></div>
        <div class="vh-n"><b>${fmtN(top.tickets)}</b><span>tickets</span><b>${top.reopen_pct}%</b><span>reopened</span></div>
        <div class="vh-a"><button class="btn vh-go" onclick="DX.vocStart('${top.id}', this)">Map this journey →</button><button class="btn ghost vh-edit" onclick="DX.vocUse('${top.id}')">Edit first</button></div></div>`; })()}
    <div class="voc-kpis">
      <div class="vk"><b>${fmtN(T.tickets)}</b><span>tickets · ${V.days}d</span></div>
      <div class="vk"><b>${T.top}</b><span>top problems of ${T.problems}</span></div>
      <div class="vk brand"><b>${T.top_share_pct}%</b><span>of tickets in the top 10%</span></div>
      <div class="vk ${rising ? 'bad' : ''}"><b>${rising}</b><span>rising &gt;10%</span></div>
      ${R.compare ? `<div class="vk"><b>${R.compare.new}</b><span>new since ${esc(R.compare.prev_day.slice(5))}</span></div>` : `<div class="vk"><b>${(R.history || []).length}</b><span>boards saved</span></div>`}
    </div>
    <div class="voc-quant">
      <div class="card"><h3>By line of business</h3>${lobs.map(l => `<button class="lob-row ${V.lob === l.lob ? 'on' : ''}" onclick="DX.vocLob('${esc(l.lob)}')"><span class="nm"><i style="background:${LOBC[l.lob]}"></i>${esc(l.lob)}</span><span class="bar"><i style="width:${l.tickets / maxL * 100}%;background:${LOBC[l.lob]}"></i></span><span class="num">${fmtN(l.tickets)}</span><span class="chg ${l.change_pct > 0 ? 'bad' : 'ok'}">${l.change_pct == null ? '' : (l.change_pct > 0 ? '↑' : '↓') + Math.abs(l.change_pct) + '%'}</span><span class="tc">${l.top}</span></button>`).join('')}
        <div class="small muted" style="margin-top:6px">Last column: problems in the top 10%. Click to filter.</div></div>
      <div class="card"><h3>Daily tickets · 4 weeks</h3>${sparkTrend(R.trend)}</div>
      <div class="card"><h3>Calendar</h3>${calendar(R.trend, R.history)}</div>
    </div>
    <div class="voc-filter"><div class="seg">${['All', ...lobs.filter(l => l.top).map(l => l.lob)].map(l => `<button class="${V.lob === l ? 'on' : ''}" onclick="DX.vocLob('${esc(l)}')">${esc(l)}</button>`).join('')}</div>
      <input id="voc-q" type="text" placeholder="Search pain points" value="${esc(V.q)}"><div class="grow"></div>
      <div class="seg">${[['volume', 'Most tickets'], ['rising', 'Rising'], ['reopen', 'Reopened']].map(([k, l]) => `<button class="${V.sort === k ? 'on' : ''}" onclick="DX.vocSort('${k}')">${l}</button>`).join('')}</div></div>
    <div class="voc-grid">${list.slice(0, V.all ? 999 : 12).map(vocCard).join('') || '<div class="empty">No pain points match.</div>'}</div>
    ${list.length > 12 ? `<div style="text-align:center;margin-top:14px"><button class="btn" onclick="V_all()">${V.all ? 'Show top 12' : `Show all ${list.length} pain points`}</button></div>` : ''}
    <p class="small muted voc-foot">Source <span class="mono">${esc(R.meta.source)}</span> · ${esc(R.meta.window)} · aggregates only, no ticket text or customer fields${R.meta.bytes_processed ? ' · ' + bytes(R.meta.bytes_processed) + ' scanned' : ''}${R.meta.fallback_reason ? ' · ' + esc(R.meta.fallback_reason) : ''}</p>
  </section>`;
  const q = $('#voc-q'); q.oninput = () => { V.q = q.value; renderVoc(); };
  if (hadFocus) { const n = $('#voc-q'); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }
}

function pickedTag() {
  const el = $('#dx-picked'); if (!el) return;
  el.innerHTML = V.picked ? `<div class="dx-pick"><span class="vc-lob" style="--c:${LOBC[V.picked.lob_group]}">${esc(V.picked.lob_group)}</span><b>#${V.picked.rank} ${esc(V.picked.reason)}</b><span>${fmtN(V.picked.tickets)} tickets</span><button class="btn sm ghost" onclick="DX.vocClear()">✕</button></div>` : '';
}

/* ------------------------------------------------------------------ Casebook */
P.cases = async () => {
  const id = S.route[1];
  if (id !== D.caseId) closeStream();
  later(async () => { syncCtx(); if (id) openCase(id); else renderEmptyCase(); });
  return `<div class="dx dx-col"><div id="dx-case"></div><div class="dx-dock" id="dx-dock"></div></div>`;
};
function syncCtx() {
  const ctx = $('#ctx'), show = S.route[0] === 'cases';   // the Casebook belongs to Cases only
  ctx.hidden = !show;
  if (show) renderBook();
}
window.addEventListener('hashchange', () => setTimeout(() => { closeDrawer(); syncCtx(); renderTop(); }, 0));
function renderBook() {
  const el = $('#ctx'); if (!el || el.hidden) return;
  const q = D.q.toLowerCase();
  let items = D.cases.filter(c => !q || [c.title, c.lob, c.journey].join(' ').toLowerCase().includes(q));
  if (D.f === 'running') items = items.filter(c => c.running);
  if (D.f === 'ready') items = items.filter(c => c.status === 'ready');
  if (D.f === 'gaps') items = items.filter(c => c.gaps > 0);
  const day = d => Math.floor((Date.now() - Date.parse(d)) / 86400000);
  const G = [['Pinned', c => c.pinned], ['Today', c => day(c.updated) < 1], ['Yesterday', c => day(c.updated) < 2], ['This week', c => day(c.updated) < 7], ['Older', () => true]];
  const used = new Set(); let html = '';
  for (const [n, f] of G) { const g = items.filter(c => !used.has(c.id) && f(c)); g.forEach(c => used.add(c.id)); if (g.length) html += `<div class="dx-grp">${n}</div>` + g.map(item).join(''); }
  const hadFocus = document.activeElement?.id === 'dx-bq';
  el.innerHTML = `<div class="dx dx-book-h"><div class="row between" style="align-items:baseline"><h2 style="margin:0">Casebook</h2><span class="small muted">${D.cases.length} case${D.cases.length === 1 ? '' : 's'}</span></div>
      <button class="dx-newbtn" onclick="go('ask')">＋ New problem</button>
      <input type="text" id="dx-bq" placeholder="Search problems, journeys, LOBs" value="${esc(D.q)}">
      <div class="dx-filters">${[['all', 'All'], ['running', 'Running'], ['ready', 'Ready'], ['gaps', 'Has gaps']].map(([k, l]) => `<button class="${D.f === k ? 'on' : ''}" onclick="DX.filter('${k}')">${l}</button>`).join('')}</div></div>
    <div class="dx dx-book-list">${html || `<div class="empty">${D.cases.length ? 'No matches' : 'No problems yet.<br>Start with “New problem”.'}</div>`}</div>
    <div class="dx-book-f"><span>Brief → Discovery → Journeys</span><span>${esc((D.health?.user || '').split('@')[0])}</span></div>`;
  const i = $('#dx-bq'); i.oninput = () => { D.q = i.value; renderBook(); };
  if (hadFocus) { const n = $('#dx-bq'); n.focus(); n.setSelectionRange(n.value.length, n.value.length); }
}
function item(c) {
  const m = c.modules || {}, seg = k => `<i class="${esc((m[k] || {}).status || '')}" title="${k}: ${esc((m[k] || {}).status || 'not started')}"></i>`;
  return `<button class="dx-ci ${c.id === D.caseId ? 'on' : ''}" onclick="go('cases/${c.id}')"><div class="t">${esc(c.title || 'Untitled problem')}</div>
    <div class="m"><span class="dx-pipe">${seg('intake')}${seg('discovery')}${seg('journey_mapping')}</span>
      ${c.lob && c.lob !== 'unknown' ? `<span class="dx-lob">${esc(c.lob)}</span>` : ''}
      <span>${c.running ? 'running…' : c.sources ? c.sources + ' sources' : esc(c.status || '')}</span><span style="margin-left:auto">${ago(c.updated)}</span></div></button>`;
}
function renderEmptyCase() {
  D.case = null; D.caseId = null; renderTop();
  $('#dx-case').innerHTML = `<div class="card empty" style="padding:60px 20px"><h2>${D.cases.length ? 'Pick a case on the left' : 'No cases yet'}</h2>
    <p class="muted">Each case shows its Brief, every Discovery step and the journey it produced.</p>
    <button class="btn primary" style="margin-top:10px" onclick="go('ask')">＋ New problem in Ask</button></div>`;
  $('#dx-dock').innerHTML = '';
}

/* ------------------------------------------------------------------ case: stream */
async function openCase(id) {
  if (D.caseId === id && D.es) { renderCase(); return; }
  closeStream();
  D.caseId = id; D.events = []; D.open = new Set(); D.tab = 'trace'; D.stick = true;
  try { D.case = await api(`/api/dx/cases/${id}`); } catch { D.case = null; $('#dx-case').innerHTML = '<div class="card empty">Case not found.</div>'; return; }
  renderTop(); renderBook(); renderCase();
  D.es = new EventSource(`/api/dx/cases/${id}/stream?after=0`);
  D.es.onmessage = m => { const ev = JSON.parse(m.data); D.events.push(ev); onEvent(ev); };
}
function closeStream() { if (D.es) { D.es.close(); D.es = null; } }
let rq = null, rf = null;
function onEvent(ev) {
  if (['problem', 'module', 'record_source', 'record_gap', 'ask_user', 'set_plan', 'update_plan', 'handoff', 'patch', 'message'].includes(ev.type)) { clearTimeout(rf); rf = setTimeout(refreshCase, 250); }
  if (rq) return;
  rq = requestAnimationFrame(() => { rq = null; renderCase(); if (D.stick) window.scrollTo(0, document.body.scrollHeight); });
}
async function refreshCase() {
  if (!D.caseId || S.route[0] !== 'cases') return;
  try { D.case = await api(`/api/dx/cases/${D.caseId}`); } catch { return; }
  renderTop(); renderCase();
  const was = D.cases.find(x => x.id === D.case.id);
  if (!was || was.status !== D.case.status || was.sources !== D.case.source_map.length || was.title !== D.case.problem?.title) { await loadCases(); renderBook(); renderNav(); }
}
window.addEventListener('scroll', () => { if (S.route[0] === 'cases') D.stick = window.innerHeight + window.scrollY >= document.body.scrollHeight - 120; });
window.addEventListener('hashchange', () => { if ((location.hash.replace(/^#\/?/, '').split('/')[0] || 'ask') !== 'cases') { closeStream(); D.caseId = null; D.case = null; } });

function timeline() {
  const tools = {}, items = [];
  for (const ev of D.events) {
    if (ev.type === 'patch') { if (tools[ev.target]) Object.assign(tools[ev.target], ev.patch); continue; }
    if (ev.type === 'tool') { tools[ev.seq] = { ...ev }; items.push(tools[ev.seq]); continue; }
    items.push(ev);
  }
  return items;
}
const running = () => D.case && (D.case.running || ['capturing', 'discovering'].includes(D.case.status));

/* ------------------------------------------------------------------ case: render */
function renderCase() {
  const el = $('#dx-case'); if (!el || !D.case) return;
  const keep = {}; el.querySelectorAll('[data-keep]').forEach(i => keep[i.dataset.keep] = i.value);
  const focused = document.activeElement?.dataset?.keep;
  const c = D.case, items = timeline();
  const iP = items.findIndex(e => e.type === 'problem');
  const first = items.find(e => e.type === 'message' && e.role === 'user');
  const reply = items.find((e, i) => i > iP && e.type === 'message' && e.role === 'assistant' && e.module === 'intake');
  const after = iP >= 0 ? items.slice(iP + 1).filter(e => e !== reply) : [];
  const finals = after.filter(e => e.type === 'message' && e.role === 'assistant' && e.module === 'discovery');
  const trace = after.filter(e => !finals.includes(e));
  const mI = c.modules?.intake || {}, mD = c.modules?.discovery || {}, mJ = c.modules?.journey_mapping || {};
  let h = '';
  if (first) h += `<div class="dx-msg-user"><div>${esc(first.text)}<small>${esc(first.by || c.reporter || '')} · ${ago(first.t)}</small></div></div>`;
  h += `<section class="card dx-mod"><div class="dx-mod-h"><div class="ico">✦</div><div><b>Brief</b><small>Your problem, captured precisely${c.mode === 'rules' ? ' · rule-based (AI gateway not connected)' : ''} · skill brief</small></div>
      <div class="grow"></div>${modChip(mI)}</div><div class="dx-mod-b">${c.problem ? brief(c) : `<div class="dx-thinking"><span class="dx-dots"><i></i><i></i><i></i></span>Reading your problem and writing the Brief…</div>`}</div></section>`;
  if (reply?.text) h += `<div class="dx-msg-ai"><div class="who"><span class="dx-av"></span>OWE</div>${esc(reply.text)}</div>`;
  if (c.problem) {
    h += `<div class="dx-hand"><span class="line"></span><span>Brief handed to <b>Source Discovery</b> automatically · ${(c.problem.journey_states || []).length} journey states to prove</span></div>`;
    h += `<section class="card dx-mod" id="dx-disc"><div class="dx-mod-h"><div class="ico">◎</div><div><b>Source Discovery</b>
        <small>HLD · Design and publish → Source discovery · skill ${esc(c.skill ? c.skill.name + '@' + c.skill.version : 'source-discovery')} · ${esc(c.provider || 'bifrost')} / <span class="mono">${esc((mD.model || c.model || 'rules').split('/').pop())}</span></small></div>
        <div class="grow"></div>${modChip(mD)}</div>${summary(c)}${tabs(c, items)}
      <div>${D.tab === 'trace' ? traceView(trace, c) : D.tab === 'map' ? sourceMap(c) : D.tab === 'gaps' ? gaps(c) : handoff(c)}</div></section>`;
  }
  for (const f of finals) h += `<div class="dx-msg-ai"><div class="who"><span class="dx-av"></span>Source Discovery · summary</div>${esc(f.text)}</div>`;
  if (c.handoff) h += mJ.status === 'done'
    ? `<div class="dx-next"><div class="ico" style="font-size:22px">⇢</div><div class="grow"><b>Journey drafted</b><span>${esc(mJ.note || '')}</span></div>
       ${mJ.decision ? `<button class="why" onclick="openDecision('${mJ.decision}')">Why?</button>` : ''}<button class="btn primary" onclick="flow('discovery','manager').then(() => go('studio'))">Review in Journeys →</button></div>`
    : `<div class="dx-next"><div class="ico" style="font-size:22px">⇢</div><div class="grow"><b>Ready for Journey Mapping</b><span>${Object.keys(c.handoff.states || {}).length} states and their sources are ready to hand over.</span></div>
       <button class="btn primary" onclick="DX.toMapping(this)" ${running() ? 'disabled' : ''}>Send to Journey Mapping →</button></div>`;
  el.innerHTML = h;
  el.querySelectorAll('[data-keep]').forEach(i => { if (keep[i.dataset.keep] !== undefined) i.value = keep[i.dataset.keep]; });
  if (focused) { const f = el.querySelector(`[data-keep="${focused}"]`); if (f) { f.focus(); f.setSelectionRange(f.value.length, f.value.length); } }
  const dock = $('#dx-dock'), mode = running() ? 'running' : 'follow';
  if (!$('#dx-composer-slot') || $('#dx-composer-slot').dataset.mode !== mode) { dock.innerHTML = `<div id="dx-composer-slot" data-mode="${mode}"></div>`; refreshComposer(); }
}
const modChip = m => { const s = m.status || 'waiting'; return `<span class="chip ${{ running: 'info', done: 'ok', failed: 'bad', interrupted: 'bad', stopped: 'warn' }[s] || ''}">${{ running: 'Running', done: 'Done', failed: 'Failed', interrupted: 'Interrupted', stopped: 'Stopped', waiting: 'Waiting' }[s] || esc(s)}</span>`; };

function bindings(c) {
  const p = c.problem || {}, out = {}, states = (p.journey_states || []).map(s => s.state);
  for (const s of [...(c.source_map || []), ...(c.gaps || [])]) if (!states.includes(s.state)) states.push(s.state);
  for (const st of states) {
    const srcs = (c.source_map || []).filter(s => s.state === st).sort((a, b) => b.confidence - a.confidence);
    const gap = (c.gaps || []).find(g => g.state === st);
    out[st] = { status: srcs.length ? (srcs[0].confidence >= 0.7 ? 'proven' : 'partial') : gap ? 'gap' : '', srcs, gap };
  }
  return out;
}
function brief(c) {
  const p = c.problem, imp = p.impact || {}, b = bindings(c), qs = c.questions || [];
  const terms = Object.entries(p.search_terms || {}).flatMap(([k, v]) => v.map(t => `<span class="dx-term"><b>${k}</b>${esc(t)}</span>`)).join('');
  return `<div class="dx-brief"><h2>${esc(p.title)}</h2><p class="stmt">${esc(p.statement)}</p>
    <div class="dx-kv"><div><small>Line of business</small><span>${esc(p.lob)}</span></div><div><small>Stuck at</small><span>${esc(p.stuck_step || '—')}</span></div>
      <div><small>Who / how many</small><span>${esc([imp.who, imp.how_many].filter(Boolean).join(' · ') || '—')}</span></div><div><small>Since</small><span>${esc(imp.since || '—')}</span></div></div>
    <div class="lbl">Journey · ${esc(p.journey)}</div>
    <div class="dx-states" style="margin-bottom:14px">${(p.journey_states || []).map((s, i) => `${i ? '<span class="arr">→</span>' : ''}<span class="dx-state ${(b[s.state] || {}).status || ''}" title="${esc(s.meaning)}"><i></i>${esc(s.state)}</span>`).join('')}</div>
    <div class="dx-two"><div><div class="lbl">You said</div><ul class="clean">${(p.said || []).map(x => `<li>${esc(x)}</li>`).join('') || '<li>—</li>'}</ul></div>
      <div><div class="lbl">OWE inferred</div><ul class="clean">${(p.inferred || []).map(x => `<li>${esc(x)}</li>`).join('') || '<li>—</li>'}</ul></div></div>
    ${(p.hypotheses || []).length ? `<div class="lbl">Hypotheses to test</div><ul class="clean" style="margin-bottom:14px">${p.hypotheses.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}
    <div class="lbl">Search terms handed to Discovery</div><div class="dx-terms" style="margin-bottom:12px">${terms}</div>
    <span class="dx-conf">Understanding <span class="meter"><i style="width:${Math.round(p.confidence * 100)}%"></i></span>${Math.round(p.confidence * 100)}%</span>
    ${qs.length ? `<div class="lbl" style="margin-top:14px">Open questions · discovery keeps going while you answer</div><div class="dx-qs">${qs.map((q, i) => q.answered
      ? `<div class="dx-qq done"><p>${esc(q.question)}</p><div class="small">↳ ${esc(q.answer)}</div></div>`
      : `<div class="dx-qq"><p>${esc(q.question)}</p>${q.why ? `<small>${esc(q.why)}</small>` : ''}<div class="ans"><input type="text" data-keep="q${i}" placeholder="Your answer"><button class="btn sm primary" onclick="DX.answer(${i},'q${i}')">Answer</button></div></div>`).join('')}</div>` : ''}</div>`;
}
function summary(c) {
  const st = c.stats || {}, b = bindings(c), v = Object.values(b);
  const proven = v.filter(x => x.status === 'proven').length, partial = v.filter(x => x.status === 'partial').length, gapsN = v.filter(x => x.status === 'gap').length;
  const run = c.modules?.discovery?.status === 'running';
  const secs = st.started_at ? ((st.ended_at && !run ? st.ended_at : Date.now() / 1000) - st.started_at) : 0;
  const bo = st.by_origin || {}, total = Object.values(bo).reduce((a, x) => a + x, 0) || 1;
  const srcN = new Set((c.source_map || []).map(s => s.ref)).size;
  const parts = Object.entries(bo).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${n} ${oName(k).toLowerCase()}`);
  const head = v.length ? `${run ? 'So far: mapped' : 'Mapped'} <b>${proven + partial} of ${v.length}</b> journey states to <b>${srcN}</b> production source${srcN === 1 ? '' : 's'}${st.tool_calls ? ` in ${st.tool_calls} steps${parts.length ? ' (' + parts.join(', ') + ')' : ''}` : ''}.` : run ? 'Starting…' : '';
  return `<div class="dx-sum"><div class="dx-sum-h"><h2>${run ? 'Discovering' : c.status === 'ready' ? 'Discovery complete' : 'Discovery'}</h2><span>${head}</span></div>
    <div class="kpis">
      <div class="kpi ok"><div class="v">${proven}<span class="muted" style="font-size:14px"> / ${v.length}</span></div><div class="l">states proven</div><div class="s">${partial} partial · ${gapsN} gap${gapsN === 1 ? '' : 's'}</div></div>
      <div class="kpi"><div class="v">${srcN}</div><div class="l">sources mapped</div><div class="s">saved to the Atlas</div></div>
      <div class="kpi"><div class="v">${st.tool_calls || 0}</div><div class="l">steps</div><div class="s">${st.denied ? st.denied + ' blocked by guardrails' : 'all within grants'}</div></div>
      <div class="kpi"><div class="v">${bytes(st.bytes_billed)}</div><div class="l">${D.health?.demo ? 'BigQuery (simulated)' : 'BigQuery billed'}</div><div class="s">dry-run first, capped</div></div>
      <div class="kpi brand"><div class="v">${(bo.atlas || 0) + (bo.cache || 0)}</div><div class="l">answers reused</div><div class="s">${st.bytes_saved ? 'saved ' + bytes(st.bytes_saved) : 'Atlas + cache'}</div></div>
      <div class="kpi"><div class="v">${secs ? dur(secs) : '—'}</div><div class="l">elapsed</div><div class="s">${st.llm_calls || 0} model calls${st.tokens ? ` · ${(st.tokens / 1000).toFixed(1)}k tok` : ''}</div></div></div>
    <div class="dx-sum-g"><div><div class="lbl">Where the answers came from</div>
        <div class="dx-ostack">${Object.entries(bo).map(([k, n]) => `<i class="o-${oCls(k)}" style="width:${100 * n / total}%" title="${esc(oName(k))}: ${n}"></i>`).join('')}</div>
        <div class="dx-oleg">${Object.entries(bo).map(([k, n]) => `<span><i class="o-${oCls(k)}"></i>${esc(oName(k))} · ${n}</span>`).join('') || '<span class="muted">Waiting for the first step</span>'}</div>
        <div class="lbl" style="margin-top:14px">Journey coverage</div>
        <div class="dx-states">${Object.entries(b).map(([k, x]) => `<span class="dx-state ${x.status}" title="${esc(x.srcs[0]?.ref || x.gap?.missing || 'not yet investigated')}"><i></i>${esc(k)}</span>`).join('')}</div></div>
      <div><div class="lbl">Agent plan</div><div class="dx-plan">${(c.plan || []).length ? c.plan.map(s => `<div class="${s.status}"><span class="ck">${s.status === 'done' ? '✓' : s.status === 'skipped' ? '–' : ''}</span><span>${esc(s.text)}${s.note ? ` <span class="small muted">· ${esc(s.note)}</span>` : ''}</span></div>`).join('') : '<div class="muted">The agent publishes its plan first.</div>'}</div></div></div></div>`;
}
function tabs(c, items) {
  const t = [['trace', 'Live trace', items.filter(e => e.type === 'tool').length], ['map', 'Source map', (c.source_map || []).length],
    ['gaps', 'Gaps & questions', (c.gaps || []).length + (c.questions || []).filter(q => !q.answered).length], ['handoff', 'Hand-off', c.handoff ? '✓' : '']];
  return `<div class="tabs">${t.map(([k, l, n]) => `<button class="${D.tab === k ? 'on' : ''}" onclick="DX.tab('${k}')">${l}${n !== '' && n !== 0 ? ` <span class="chip" style="padding:0 7px">${n}</span>` : ''}</button>`).join('')}</div>`;
}
const VERB = {
  set_plan: () => 'Publish the plan', update_plan: a => `Plan step ${Number(a.index) + 1} → ${esc(a.status)}`,
  atlas_search: a => `Search the Atlas for <em>${esc((a.terms || []).join(', '))}</em>`,
  warehouse_find_tables: a => `Find tables named like <em>${esc(a.pattern)}</em>`,
  warehouse_find_columns: a => `Find columns named like <em>${esc(a.pattern)}</em>`,
  warehouse_describe_table: a => `Describe <em>${esc(a.table)}</em>`,
  warehouse_profile_column: a => `Profile <em>${esc(a.column)}</em> on <em>${esc(a.table)}</em>`,
  warehouse_freshness: a => `Freshness of <em>${esc(a.table)}</em>`, warehouse_table_usage: a => `Who reads these ${(a.tables || []).length} tables`,
  events_search: a => `Find frontend events like <em>${esc(a.pattern)}</em>`, event_volume: a => `Daily volume of <em>${esc(a.event)}</em>`,
  code_search: a => `Search code for <em>${esc(a.query)}</em>`, code_read: a => `Read <em>${esc(a.repo)}/${esc(a.path)}</em>`,
  record_source: a => `<b>${esc(a.state)}</b> ← <em>${esc(a.ref)}</em>`, record_gap: a => `No proof yet for <b>${esc(a.state)}</b>`,
  ask_user: a => esc(a.question), finish: () => 'Wrap up and hand off',
};
function traceView(items, c) {
  if (!items.length) return `<div class="dx-thinking" style="padding:14px 18px"><span class="dx-dots"><i></i><i></i><i></i></span>Starting discovery…</div>`;
  let h = '<div class="dx-trace">', passes = 0;
  for (const e of items) {
    if (e.type === 'module' && e.name === 'discovery' && e.status === 'running') { if (++passes > 1) h += `<div class="dx-notice">Discovery pass ${passes} · ${esc(e.model || '')}</div>`; continue; }
    if (e.type === 'narration') h += `<div class="dx-narr">${esc(e.text)}</div>`;
    else if (e.type === 'tool') h += toolRow(e);
    else if (e.type === 'notice') h += `<div class="dx-notice ${e.level}">${esc(e.text)}</div>`;
    else if (e.type === 'error') h += `<div class="dx-err">${esc(e.text)}</div>`;
    else if (e.type === 'message' && e.role === 'user') h += `<div class="dx-msg-user" style="margin:10px 0"><div>${esc(e.text)}<small>steering · ${ago(e.t)}</small></div></div>`;
    else if (e.type === 'handoff') h += `<div class="dx-notice ok">Hand-off ready · ${e.proven} of ${e.total} states proven · decision ${e.handoff?.decision ? `<button class="why" onclick="openDecision('${e.handoff.decision}')">${e.handoff.decision}</button>` : 'recorded'}</div>`;
    else if (e.type === 'module' && e.name === 'journey_mapping') h += `<div class="dx-notice">${e.mapped === 0 ? 'Mapping needs source evidence' : `${e.mapped ?? e.matched} states mapped`}</div>`;
  }
  const last = [...items].reverse().find(e => e.type === 'tool');
  if (c.modules?.discovery?.status === 'running' && (!last || last.status !== 'running')) h += `<div class="dx-thinking"><span class="dx-dots"><i></i><i></i><i></i></span>Thinking…</div>`;
  return h + '</div>';
}
function toolRow(e) {
  const open = D.open.has(e.seq), d = e.display || {}, cost = d.cost || {}, lbl = e.label === 'Source map' ? 'Source' : e.label;
  const origin = d.origin ? `<span class="dx-tag o-${oCls(d.origin)}">${esc(oCls(d.origin))}</span>` : '';
  const meta = [e.status === 'running' ? 'running…' : esc(d.summary || e.error || ''), cost.bytes ? bytes(cost.bytes) : cost.atlas === 'hit' || cost.cached ? '0 B' : '', e.ms != null ? e.ms + ' ms' : ''].filter(Boolean).join(' · ');
  let body = '';
  if (open) {
    body = `<div class="dx-tc-b"><div class="dx-why"><b>Why</b>${esc(e.why || '—')}</div>`;
    const args = Object.fromEntries(Object.entries(e.args || {}).filter(([k]) => k !== 'evidence_steps'));
    if (Object.keys(args).length) body += `<div class="dx-args">${esc(JSON.stringify(args, null, 1))}</div>`;
    if (e.grant) body += `<div class="dx-note">Grant <code>${esc(e.grant)}</code> · checked against SKILL.md before the call</div>`;
    if (e.status === 'denied') body += `<div class="dx-deny"><b>Blocked by guardrail.</b> ${esc(e.error)}</div>`;
    if (e.status === 'error') body += `<div class="dx-err">${esc(e.error)}</div>`;
    if (d.sql) body += `<pre class="sql">${hl(d.sql)}</pre>`;
    if (cost.estimated) body += `<div class="dx-note">Dry run estimated ${bytes(cost.estimated)}; billed ${bytes(cost.bytes)}.</div>`;
    if (cost.atlas === 'hit') body += `<div class="dx-note">Served from the Source Atlas: no warehouse query${cost.saved ? ` (saved ~${bytes(cost.saved)})` : ''}.</div>`;
    if (cost.cached) body += `<div class="dx-note">Served from the 24-hour query cache${cost.saved ? ` (saved ~${bytes(cost.saved)})` : ''}.</div>`;
    if (d.table) body += res(d.table.columns, d.table.rows);
    if (d.schema) body += res(['column', 'type', 'pii'], d.schema.map(x => ({ column: x.column, type: x.type, pii: x.pii ? 'PII · never sampled' : '' })));
    if (d.series) { const mx = Math.max(...d.series.map(x => x.events), 1); body += `<div class="dx-spark">${d.series.map((x, i) => `<i class="${i === d.series.length - 1 ? 'today' : ''}" style="height:${100 * x.events / mx}%" title="${x.day}: ${x.events}"></i>`).join('')}</div><div class="dx-note">${esc(d.series[0]?.day)} → ${esc(d.series.at(-1)?.day)} (last bar is today, partial)</div>`; }
    if (d.events) { body += res(['source', 'event'], d.events.warehouse.slice(0, 25)); if (d.events.amplitude?.length) body += res(['event', 'category', 'description'], d.events.amplitude.slice(0, 15)); if (d.events.segment_plan?.length) body += res(['event', 'plan'], d.events.segment_plan.slice(0, 15)); }
    if (d.atlas) body += d.atlas.length ? res(['ref', 'status', 'proves', 'fresh'], d.atlas.map(x => ({ ref: x.ref, status: x.status, proves: x.proves.map(p => p.state).join(', '), fresh: x.freshness.fresh ? 'fresh' : 'stale' }))) : '<div class="dx-note">Nothing in the Atlas for these terms yet: this case will add to it.</div>';
    if (d.code_hits) body += d.code_hits.map(x => `<div class="dx-hit"><b>${esc(x.repo)}/${esc(x.path)}${x.line ? ':' + x.line : ''}</b>  ${esc(x.text)}</div>`).join('') || '<div class="dx-note">No hits.</div>';
    if (d.code) body += `<div class="dx-code">${d.code.lines.map(l => `<div><span>${l.n}</span>${esc(l.text)}</div>`).join('')}</div>`;
    if (d.source) body += `<div class="dx-scard">${scard(d.source)}</div>`;
    if (d.gap) body += `<div class="dx-gap"><b>${esc(d.gap.state)}</b>: ${esc(d.gap.missing)}${d.gap.suggestion ? `<br><small>${esc(d.gap.suggestion)}</small>` : ''}</div>`;
    (d.notes || []).forEach(n => body += `<div class="dx-note">${esc(n)}</div>`);
    body += '</div>';
  }
  return `<div class="dx-tc ${open ? 'open' : ''}" id="dx-step-${e.seq}"><button class="dx-tc-row" onclick="DX.toggle(${e.seq})">
    <span class="n">#${e.seq}</span><span class="st ${esc(e.status)}"></span><span class="lb L-${esc(lbl)}">${esc(lbl)}</span>
    <span class="what">${(VERB[e.name] || (() => esc(e.name)))(e.args || {})}</span><span class="meta">${origin}${meta}</span></button>${body}</div>`;
}
const res = (cols, rows) => !rows?.length ? '<div class="dx-note">No rows.</div>'
  : `<table class="res"><tr>${cols.map(c => `<th>${esc(c)}</th>`).join('')}</tr>${rows.slice(0, 30).map(r => `<tr>${cols.map(c => `<td title="${esc(r[c])}">${esc(r[c] ?? '')}</td>`).join('')}</tr>`).join('')}</table>${rows.length > 30 ? `<div class="dx-note">+${rows.length - 30} more</div>` : ''}`;
const hl = sql => esc(sql).replace(/\b(SELECT|FROM|WHERE|AND|OR|NOT|GROUP BY|ORDER BY|LIMIT|LEFT JOIN|JOIN|ON|AS|IN|UNNEST|COUNT|MAX|DISTINCT|CAST|DESC|INTERVAL|DAY|ENDS_WITH|REGEXP_CONTAINS|LOWER|TIMESTAMP_SUB|DATE_SUB|CURRENT_TIMESTAMP|CURRENT_DATE|SPLIT|CONCAT)\b/g, '<span class="kw">$1</span>');
function scard(s) {
  const ev = (s.evidence_steps || []).map(n => `<span class="dx-ev" onclick="DX.jump(${n})">#${n}</span>`).join(' ');
  return `<div class="row"><span class="dx-kind k-${esc(s.kind)}">${esc(s.kind)}</span><span class="ref">${esc(s.ref)}</span><span style="margin-left:auto" class="dx-conf"><span class="meter"><i style="width:${Math.round(s.confidence * 100)}%"></i></span>${Math.round(s.confidence * 100)}%</span></div>
    <div class="how">${esc(s.how)}</div><div class="meta">${s.key ? `<span>key <code>${esc(s.key)}</code></span>` : ''}${ev ? `<span>evidence ${ev}</span>` : ''}${(s.caveats || []).map(c => `<span>⚠ ${esc(c)}</span>`).join('')}<span>in Atlas</span></div>`;
}
function sourceMap(c) {
  const b = bindings(c);
  return Object.keys(b).length ? `<div class="dx-smap">${Object.entries(b).map(([st, v]) => `<div class="dx-srow"><div><div class="mono" style="font-weight:650">${esc(st)}</div><span class="dx-state ${v.status}" style="margin-top:6px"><i></i>${v.status || 'pending'}</span></div>
    <div>${v.srcs.map(s => `<div class="dx-scard">${scard(s)}</div>`).join('')}${v.gap ? `<div class="dx-gap"><b>Gap:</b> ${esc(v.gap.missing)}${v.gap.suggestion ? `<br><small>${esc(v.gap.suggestion)}</small>` : ''}</div>` : ''}
    ${!v.srcs.length && !v.gap ? '<div class="muted small">Not investigated yet.</div>' : ''}</div></div>`).join('')}</div>` : '<div class="empty">No states yet.</div>';
}
function gaps(c) {
  return `<div class="dx-smap"><div class="lbl">Gaps</div>${(c.gaps || []).map(g => `<div class="dx-gap" style="margin-bottom:8px"><b>${esc(g.state)}</b>: ${esc(g.missing)}${g.tried ? `<br><small>Tried: ${esc(g.tried)}</small>` : ''}${g.suggestion ? `<br><small>Suggestion: ${esc(g.suggestion)}</small>` : ''}</div>`).join('') || '<div class="muted">No gaps recorded.</div>'}
    <div class="lbl" style="margin-top:14px">Questions for you</div><div class="dx-qs">${(c.questions || []).map((q, i) => q.answered ? `<div class="dx-qq done"><p>${esc(q.question)}</p><div class="small">↳ ${esc(q.answer)}</div></div>`
      : `<div class="dx-qq"><p>${esc(q.question)}</p><div class="ans"><input type="text" data-keep="g${i}" placeholder="Your answer"><button class="btn sm primary" onclick="DX.answer(${i},'g${i}')">Answer</button></div></div>`).join('') || '<div class="muted">No questions.</div>'}</div></div>`;
}
const handoff = c => c.handoff ? `<div class="dx-smap"><p class="muted small">Exactly what the Journey Mapping Agent receives. Saved to <code>.owe/discovery/casebook/${esc(c.id)}/handoff.json</code> and the Atlas journey file.</p><pre class="json">${esc(JSON.stringify(c.handoff, null, 2))}</pre></div>` : '<div class="empty">Written when discovery finishes.</div>';

/* ------------------------------------------------------------------ Atlas */
P.atlas = async () => {
  try { D.atlas = await api('/api/dx/atlas/lineage'); } catch (e) { return `<div class="card empty">Could not load the Atlas: ${esc(e.message)}</div>`; }
  return atlasHtml();
};
function atlasHtml() {
  const A = D.atlas, st = A.stats || {}, bs = st.by_status || {}, bk = st.by_kind || {}, q = D.aQ.toLowerCase();
  const served = new Set(A.sources.flatMap(s => s.case_refs.map(c => c.id))).size;
  const order = { endorsed: 0, candidate: 1, observed: 2, deprecated: 3 };
  const rows = A.sources.filter(s => (!D.aKind || s.kind === D.aKind) && (!D.aStatus || s.status === D.aStatus) && (!D.aTag || s.tags.includes(D.aTag)) &&
    (!q || [s.ref, s.description, s.tags.join(' '), s.proves.map(p => p.state).join(' ')].join(' ').toLowerCase().includes(q)))
    .sort((a, b) => order[a.status] - order[b.status] || b.case_refs.length - a.case_refs.length || a.ref.localeCompare(b.ref));
  later(() => { const i = $('#dx-aq'); if (i) { i.oninput = () => { D.aQ = i.value; rerenderAtlas(); }; } });
  return `<div class="dx"><div class="page-h"><div><span class="kicker">Design and publish · Source discovery</span><h1>Source Atlas</h1>
      <p>Every source OWE knows: what it proves, its facts and vocabulary, and which journeys, cases and HLD modules rely on it. Discovery reads the Atlas before any query,
      so verified knowledge is reused instead of re-queried. Plain files in <code>${esc(A.dir.split('/').slice(-2).join('/'))}</code>; seeded from the knowledge pack.</p></div></div>
    <div class="kpis">
      <div class="kpi"><div class="v">${st.count || 0}</div><div class="l">sources</div><div class="s">${bk.table || 0} tables · ${bk.event || 0} events · ${bk.code || 0} code</div></div>
      <div class="kpi ok"><div class="v">${bs.endorsed || 0}</div><div class="l">endorsed</div><div class="s">confirmed by people</div></div>
      <div class="kpi brand"><div class="v">${bs.candidate || 0}</div><div class="l">candidates</div><div class="s">proven by agent or pack</div></div>
      <div class="kpi"><div class="v">${bs.observed || 0}</div><div class="l">observed</div><div class="s">facts only</div></div>
      <div class="kpi"><div class="v">${A.journeys.length}</div><div class="l">journeys mapped</div><div class="s">state → source bindings</div></div>
      <div class="kpi"><div class="v">${served}</div><div class="l">cases served</div><div class="s">from the Casebook</div></div></div>
    <div class="tabs"><button class="${D.aTab === 'sources' ? 'on' : ''}" onclick="DX.atab('sources')">Sources <span class="chip" style="padding:0 7px">${A.sources.length}</span></button>
      <button class="${D.aTab === 'journeys' ? 'on' : ''}" onclick="DX.atab('journeys')">Journeys <span class="chip" style="padding:0 7px">${A.journeys.length}</span></button></div>
    ${D.aTab === 'sources' ? `<div class="dx-atools"><input type="text" id="dx-aq" placeholder="Search refs, descriptions, states, tags" value="${esc(D.aQ)}">
      <select onchange="DX.af('aKind',this.value)"><option value="">All kinds</option>${['table', 'event', 'code'].map(k => `<option ${D.aKind === k ? 'selected' : ''} value="${k}">${k} (${bk[k] || 0})</option>`).join('')}</select>
      <select onchange="DX.af('aStatus',this.value)"><option value="">All statuses</option>${['endorsed', 'candidate', 'observed', 'deprecated'].map(k => `<option ${D.aStatus === k ? 'selected' : ''} value="${k}">${k} (${bs[k] || 0})</option>`).join('')}</select>
      <span class="hint">${rows.length} shown</span></div>
      <div class="dx-tags">${Object.entries(A.tags).slice(0, 40).map(([t, n]) => `<button class="${D.aTag === t ? 'on' : ''}" onclick="DX.af('aTag', DX.cur('aTag')==='${esc(t)}'?'':'${esc(t)}')">${esc(t)} · ${n}</button>`).join('')}</div>
      <div class="card flush" id="dx-atable">${atable(rows)}</div>` : journeys(A)}</div>`;
}
function atable(rows) {
  if (!rows.length) return `<div class="empty">${D.atlas.sources.length ? 'No sources match these filters.' : 'The Atlas is empty. Ask OWE about a problem and the sources it finds land here.'}</div>`;
  return `<table><tr><th style="width:30%">Source</th><th>Kind</th><th>Status</th><th>Proves</th><th style="width:24%">Leads to</th><th>Tags</th><th>Fresh</th></tr>
    ${rows.map(s => `<tr class="click" onclick="DX.entry('${esc(s.id)}')"><td><div class="ref">${esc(s.ref)}</div><div class="desc">${esc(s.description || s.layer || '')}</div></td>
      <td><span class="dx-kind k-${esc(s.kind)}">${esc(s.kind)}</span>${s.layer ? `<div class="desc">${esc(s.layer)}</div>` : ''}</td>
      <td><span class="dx-sb s-${esc(s.status)}">${esc(s.status)}</span>${s.comments ? `<div class="desc">💬 ${s.comments}</div>` : ''}</td>
      <td>${s.proves.map(p => `<div class="mono small">${esc(p.state)}</div>`).join('') || '<span class="desc">—</span>'}</td>
      <td><div class="dx-flow">${s.journeys.slice(0, 2).map(j => `<div>${esc(j.lob)}<span class="a">›</span>${esc((j.journey || '').slice(0, 42))}</div>`).join('')}
        <div>${s.case_refs.length} case${s.case_refs.length === 1 ? '' : 's'}<span class="a">·</span>${s.modules.map(esc).join(' → ')}</div></div></td>
      <td>${s.tags.slice(0, 5).map(t => `<span class="dx-tg">${esc(t)}</span>`).join('')}</td>
      <td><span class="dx-fresh ${s.freshness.fresh ? '' : 'no'} small">${s.freshness.fresh ? '✓ ' + (s.freshness.age_days < 1 ? 'today' : s.freshness.age_days + 'd') : 'stale'}</span></td></tr>`).join('')}</table>`;
}
function journeys(A) {
  if (!A.journeys.length) return '<div class="card empty">No journeys yet. Each finished discovery writes its state → source bindings here.</div>';
  return A.journeys.map(j => `<div class="card" style="margin-bottom:12px"><div class="card-h"><span class="dx-lob">${esc(j.lob)}</span><h2>${esc(j.journey)}</h2></div>
    <div class="dx-jgrid">${Object.entries(j.states).map(([s, v]) => `<div><span class="dx-state ${esc(v.status)}"><i></i>${esc(s)}</span></div><div class="mono small">${v.sources.map(esc).join('<br>') || '— no proof yet'}</div>`).join('')}</div>
    <div class="hint" style="margin-top:8px">Built from ${j.cases.length} case${j.cases.length === 1 ? '' : 's'} · updated ${ago(j.updated)} · input to the Journey Mapping Agent</div></div>`).join('');
}
function rerenderAtlas() {
  const q = D.aQ.toLowerCase(), A = D.atlas, order = { endorsed: 0, candidate: 1, observed: 2, deprecated: 3 };
  const rows = A.sources.filter(s => (!D.aKind || s.kind === D.aKind) && (!D.aStatus || s.status === D.aStatus) && (!D.aTag || s.tags.includes(D.aTag)) &&
    (!q || [s.ref, s.description, s.tags.join(' '), s.proves.map(p => p.state).join(' ')].join(' ').toLowerCase().includes(q)))
    .sort((a, b) => order[a.status] - order[b.status] || b.case_refs.length - a.case_refs.length || a.ref.localeCompare(b.ref));
  const t = $('#dx-atable'); if (t) t.innerHTML = atable(rows);
}
async function entry(id) {
  let e; try { e = await api('/api/dx/atlas/entry?id=' + encodeURIComponent(id)); } catch (x) { return toast(x.message, true); }
  const f = e.facts || {};
  const facts = [['Partition', f.partition_column], ['Rows', f.row_count?.toLocaleString?.()], ['Grain', f.grain], ['Last modified', f.last_modified], ['Latest event', f.latest_event],
    ['Avg / day', f.daily_volume_avg], ['Keys', (f.key_columns || []).slice(0, 6).join(', ')], ['Status columns', (f.status_columns || []).slice(0, 6).join(', ')],
    ['PII (never sampled)', (f.pii_columns || []).join(', ')], ['Freshness', typeof f.freshness === 'string' ? f.freshness : f.freshness ? JSON.stringify(f.freshness) : ''],
    ['Readers 7d', e.usage?.readers_7d], ['Queries 7d', e.usage?.queries_7d]].filter(([, v]) => v !== undefined && v !== null && v !== '');
  const vocab = Object.entries(f.status_values || {});
  const head = `<div class="row" style="margin-bottom:6px"><span class="dx-kind k-${esc(e.kind)}">${esc(e.kind)}</span><span class="dx-sb s-${esc(e.status)}">${esc(e.status)}</span>
      <span class="small muted">${e.freshness?.fresh ? 'fresh' : 'stale'} · verified ${ago(e.provenance?.last_verified)} by ${esc(e.provenance?.verified_by || '')}</span></div>
    <div class="mono" style="font-weight:700;font-size:14px;word-break:break-all">${esc(e.ref)}</div><div class="muted small">${esc(e.description || '')}</div>
    <div class="row" style="margin-top:8px">${e.status !== 'endorsed' ? `<button class="btn sm ok" onclick="DX.setStatus('${esc(e.id)}','endorsed')">Endorse</button>` : ''}
      ${e.status !== 'deprecated' ? `<button class="btn sm danger" onclick="DX.setStatus('${esc(e.id)}','deprecated')">Deprecate</button>` : `<button class="btn sm" onclick="DX.setStatus('${esc(e.id)}','candidate')">Restore</button>`}</div>`;
  const body = `<div class="dx"><section><h3>Proves</h3>${(e.proves || []).map(p => `<div class="dx-scard"><div class="ref">${esc(p.state)}</div><div class="how">${esc(p.how || '')}</div>
      <div class="meta">${p.key ? `<span>key <code>${esc(p.key)}</code></span>` : ''}<span>${Math.round((p.confidence || 0) * 100)}% confidence</span>${p.case ? `<span>from ${esc(p.case)}</span>` : ''}</div></div>`).join('') || '<p class="muted">Observed only: no state attributed yet.</p>'}</section>
    <section><h3>Leads to</h3>${(e.proves || []).map(p => `<div class="dx-lin"><span>${esc(e.ref.split('.').pop())}</span><span class="a">→</span><span>${esc(p.state)}</span><span class="a">→</span><span>${esc((e.lob || []).join(', ') || 'journey')}</span></div>`).join('')}
      ${Object.entries(e.case_titles || {}).map(([cid, t]) => `<div class="small">Case <a href="#/cases/${esc(cid)}" onclick="closeDrawer()">${esc(t)}</a></div>`).join('')}
      <div class="hint">HLD: Source discovery${(e.proves || []).length ? ' → Journey Mapping Agent → State machine (proof)' : ''}</div></section>
    ${facts.length ? `<section><h3>Facts</h3><dl class="kv">${facts.map(([k, v]) => `<dt>${esc(k)}</dt><dd class="mono small" style="word-break:break-word">${esc(v)}</dd>`).join('')}</dl></section>` : ''}
    ${vocab.length ? `<section><h3>Status vocabulary</h3>${vocab.map(([col, vs]) => `<div class="mono small" style="margin:4px 0">${esc(col)}</div>${res(['value', 'n'], vs.slice(0, 12))}`).join('')}</section>` : ''}
    ${(f.observations || []).length ? `<section><h3>Observations</h3><ul class="clean">${f.observations.map(o => `<li>${esc(o)}</li>`).join('')}</ul></section>` : ''}
    ${(e.tags || []).length || (e.caveats || []).length ? `<section><h3>Tags & caveats</h3>${(e.tags || []).map(t => `<span class="dx-tg">${esc(t)}</span>`).join('')}${(e.caveats || []).map(c => `<div class="dx-note">⚠ ${esc(c)}</div>`).join('')}</section>` : ''}
    <section><h3>Comments</h3>${(e.comments || []).map(c => `<div class="dx-cmt">${esc(c.text)}<small>${esc(c.by)} · ${ago(c.at)}</small></div>`).join('') || '<p class="muted small">Add what only people know: owners, quirks, known lag.</p>'}
      <div class="row"><input type="text" id="dx-cmt" style="flex:1" placeholder="Add a comment"><button class="btn sm" onclick="DX.comment('${esc(e.id)}')">Post</button></div></section>
    ${(e.provenance?.evidence || []).length ? `<section><h3>Evidence</h3>${e.provenance.evidence.slice(-4).reverse().map(x => `<div class="small muted">${esc(x.what)} · ${ago(x.at)} ${x.case ? '· ' + esc(x.case) : ''}</div>${x.sql ? `<pre class="sql">${hl(x.sql)}</pre>` : ''}`).join('')}</section>` : ''}
    <section><h3>History</h3><div class="dx-hist">${(e.history || []).slice().reverse().map(x => `<div>${esc(x.change)}<br><small>${esc(x.by)} · ${ago(x.at)}</small></div>`).join('')}</div></section></div>`;
  drawer(head, body);
}

/* ------------------------------------------------------------------ connections */
async function connections() {
  await Promise.all([loadHealth(), loadModels()]);
  const H = D.health || {}, l = H.llm || {}, b = H.bigquery || {}, c = H.code || {}, ev = H.events || {};
  const row = (ok, name, d) => `<div class="dx-conn-row"><span class="dot ${ok === true ? 'ok' : ok === 'warn' ? 'warn' : 'bad'}"></span><b>${name}</b><span class="d">${d}</span></div>`;
  drawer(`<span class="kicker">Platform</span><h2 style="margin:2px 0 0">Connections</h2>`, `<div class="dx">
    ${row(l.ok, 'AI gateway', l.ok ? `Bifrost at <code>${esc(l.url)}</code> · ${l.models} models · default <code>${esc(l.model)}</code>`
      : `${esc(l.error || 'Not connected')}<br>Without it, Brief and Discovery run rule-based (same tools, same trace).`)}
    <div style="margin:10px 0 16px"><div class="lbl">Bifrost email and key</div>
      <div class="row"><input type="email" id="dx-email" style="flex:1" value="${esc(l.email || '')}" placeholder="you@acko.tech" autocomplete="email"></div>
      <div class="row" style="margin-top:6px"><input type="password" id="dx-key" style="flex:1" placeholder="${l.key_set ? 'A key is set · paste a new one to replace it' : 'sk-bf-…'}" autocomplete="off"><button class="btn primary sm" onclick="DX.connect()">Connect</button></div>
      <div class="hint" style="margin-top:4px">Both are stored only on this computer in <code>.owe/discovery/</code> (gitignored, key mode 600). Or set <code>OWE_BIFROST_API_KEY</code> and <code>OWE_BIFROST_EMAIL</code> in <code>.env</code>.</div></div>
    ${row(b.ok, 'BigQuery', b.ok ? `${esc(b.mode)} · project <code>${esc(b.project)}</code>${b.note ? `<br>${esc(b.note)}` : ''}` : `${esc(b.error || '')}<br>Run <code>gcloud auth login</code>`)}
    ${row(c.ok ? true : 'warn', 'Code', c.ok ? `${(c.local_dirs || []).map(esc).join(', ')}${c.github ? ` · GitHub org <code>${esc(c.github_org)}</code>` : ''}` : 'Not configured: set <code>OWE_DISCOVERY_CODE_DIRS</code> and/or <code>OWE_DISCOVERY_GITHUB_TOKEN</code> + <code>OWE_DISCOVERY_GITHUB_ORG</code> in .env.')}
    ${row(true, 'Events', `Segment warehouse in BigQuery ✓ · Amplitude ${ev.amplitude ? '✓' : '– optional'} · Segment API ${ev.segment_api ? '✓' : '– optional'}`)}
    ${row(true, 'Source Atlas', `${H.atlas?.count || 0} sources · <code>${esc((H.atlas?.dir || '').split('/').slice(-2).join('/'))}</code>`)}
    ${row(true, 'Identity', `${esc(H.user || '')} (comments and endorsements)`)}</div>`);
}

/* ------------------------------------------------------------------ Journey Studio: show where the draft's sources came from */
const baseStudio = P.studio;
P.studio = async () => {
  const html = await baseStudio();
  const d = S.data.journey?.draft?.discovery;
  return d ? `<a class="origin" href="#/cases/${esc(d.case)}"><span>◎</span>From case <b>${esc(d.title || d.case)}</b><em>${d.mapped ?? d.matched} states mapped · ${d.matched} linked to case sources</em></a>` + html : html;
};

/* ------------------------------------------------------------------ actions */
Object.assign(window.DX, {
  example: b => { const t = $('#dx-in'); t.value = b.dataset.x; t.dispatchEvent(new Event('input')); t.focus(); },
  filter: f => { D.f = f; renderBook(); },
  toggle: n => { D.open.has(n) ? D.open.delete(n) : D.open.add(n); D.stick = false; renderCase(); },
  tab: t => { D.tab = t; D.stick = false; renderCase(); },
  jump: n => { D.tab = 'trace'; D.open.add(n); D.stick = false; renderCase(); setTimeout(() => $('#dx-step-' + n)?.scrollIntoView({ block: 'center' }), 30); },
  answer: async (i, key) => { const inp = document.querySelector(`[data-keep="${key}"]`), t = inp?.value.trim(); if (!t) return; inp.value = ''; await dxApi(`cases/${D.caseId}/message`, { text: t, answers: i }); toast('Answer sent to Discovery'); refreshCase(); },
  stop: async () => { await dxApi(`cases/${D.caseId}/stop`, {}); toast('Stopping after the current step'); },
  pin: async () => { await dxApi(`cases/${D.caseId}/pin`, {}); await refreshCase(); await loadCases(); renderBook(); },
  archive: async () => { if (!confirm('Archive this case? It moves to .owe/discovery/casebook/_archived.')) return; await dxApi(`cases/${D.caseId}/archive`, {}); await loadCases(); go('cases'); },
  toMapping: async btn => { btn.disabled = true; btn.textContent = 'Drafting…'; const fx = flow('discovery', 'mapping', D.case?.problem?.title); try { const r = await dxApi(`cases/${D.caseId}/journey`, {}); await fx; toast(r.states ? `${r.states} operational nodes mapped` : 'No operational states found'); go('studio'); } catch { flow.close(); btn.disabled = false; btn.textContent = 'Send to Journey Mapping →'; } },
  vocDays: d => { V.days = d; V.day = null; V.data = null; loadVoc(true); },
  vocRefresh: () => loadVoc(false, true),
  vocDay: d => { V.day = d; loadVoc(false); },
  vocLob: l => { V.lob = V.lob === l ? 'All' : l; renderVoc(); },
  vocSort: k => { V.sort = k; renderVoc(); },
  vocOpen: id => { V.open = V.open === id ? null : id; renderVoc(); },
  vocClear: () => { V.picked = null; pickedTag(); const t = $('#dx-in'); if (t) { t.value = ''; t.dispatchEvent(new Event('input')); } },
  vocUse: id => { const p = V.data.problems.find(x => x.id === id); V.picked = p; pickedTag(); const t = $('#dx-in'); t.value = p.statement; t.dispatchEvent(new Event('input')); window.scrollTo({ top: 0, behavior: 'smooth' }); setTimeout(() => t.focus(), 350); },
  vocStart: (id, btn) => { DX.vocUse(id); btn.disabled = true; setTimeout(submit, 250); },
  checkModel: async () => { const m = $('#dx-model')?.value; if (!m) return; toast('Checking ' + m + '…'); const r = await dxApi('models/check', { model: m }); toast(r.ok ? 'Qualified: ' + r.note : 'Not qualified: ' + r.note, !r.ok); await loadModels(); refreshComposer(); },
  setDefault: async () => { const m = $('#dx-model')?.value; await dxApi('models/default', { provider: $('#dx-prov')?.value || 'bifrost', model: m }); toast('Default model: ' + m); await loadModels(); refreshComposer(); },
  connections, connect: async () => { const k = $('#dx-key').value.trim(), em = $('#dx-email').value.trim(); if (!em || !k) { toast('Enter both your Bifrost email and key', true); return; } try { await dxApi('connect', { key: k, email: em }); toast('Bifrost connected'); D.model = null; await loadModels(); D.model = D.models.default; await connections(); refreshComposer(); renderTop(); } catch { /* toast shown */ } },
  retryModels: async () => { D.models = null; refreshComposer(); await loadModels(); refreshComposer(); },
  entry, atab: t => { D.aTab = t; $('#main').innerHTML = atlasHtml(); }, af: (k, v) => { D[k] = v; $('#main').innerHTML = atlasHtml(); }, cur: k => D[k],
  comment: async id => { const t = $('#dx-cmt').value.trim(); if (!t) return; await dxApi('atlas/comment', { id, text: t }); await entry(id); D.atlas = await api('/api/dx/atlas/lineage'); },
  setStatus: async (id, st) => { const reason = st === 'deprecated' ? prompt('Why deprecate this source?') : ''; if (reason === null) return; await dxApi('atlas/status', { id, status: st, reason: reason || '' }); toast('Source ' + st + ' · recorded in the decision ledger'); D.atlas = await api('/api/dx/atlas/lineage'); if (S.route[0] === 'atlas') $('#main').innerHTML = atlasHtml(); entry(id); },
});

/* ------------------------------------------------------------------ boot */
(async () => {
  await Promise.all([loadCases(), loadHealth()]);
  renderNav(); syncCtx(); if (isDx()) { renderTop(); if ((S.route[0] || 'ask') === 'ask' && !$('#dx-in')?.value) render(); }
  loadModels().then(refreshComposer);
  setInterval(async () => { await loadCases(); renderNav(); renderBook(); }, 6000);
  setInterval(loadHealth, 60000);
})();
})();
