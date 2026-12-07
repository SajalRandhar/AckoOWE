const modelSelection = (() => {
  const providers = [
    ['bifrost', 'Bifrost', 'BF', 'ACKO gateway'],
    ['openai', 'ChatGPT', 'OA', 'OpenAI API', 'OpenAI'],
    ['anthropic', 'Claude', 'AN', 'Anthropic API', 'Anthropic'],
    ['gemini', 'Gemini', 'GE', 'Google AI API'],
    ['compatible', 'OpenAI-compatible', 'API', 'Workspace endpoint'],
  ];
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));
  const option = (value, text, selected) => `<option value="${escape(value)}"${selected ? ' selected' : ''}>${escape(text)}</option>`;

  function modelOptions(access, provider, model) {
    const models = access.providers[provider]?.models || [];
    const placeholder = model && !models.includes(model) ? option('', 'Choose an available model', true) : '';
    return placeholder + models.map(id => option(id, id, model === id)).join('');
  }

  function fields(access, {provider = access.provider, model = access.selected_model} = {}) {
    const connected = providers.filter(([id]) => access.providers[id]?.connected);
    const providerAvailable = connected.some(([id]) => id === provider);
    return `<label>Provider<select name="provider" required>
      ${providerAvailable ? '' : option('', 'Choose a connected provider', true)}
      ${connected.map(([id, name, , , providerName]) => option(id, providerName || name, id === provider)).join('')}
      </select></label>
      <label>Model<select name="model" required${providerAvailable ? '' : ' disabled'}>
      ${providerAvailable ? modelOptions(access, provider, model) : option('', 'Choose a provider first', true)}
      </select></label>`;
  }

  function updateModels(form, access) {
    const provider = form.elements.provider.value;
    const model = form.elements.model;
    model.disabled = !access.providers[provider]?.connected;
    model.innerHTML = model.disabled ? option('', 'Choose a provider first', true)
      : modelOptions(access, provider, provider === access.provider ? access.selected_model : null);
  }

  return {providers, fields, updateModels};
})();
