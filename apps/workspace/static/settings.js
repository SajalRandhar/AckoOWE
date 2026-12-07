function createSettingsWorkspace({post}) {
  const content = document.getElementById('settings-content');
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));
  const {providers} = modelSelection;
  const names = Object.fromEntries(providers.map(([id, name]) => [id, name]));
  const badges = {bigquery:'BQ', drive:'GD', sheets:'GS', github:'GH', jira:'JI', gmail:'GM', slack:'SL', 'google-chat':'GC'};
  let account;
  let access;
  let catalog;
  let panel;
  let editor;
  let busy = false;

  const badge = (text, style = '') => `<span class="settings-status ${style}">${escape(text)}</span>`;
  const title = (heading, description) => `<div class="settings-intro"><h2>${escape(heading)}</h2><p>${escape(description)}</p></div>`;

  function initialize(session, status, entries) {
    account = session;
    catalog = entries;
    applyAccess(status);
  }

  function applyAccess(status) {
    access = status;
    document.getElementById('key-required').hidden = status.connected || !Object.keys(status.providers).length;
  }

  function profile() {
    const name = account.name || 'OWE account';
    const initials = name.trim().split(/\s+/).slice(0, 2).map(word => word[0]).join('').toUpperCase();
    return `${title('Profile', 'Your identity and workspace setup.')}
      <section class="settings-card settings-account">
        <span class="settings-avatar" aria-hidden="true">${escape(initials)}</span>
        <div><h3>${escape(name)}</h3><p>${escape(account.email || 'Local demo account')}</p></div>
        ${badge(access.demo ? 'Demo identity' : 'Verified work email', access.demo ? '' : 'positive')}
      </section>
      <div class="settings-profile-grid">
        <section class="settings-card"><h3>Google Workspace</h3><p>${access.demo ? 'SSO is unconfigured on this instance. Your work email and account controls appear after Google sign-in.' : 'Your name and email come from your verified work account.'}</p>
          ${access.demo ? '<a href="#settings/access">View access model</a>' : '<button id="profile-sign-out" type="submit" class="secondary" form="logout">Sign out</button>'}</section>
        <section class="settings-card"><h3>Model access</h3><p>${access.demo ? 'The demo runs with a local classifier.' : access.connected ? `${escape(names[access.provider])} · ${escape(access.selected_model)}` : 'Add a key when you need model-based Pulse updates.'}</p>
          <a href="#settings/keys">Manage API keys</a></section>
      </div>`;
  }

  function providerMark(id, mark) {
    return `<span class="settings-mark" data-tone="${id}" aria-hidden="true">${mark}</span>`;
  }

  function keyForm(id) {
    if (!id) return '';
    const replacing = access.providers[id].connected;
    const label = `${names[id]} ${id === 'bifrost' ? 'virtual key' : 'API key'}`;
    return `<form class="settings-key-form" data-key-form="${id}">
      <label for="agent-key">${replacing ? 'New ' : ''}${label}</label>
      <div class="settings-inline-form"><input id="agent-key" name="key" type="password" maxlength="512"
        autocomplete="new-password" spellcheck="false" autocapitalize="none" placeholder="Paste your ${id === 'bifrost' ? 'virtual key' : 'API key'}" required>
        <button type="submit" class="primary">Verify and ${replacing ? 'replace' : 'save'}</button>
        ${replacing ? '<button type="button" class="secondary" data-key-cancel>Cancel</button>' : ''}</div>
      ${id === 'bifrost' ? '<p><a href="https://docs.google.com/document/d/1ukD6oDoFhLZNXW1KuDpI5RcWRQayHZMH/edit" target="_blank" rel="noreferrer">Get a Bifrost virtual key ↗</a></p>' : ''}
      <p class="settings-form-status" role="status"></p>
    </form>`;
  }

  function savedKey(id, name, mark) {
    const count = access.providers[id].models.length;
    return `<div class="settings-key-row provider-row">
      ${providerMark(id, mark)}<div class="provider-name"><h4>${name}</h4><p>${count} ${count === 1 ? 'model' : 'models'} available</p></div>
      <span class="masked-key" aria-label="Saved key is hidden">•••• ••••</span>
      ${id === access.provider && access.connected ? badge('Default', 'positive') : ''}
      <div class="provider-actions"><button class="secondary" type="button" data-key-editor="${id}" aria-label="Replace ${name} key">Replace</button>
      <button class="settings-text-button" type="button" data-key-remove="${id}" aria-label="Remove ${name} key">Remove</button></div>
    </div>`;
  }

  function keySettings() {
    const available = providers.filter(([id]) => access.providers[id]);
    const connected = available.filter(([id]) => access.providers[id].connected);
    const connectedProviders = connected.map(([id]) => id);
    const chosen = connectedProviders.includes(access.provider) ? access.provider : connectedProviders[0];
    const active = editor ?? available.find(([id]) => !access.providers[id].connected)?.[0];
    return `${title('API keys', 'Connect multiple providers and choose the default model for your Pulse updates.')}
      ${available.length ? `<section class="settings-card settings-key-setup" aria-labelledby="key-setup-heading">
        <h3 id="key-setup-heading">Connect a provider</h3>
        <div class="settings-provider-picker" role="group" aria-label="Model providers">
          ${available.map(([id, name, mark, kind]) => `<button class="settings-provider-option" type="button" data-key-editor="${id}" aria-pressed="${active === id}">
            ${providerMark(id, mark)}<span><strong>${name}</strong><small>${access.providers[id].connected ? 'Connected' : kind}</small></span></button>`).join('')}
        </div>
        ${keyForm(active)}
        <p class="settings-key-note">Keys are verified with the selected provider, encrypted, and visible only as a mask.</p>
        ${access.providers.compatible ? '' : '<details class="settings-key-note"><summary>Team gateway or custom endpoint</summary><p>A workspace administrator can register an OpenAI-compatible endpoint here.</p></details>'}
      </section>` : `<section class="settings-callout"><div><h3>${access.demo ? 'Local classifier' : 'Model setup required'}</h3><p>${access.demo ? 'Sign in to a Google Workspace deployment to connect personal API keys.' : 'Ask your workspace administrator to enable a model provider.'}</p></div></section>`}
      <p id="settings-key-status" class="settings-form-status" role="status"></p>
      ${connected.length ? `<section class="settings-card settings-saved-keys"><h3>Saved keys</h3>${connected.map(args => savedKey(...args)).join('')}</section>` : ''}
      ${chosen ? `<section class="settings-card">
        <h3>My default model</h3><p>Used for Pulse updates you start.</p>
        <form id="settings-default-model" class="settings-default-model">
          ${modelSelection.fields(access, {provider: chosen, model: access.connected ? access.selected_model : null})}
          <button class="primary" type="submit">Save default</button>
        </form></section>` : ''}`;
  }

  function connections() {
    const cards = group => catalog.connections.filter(item => item.group === group).map(item => `
      <article class="settings-card connection-card">
        <div class="connection-top"><span class="settings-mark" data-tone="${item.id}" aria-hidden="true">${badges[item.id]}</span>
        ${badge(item.status, item.status === 'Access verified' ? 'positive' : '')}</div>
        <h3>${escape(item.name)}</h3><p>${escape(item.summary)}</p>
        ${item.can_connect ? `<a href="/auth/github?next=settings/connections">${item.status === 'GitHub linked' ? 'Reconnect GitHub' : 'Connect GitHub'}</a>` : ''}
        ${item.status === 'Access denied' ? '<p>The configured identity couldn’t access the approved resource.</p>' : ''}
        <div class="connection-foot"><span>${escape(item.identity)}</span><details>
          <summary>Details <span class="sr-only">for ${escape(item.name)}</span></summary>
          <p>${escape(item.access)}</p>
          <p><strong>Setup</strong> · ${escape(item.requirement)}</p>
        </details></div>
      </article>`).join('');
    const needsGoogleConsent = catalog.connections.some(item => item.requires_consent && ['Ready to check', 'Authorization incomplete'].includes(item.status));
    return `${title('Connections', 'See what OWE can access with your work account and which integrations need setup.')}
      <section class="settings-callout"><div><h3>Google data access</h3><p>OWE checks approved Google sources using the identity listed on each connection.</p>
        ${needsGoogleConsent ? '<a class="secondary" href="/auth/google-data">Authorize Google data</a>' : ''}</div></section>
      <section class="connection-section"><h3>Evidence sources</h3><div class="connection-grid">${cards('Evidence')}</div></section>
      <section class="connection-section"><h3>Delivery and actions</h3><div class="connection-grid">${cards('Actions')}</div></section>`;
  }

  function people() {
    return `${title('People & access', 'OWE access is scoped to a portfolio, journey, or action. Source permissions are checked separately.')}
      <section class="settings-callout"><div><h3>${escape(account.name || 'OWE account')}</h3>
        <p>${escape(account.email || 'Shared local demo account')}${access.demo ? ' · Synthetic workspace' : ' · Verified Google Workspace sign-in'}</p></div>
        ${badge(access.demo ? 'Demo access' : 'Signed in')}</section>
      <section class="settings-card settings-role-list">
        <header><h3>Proposed roles</h3><p>Role assignments are pending workspace entitlement setup.</p></header>
        ${catalog.roles.map(role => `<div class="settings-role"><div><h4>${escape(role.name)}</h4><span>${escape(role.scope)}</span></div><p>${escape(role.description)}</p></div>`).join('')}
      </section>`;
  }

  function show(page) {
    if (panel !== page) editor = undefined;
    panel = page;
    for (const link of document.querySelectorAll('[data-settings-nav]')) {
      if (link.dataset.settingsNav === page) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
    content.innerHTML = ({profile, keys:keySettings, connections, access:people})[page]();
  }

  async function update(url, data, message, control, {clearEditor = false} = {}) {
    if (busy) return;
    busy = true;
    control.disabled = true;
    const startPanel = panel;
    try {
      applyAccess(await post(url, data));
      if (clearEditor) editor = undefined;
      show(panel);
      const output = panel === startPanel && document.getElementById('settings-key-status');
      if (output) output.textContent = message;
    } catch (error) {
      if (startPanel === panel) {
        const output = control.closest('form')?.querySelector('[role=status]') || document.getElementById('settings-key-status');
        if (output) output.textContent = error.message;
      }
    } finally {
      busy = false;
      control.disabled = false;
    }
  }

  content.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (busy || !button) return;
    if (button.dataset.keyEditor || button.hasAttribute('data-key-cancel')) {
      editor = button.dataset.keyEditor;
      show(panel);
      document.getElementById('agent-key')?.focus();
    } else if (button.dataset.keyRemove) {
      if (!window.confirm(`Remove the saved ${names[button.dataset.keyRemove]} key from OWE?`)) return;
      update('/api/agent-access/remove', {provider:button.dataset.keyRemove}, 'Key removed.', button, {clearEditor:true});
    }
  });

  content.addEventListener('change', event => {
    const form = event.target.closest('#settings-default-model');
    if (!form || event.target.name !== 'provider') return;
    modelSelection.updateModels(form, access);
  });

  content.addEventListener('submit', event => {
    const form = event.target;
    event.preventDefault();
    if (busy) return;
    if (form.dataset.keyForm) {
      const input = form.elements.key;
      const key = input.value.trim();
      input.value = '';
      const status = form.querySelector('[role=status]');
      status.textContent = 'Verifying key…';
      update('/api/agent-access', {provider:form.dataset.keyForm, key}, 'Key verified and saved.', event.submitter, {clearEditor:true});
    } else if (form.id === 'settings-default-model') {
      update('/api/agent-access/model', Object.fromEntries(new FormData(form)), 'Default model saved.', event.submitter);
    }
  });

  function updateCatalog(entries) {
    catalog = entries;
    if (panel === 'connections') show(panel);
  }

  return {initialize, show, updateCatalog};
}
