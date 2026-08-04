const state = { mangas: [], selectedId: null };
const $ = (selector) => document.querySelector(selector);
const form = $('#manga-form');
const list = $('#manga-list');
const toast = $('#toast');
const escapeHtml = (value) => String(value ?? '').replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[char]));

async function api(path, options = {}) {
  const response = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(options.headers || {}) } });
  const contentType = response.headers.get('content-type') || '';
  const payload = contentType.includes('application/json') ? await response.json() : null;
  if (!response.ok) throw new Error(payload?.error || `Request failed (${response.status})`);
  return payload;
}

function notify(message, error = false) {
  toast.textContent = message;
  toast.classList.toggle('error', error);
  toast.classList.remove('hidden');
  window.clearTimeout(notify.timer);
  notify.timer = window.setTimeout(() => toast.classList.add('hidden'), 4600);
}

function formValues() {
  const data = new FormData(form);
  return {
    title: data.get('title')?.trim(), source_url: data.get('source_url')?.trim(),
    css_selector: data.get('css_selector')?.trim(), chapter_regex: data.get('chapter_regex')?.trim(),
    check_interval_minutes: Number(data.get('check_interval_minutes')),
    notifications_enabled: data.get('notifications_enabled') === 'on',
    selenium_enabled: data.get('selenium_enabled') === 'on'
  };
}

function selectManga(id) {
  state.selectedId = id;
  const manga = state.mangas.find((item) => item.id === id);
  if (!manga) return;
  for (const [key, value] of Object.entries(manga)) {
    const control = form.elements.namedItem(key);
    if (!control) continue;
    if (control.type === 'checkbox') control.checked = Boolean(value);
    else control.value = value ?? '';
  }
  $('#form-title').textContent = 'Edit subscription';
  $('#check-button').classList.remove('hidden');
  $('#delete-button').classList.remove('hidden');
  renderList();
}

function resetForm() {
  state.selectedId = null;
  form.reset();
  form.elements.check_interval_minutes.value = 60;
  form.elements.notifications_enabled.checked = true;
  $('#form-title').textContent = 'Add manga';
  $('#check-button').classList.add('hidden');
  $('#delete-button').classList.add('hidden');
  renderList();
}

function renderList() {
  if (!state.mangas.length) {
    list.innerHTML = '<div class="empty">No manga tracked yet.<br>Add your first release page to get started.</div>';
    return;
  }
  list.innerHTML = state.mangas.map((manga) => `
    <button class="manga-row ${manga.id === state.selectedId ? 'selected' : ''}" data-id="${manga.id}" type="button">
      <span><span class="manga-name">${escapeHtml(manga.title)}</span><span class="manga-url">${escapeHtml(manga.source_url)}</span><span class="manga-meta">Checks every ${manga.check_interval_minutes} min · ${manga.notifications_enabled ? 'Discord on' : 'Discord off'}</span></span>
      <span class="manga-chapter">${escapeHtml(manga.last_chapter || 'Not checked')}</span>
    </button>`).join('');
  list.querySelectorAll('[data-id]').forEach((button) => button.addEventListener('click', () => selectManga(Number(button.dataset.id))));
}

async function loadManga() {
  state.mangas = await api('/api/manga');
  if (state.selectedId && !state.mangas.some((item) => item.id === state.selectedId)) resetForm();
  renderList();
}

async function saveManga(event) {
  event.preventDefault();
  const values = formValues();
  try {
    const saved = await api(state.selectedId ? `/api/manga/${state.selectedId}` : '/api/manga', {
      method: state.selectedId ? 'PUT' : 'POST', body: JSON.stringify(values)
    });
    state.selectedId = saved.id;
    await loadManga();
    selectManga(saved.id);
    notify(`Saved ${saved.title}.`);
  } catch (error) { notify(error.message, true); }
}

async function deleteManga() {
  const manga = state.mangas.find((item) => item.id === state.selectedId);
  if (!manga || !window.confirm(`Delete ${manga.title}?`)) return;
  try {
    await api(`/api/manga/${manga.id}`, { method: 'DELETE' });
    resetForm();
    await loadManga();
    notify(`Deleted ${manga.title}.`);
  } catch (error) { notify(error.message, true); }
}

async function checkManga() {
  if (!state.selectedId) return;
  const button = $('#check-button');
  button.disabled = true; button.textContent = 'Checking…';
  try {
    const result = await api(`/api/manga/${state.selectedId}/check`, { method: 'POST', body: '{}' });
    await loadManga();
    notify(result.message || 'Check complete.');
  } catch (error) { notify(error.message, true); }
  finally { button.disabled = false; button.textContent = 'Check now'; }
}

async function openSettings() {
  try {
    const settings = await api('/api/settings');
    const settingsForm = $('#settings-form');
    for (const [key, value] of Object.entries(settings)) if (settingsForm.elements[key]) settingsForm.elements[key].value = value;
    $('#settings-dialog').showModal();
  } catch (error) { notify(error.message, true); }
}

async function saveSettings(event) {
  event.preventDefault();
  const settingsForm = $('#settings-form');
  try {
    await api('/api/settings', { method: 'PUT', body: JSON.stringify({ discord_webhook_url: settingsForm.elements.discord_webhook_url.value.trim(), api_port: settingsForm.elements.api_port.value }) });
    $('#settings-dialog').close(); notify('Settings saved. Restart after changing the port.');
  } catch (error) { notify(error.message, true); }
}

async function start() {
  try { await api('/health'); $('#api-status').textContent = '● Local API connected'; } catch { $('#api-status').textContent = '● API unavailable'; }
  await loadManga();
  form.addEventListener('submit', saveManga);
  $('#new-button').addEventListener('click', resetForm);
  $('#delete-button').addEventListener('click', deleteManga);
  $('#check-button').addEventListener('click', checkManga);
  $('#settings-button').addEventListener('click', openSettings);
  $('#settings-form').addEventListener('submit', saveSettings);
  $('#close-settings').addEventListener('click', () => $('#settings-dialog').close());
}
start().catch((error) => notify(error.message, true));
