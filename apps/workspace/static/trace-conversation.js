function createTraceConversation({request, post}) {
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));
  const skillLabel = slug => slug.replace(/^owe-/, '').replaceAll('-', ' ');
  let active;
  let catalog;

  function work(turn) {
    if (!turn.activity?.length) return '';
    const labels = {working:'In progress', complete:'Done', needs_input:'Needs input', stopped:'Stopped'};
    return `<details data-detail="work" class="trace-work"${turn.state === 'pending' ? ' open' : ''}><summary>Investigation activity</summary>
      <ol>${turn.activity.map((step, index) => `<li><span class="trace-work-state">${escape(step.status === 'working' && (turn.state !== 'pending' || index < turn.activity.length - 1) ? 'Started' : labels[step.status] || step.status)}</span>
        <div><strong>${escape(step.title)}</strong><p>${escape(step.detail)}</p>
        ${turn.state !== 'complete' && step.links?.length ? `<ul>${step.links.map(item => `<li><a href="#trace/${escape(item.id)}">${escape(item.title)}</a></li>`).join('')}</ul>` : ''}</div></li>`).join('')}</ol></details>`;
  }

  function transcript(panel, turns) {
    const log = panel.querySelector('[data-trace-turns]');
    const disclosures = new Map([...log.querySelectorAll('[data-turn-id] details[data-detail]')].map(details => [
      `${details.closest('[data-turn-id]').dataset.turnId}/${details.dataset.detail}`, details.open]));
    log.innerHTML = turns.map(turn => `<article class="trace-turn" data-turn-id="${escape(turn.id || 'submitting')}">
      <div class="trace-question"><strong>You</strong><p>${escape(turn.question)}</p></div>
      <div class="trace-answer"><strong>${turn.configuration.provider === 'demo' ? 'Evidence preview' : 'OWE'}</strong>
        ${work(turn)}
        ${turn.state === 'pending' ? (turn.activity?.length ? '' : '<p>Submitting your question…</p>') : turn.state === 'failed' ? '<p>Answer unavailable. Review the activity and try again.</p>' : `
          <p>${escape(turn.reply.answer)}</p><p><strong>Next step</strong> · ${escape(turn.reply.next_step)}</p>
          ${turn.reply.basis ? `<details data-detail="basis"><summary>Why this answer</summary><p>${escape(turn.reply.basis)}</p></details>` : ''}
          ${turn.reply.evidence.length ? `<details data-detail="evidence"><summary>Evidence (${turn.reply.evidence.length})</summary><ul>${turn.reply.evidence.map(card => `<li>
            ${card.kind === 'history' ? `<a href="#trace/${escape(card.run_id)}">${escape(card.label)}</a><p>Prior investigation · ${escape(card.reason)}</p>` : `
              ${card.kind === 'code' ? (card.url?.startsWith('https://github.com/ackotech/') ? `<a href="${escape(card.url)}" target="_blank" rel="noreferrer">${escape(card.label)}</a>` : `<strong>${escape(card.label)}</strong>`) : `<button type="button" class="secondary" data-evidence-state="${escape(card.state)}">${escape(card.label)}</button>`}
              <div><code>${escape(card.source)}</code> · ${card.kind === 'code' ? 'Code evidence' : card.eligible ? `${escape(card.observed)} of ${escape(card.eligible)} observed` : 'No linked observations'}</div>`}</li>`).join('')}</ul></details>` : ''}
          ${turn.reply.related_traces?.length ? `<details data-detail="memory"><summary>Related traces (${turn.reply.related_traces.length})</summary><ul>${turn.reply.related_traces.map(item => `<li>
            <a href="#trace/${escape(item.id)}">${escape(item.title)}</a><p>${escape(item.reason)} · ${item.reused ? 'Used as prior context' : 'Available to review'}</p></li>`).join('')}</ul></details>` : ''}
          ${turn.reply.source_note ? `<p class="trace-caption">${escape(turn.reply.source_note)}</p>` : ''}
          <details data-detail="model"><summary>Model and skills used</summary><p>${escape(turn.configuration.model)} · ${turn.configuration.skills.map(name => escape(skillLabel(name))).join(', ')}</p></details>`}
      </div></article>`).join('');
    for (const details of log.querySelectorAll('[data-turn-id] details[data-detail]')) {
      const key = `${details.closest('[data-turn-id]').dataset.turnId}/${details.dataset.detail}`;
      if (disclosures.has(key)) details.open = disclosures.get(key);
    }
    log.scrollTop = log.scrollHeight;
  }

  async function mount(run) {
    const panel = document.getElementById('trace-conversation');
    const current = {panel};
    active = current;
    panel.innerHTML = '<p role="status">Loading conversation…</p>';
    try {
      const [access, library, turns, source] = await Promise.all([
        request('/api/agent-access'), catalog ? Promise.resolve(catalog) : request('/api/skills'),
        request(`/api/trace/conversation/${run.id}`),
        request('/api/trace/source-status'),
      ]);
      if (active !== current || !panel.isConnected) return;
      catalog = library;
      const latest = turns.at(-1)?.configuration;
      const available = Object.values(access.providers).some(provider => provider.connected);
      const canSend = access.demo || available;
      const problem = run.scope.intent || run.scope.cluster_label || run.scope.reason;
      panel.innerHTML = `<div class="trace-conversation-header"><div><h2>Conversation</h2>
        <p>${run.scope.intent ? 'Your problem' : 'From Pulse'} · ${escape(problem)}</p></div><span class="trace-state">Saved to this Trace</span></div>
        ${source.github_configured && (!source.github || !run.result.github_sources?.length) ? `<p><a class="secondary" href="/auth/github?next=trace/${escape(run.id)}">${source.github ? 'Verify GitHub access and retry Trace' : 'Connect GitHub and retry Trace'}</a></p>` : ''}
        <div data-trace-turns role="log" aria-label="Conversation messages"></div>
        ${canSend ? `<form class="trace-composer">
          ${access.demo ? '<p class="trace-preview-label">Local evidence preview</p>' : `<div class="trace-model-fields">${modelSelection.fields(access, latest || {})}</div>`}
          ${access.demo ? '' : `<p class="trace-caption" data-code-status></p><details class="trace-skill-picker"><summary>Add code</summary>
            <p>The selected model will read the code you attach. Remove secrets and customer data first.</p>
            <label>Choose a code file<input type="file" name="code_file"></label>
            <label>Filename<input type="text" name="code_filename" maxlength="120" value="snippet.txt"></label>
            <label>Paste code<textarea name="code" rows="5" maxlength="24000" spellcheck="false"></textarea></label></details>`}
          <details class="trace-skill-picker"><summary><span data-skill-count>Skills · Automatic</span></summary>
            <label>Find a skill<input type="search" data-skill-search placeholder="Search ${library.skills.length} skills"></label>
            <div class="trace-skill-list">${library.skills.map(skill => `<label><input type="checkbox" name="skill" value="${escape(skill.name)}"${!latest?.automatic && latest?.skills.includes(skill.name) ? ' checked' : ''}>
              <span>${escape(skillLabel(skill.name))}<small>${escape(skill.scope_owner)}</small></span></label>`).join('')}</div></details>
          ${turns.length ? '' : '<div class="actions trace-starters"><button type="button" class="secondary" data-question="What does the evidence show, and where are the biggest gaps?">Find the evidence gaps</button><button type="button" class="secondary" data-question="What is the most likely explanation, and what fix or test should we consider next?">Explore a possible fix</button></div>'}
          <label>Ask Trace<textarea name="question" rows="2" maxlength="2400" required placeholder="Ask what happened, what evidence is missing, or what to try next."></textarea></label>
          <div class="actions"><button class="primary" type="submit">Send</button><p role="status"></p></div>
        </form>` : '<p><a href="#settings/keys">Connect a model provider</a> to ask a question about this Trace.</p>'}`;
      transcript(panel, turns);
      bind(current, run.id, access, turns, source);
    } catch (error) {
      if (active === current && panel.isConnected) panel.querySelector('[role=status]').textContent = error.message;
    }
  }

  function bind(current, id, access, turns, source) {
    const {panel} = current;
    const form = panel.querySelector('form');
    const visible = () => active === current && panel.isConnected && !panel.closest('#trace-workspace').hidden;
    const reload = () => request(`/api/trace/conversation/${id}`);
    const reloadLatest = () => request(`/api/trace/conversation/${id}?latest=1`);
    const pending = list => list.at(-1)?.state === 'pending';
    let currentTurns = turns;
    let submitting = false;
    let pollTimer;
    let pollGeneration = 0;
    const status = form?.querySelector('[role=status]');
    const send = form?.querySelector('button[type=submit]');
    const chosen = () => [...form.querySelectorAll('[name=skill]:checked')].map(input => input.value);
    const updateSkills = () => {
      const count = chosen().length;
      form.querySelector('[data-skill-count]').textContent = count ? `Skills · ${count} selected` : 'Skills · Automatic';
    };
    function schedulePoll() {
      clearTimeout(pollTimer);
      pollTimer = setTimeout(poll, 650);
    }
    async function poll() {
      if (!visible()) return;
      const generation = pollGeneration;
      try {
        const [latest] = await reloadLatest();
        if (!visible() || generation !== pollGeneration) return;
        if (latest && JSON.stringify(latest) !== JSON.stringify(currentTurns.at(-1))) {
          const existing = currentTurns.at(-1)?.id === latest.id;
          currentTurns = [...(existing ? currentTurns.slice(0, -1) : currentTurns), latest];
          transcript(panel, currentTurns);
        }
        if (submitting || pending(currentTurns)) schedulePoll();
        else if (send) { send.disabled = false; status.textContent = ''; }
      } catch (error) {
        if (!visible() || !status || generation !== pollGeneration) return;
        status.textContent = error.message;
        if (submitting || pending(currentTurns)) schedulePoll();
      }
    }
    if (pending(turns)) {
      if (send) send.disabled = true;
      schedulePoll();
    }
    panel.addEventListener('click', event => {
      const state = event.target.closest('[data-evidence-state]')?.dataset.evidenceState;
      if (state) traceWorkspace.openEvidence(state);
    });
    if (!form) return;
    function showSource() {
      const note = form.querySelector('[data-code-status]');
      if (!note) return;
      const provider = form.elements.provider.value;
      note.textContent = source.github ? (source.provider && source.provider === provider ? 'Trace can analyze the GitHub files pinned during discovery.' :
        'Select the approved model to analyze pinned GitHub code, or attach code for this model.') :
        !source.repository ? 'No Git source connected to OWE. Contact your workspace admin or add code here.' :
        source.provider && source.provider === provider ? `Trace will search ${source.repository} in Git when you send a question.` :
        `Git checkout ${source.repository} is available for discovery. Add code to share it with this model.`;
    }
    showSource();
    updateSkills();
    form.addEventListener('click', event => {
      const question = event.target.closest('[data-question]')?.dataset.question;
      if (question) { form.elements.question.value = question; form.elements.question.focus(); }
    });
    form.addEventListener('change', async event => {
      if (event.target.name === 'provider') { modelSelection.updateModels(form, access); showSource(); }
      if (event.target.name === 'code_file') {
        const file = event.target.files[0];
        if (file) {
          try {
            if (file.size > 24000) throw new Error('Choose a text file under 24 KB or paste the relevant excerpt.');
            const code = await file.text();
            if (code.includes('\u0000')) throw new Error('Choose a plain text code file.');
            form.elements.code.value = code;
            form.elements.code_filename.value = file.name.replace(/[^A-Za-z0-9_.-]/g, '_').slice(0, 120);
            status.textContent = '';
          } catch (error) { status.textContent = error.message; }
          event.target.value = '';
        }
      }
      if (event.target.name === 'skill') {
        if (chosen().length > 5) { event.target.checked = false; status.textContent = 'Choose up to five skills for a question.'; }
        updateSkills();
      }
    });
    form.addEventListener('input', event => {
      if (!event.target.matches('[data-skill-search]')) return;
      const query = event.target.value.trim().toLowerCase();
      for (const label of form.querySelectorAll('.trace-skill-list label')) label.hidden = !label.textContent.toLowerCase().includes(query);
    });
    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (send.disabled) return;
      const data = new FormData(form);
      const question = data.get('question').trim();
      const code = data.get('code');
      if (!question) return;
      send.disabled = true;
      submitting = true;
      form.elements.question.readOnly = true;
      status.textContent = '';
      transcript(panel, [...currentTurns, {question, state:'pending', configuration:{provider:data.get('provider') || 'demo'}}]);
      schedulePoll();
      try {
        const attachment = code?.trim() ? {code, code_filename:data.get('code_filename').trim()} : {};
        const list = await post('/api/trace/conversation', {id, question, provider:data.get('provider'), model:data.get('model'), skills:chosen(), ...attachment});
        if (!visible()) return;
        currentTurns = list;
        transcript(panel, list);
        form.elements.question.value = '';
        if (form.elements.code) form.elements.code.value = '';
        status.textContent = '';
      } catch (error) {
        if (!visible()) return;
        status.textContent = error.message;
        try {
          const list = await reload();
          if (visible()) { currentTurns = list; transcript(panel, list); }
        } catch { if (visible()) transcript(panel, currentTurns); }
      } finally {
        submitting = false;
        pollGeneration++;
        clearTimeout(pollTimer);
        if (pending(currentTurns) && visible()) schedulePoll();
        send.disabled = pending(currentTurns);
        form.elements.question.readOnly = false;
      }
    });
  }

  return {mount};
}
