'use strict';

const state = {
  apiReady: false,
  bootstrap: null,
  currentPage: 'dashboard',
  currentJobId: null,
  pollTimer: null,
  chatStep: 0,
  chatAnswers: {},
  chatBusy: false,
  settings: { animations: true, tiktok: 'discovery', excludePrevious: true },
  initialized: false,
  initializing: false,
  eventsBound: false,
};

const BUILT_IN_BRIEF_TEXT = 'Find 50 creators in UAE, Qatar, and KSA across YouTube, Instagram, TikTok, and Twitch. Focus on Gaming, Technology, and Lifestyle. Use Balanced mode, keep at least 65% Low tier, verify base country and a public contact route, and exclude previously selected creators.';
const BUILT_IN_BRIEF = Object.freeze({
  target: 50,
  countries: ['UAE', 'Qatar', 'KSA'],
  platforms: ['YouTube', 'Instagram', 'TikTok', 'Twitch'],
  niches: ['Gaming', 'Technology', 'Lifestyle'],
  speed: 'Balanced',
});

const questions = [
  {
    id: 'target',
    prompt: 'How many creators do you need in this batch?',
    placeholder: 'Example: 50 — or type “Use the ShadeTools default brief”',
    quick: [
      { label: 'USE BUILT-IN BRIEF', action: () => useBuiltInBrief() },
      '25', '50', '100'
    ],
    validate: 'validate_target',
  },
  {
    id: 'countries',
    prompt: 'Which countries should I search? UAE, Qatar, and KSA are the default, but you can enter any countries.',
    placeholder: 'Example: UAE, Qatar, KSA',
    quick: ['UAE, Qatar, KSA', 'UAE', 'KSA'],
    validate: 'validate_countries',
  },
  {
    id: 'platforms',
    prompt: 'Which platforms should I include?',
    placeholder: 'Example: YouTube, Instagram, TikTok, Twitch',
    quick: ['All platforms', 'YouTube, Instagram', 'YouTube only'],
    validate: 'validate_platforms',
  },
  {
    id: 'niches',
    prompt: 'What niches are you targeting? Be as specific as you want.',
    placeholder: 'Example: Gaming, Technology, Lifestyle',
    quick: ['Gaming, Technology, Lifestyle', 'Gaming', 'Technology'],
    validate: 'validate_niches',
  },
  {
    id: 'speed',
    prompt: 'How thorough should this search be? Balanced is recommended. Fast keeps TikTok lightweight; Deep checks more public evidence and can take longer.',
    placeholder: 'Fast, Balanced, or Deep',
    quick: ['Balanced (recommended)', 'Fast', 'Deep'],
    validate: 'validate_speed',
  },
];

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const sleep = (ms) => new Promise(resolve => setTimeout(resolve, ms));

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

function formatNumber(value) {
  const n = Number(value || 0);
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 100_000 ? 0 : 1)}K`;
  return n.toLocaleString();
}

function formatDate(value) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
}

function statusClass(status) {
  return String(status || '').toLowerCase().replaceAll(' ', '-');
}

function toast(message, type = '') {
  const item = document.createElement('div');
  item.className = `toast ${type}`;
  item.textContent = message;
  $('#toast-stack').append(item);
  setTimeout(() => item.remove(), 4200);
}

const mockCreators = [
  { creator_key: 'demo1', creator_name: 'PixelPro', primary_platform: 'YouTube', primary_followers: 1240000, country_code: 'AE', base_country: 'United Arab Emirates', niche: 'Gaming — EA FC and football gaming', tier: 'Mid', record_status: 'Outreach Ready', business_email: 'business@example.com', primary_contact_type:'Email', primary_contact:'business@example.com', contact_ready:true, country_confidence:'Confirmed from independent public evidence', lead_score: 91, activity_status: 'Highly active', review_notes: '' },
  { creator_key: 'demo2', creator_name: 'TechNova', primary_platform: 'Instagram', primary_followers: 850000, country_code: 'SA', base_country: 'Saudi Arabia', niche: 'Technology — Smartphones and consumer electronics', tier: 'Mid', record_status: 'Outreach Ready', business_email: 'hello@example.com', primary_contact_type:'Email', primary_contact:'hello@example.com', contact_ready:true, country_confidence:'Confirmed from independent public evidence', lead_score: 87, activity_status: 'Active', review_notes: '' },
  { creator_key: 'demo3', creator_name: 'LifeWithZed', primary_platform: 'TikTok', primary_followers: 620000, country_code: 'QA', base_country: 'Qatar', niche: 'Lifestyle — Daily life and general entertainment', tier: 'Low', record_status: 'Needs Review', business_email: '', primary_contact_type:'Instagram DM', primary_contact:'https://instagram.com/example', contact_ready:false, country_confidence:'Strong single-source signal — second source required', lead_score: 71, activity_status: 'Active', review_notes: 'Email needs a second official source.' },
];

const mockApi = {
  bootstrap: async () => ({ ok: true, version: '6.2.0', counts: { creators: 128, outreach_ready: 34, needs_review: 67, duplicates_blocked: 29, country_verified: 88, contact_ready: 71 }, latest_job: {}, active_job: {}, youtube_key_configured: true, settings: {}, defaults: { target: 50, countries: 'UAE, Qatar, KSA', platforms: ['YouTube','Instagram','TikTok','Twitch'], niches: 'Gaming, Technology, Lifestyle' } }),
  dashboard_data: async () => ({ ok: true, counts: { creators: 128, outreach_ready: 34, needs_review: 67, duplicates_blocked: 29, country_verified: 88, contact_ready: 71 }, recent: mockCreators, latest_job: {} }),
  validate_target: async value => { const n = Number(value); return Number.isInteger(n) && n >= 1 && n <= 500 ? { ok:true, value:n, display:`${n} creators` } : { ok:false, error:'Enter a whole number from 1 to 500.' }; },
  validate_countries: async value => ({ ok: !!String(value).trim(), inputs: String(value).split(',').map(x=>x.trim()), names: String(value).split(',').map(x=>x.trim()), display: String(value), error: 'Enter at least one country.' }),
  validate_platforms: async value => ({ ok:true, value: String(value).toLowerCase().includes('all') ? ['YouTube','Instagram','TikTok','Twitch'] : String(value).replace(' only','').split(',').map(x=>x.trim()), display: String(value).toLowerCase().includes('all') ? 'YouTube, Instagram, TikTok, Twitch' : String(value).replace(' only','') }),
  validate_niches: async value => ({ ok:true, value:String(value).split(',').map(x=>x.trim()), display:String(value) }),
  validate_speed: async value => ({ ok:true, value:String(value).toLowerCase().startsWith('fast')?'Fast':String(value).toLowerCase().startsWith('deep')?'Deep':'Balanced', display:String(value).toLowerCase().startsWith('fast')?'Fast':String(value).toLowerCase().startsWith('deep')?'Deep':'Balanced' }),
  start_search: async () => ({ ok:false, error:'Search is disabled in design preview mode.' }),
  latest_job: async () => ({ ok:true, job:{} }),
  list_jobs: async () => ({ ok:true, jobs:[] }),
  list_creators: async filters => ({ ok:true, creators: mockCreators.filter(c => !filters?.status || c.record_status === filters.status), filters:{ countries:['AE','SA','QA'], tiers:['Low','Mid','High'], platforms:['YouTube','Instagram','TikTok'], statuses:['Outreach Ready','Needs Review'] } }),
  get_creator: async key => ({ ok:true, creator:mockCreators.find(c=>c.creator_key===key) || mockCreators[0] }),
  save_setting: async () => ({ok:true}),
  reset_search_state: async () => ({ok:true}),
  open_excel: async () => ({ok:true}),
  open_output_folder: async () => ({ok:true}),
  window_minimize: async () => ({ok:true}),
  window_toggle_maximize: async () => ({ok:true}),
  window_close: async () => ({ok:true}),
};

const PREVIEW_MODE = new URLSearchParams(window.location.search).get('preview') === '1';

function nativeApiAvailable() {
  return Boolean(window.pywebview?.api && typeof window.pywebview.api.bootstrap === 'function');
}

async function callApi(method, ...args) {
  let api;
  if (nativeApiAvailable()) {
    api = window.pywebview.api;
  } else if (PREVIEW_MODE) {
    api = mockApi;
  } else {
    throw new Error('The native desktop bridge is not ready yet.');
  }
  if (typeof api[method] !== 'function') throw new Error(`API method not found: ${method}`);
  return await api[method](...args);
}

function setSystemStatus(status) {
  const label = $('#system-status');
  const led = $('#system-led');
  label.textContent = status.toUpperCase();
  led.className = 'system-led';
  if (['RUNNING','QUEUED','STOPPING'].includes(status.toUpperCase())) led.classList.add('running');
  if (['FAILED','ERROR'].includes(status.toUpperCase())) led.classList.add('error');
}

function showPage(page) {
  state.currentPage = page;
  $$('.page').forEach(el => el.classList.toggle('active', el.id === `page-${page}`));
  $$('.nav-item').forEach(el => el.classList.toggle('active', el.dataset.page === page));
  $('.workspace').scrollTop = 0;
  if (page === 'dashboard') loadDashboard();
  if (page === 'history') loadHistory();
  if (page === 'database') loadCreators('database');
  if (page === 'outreach') loadCreators('outreach', 'Outreach Ready');
  if (page === 'review') loadCreators('review', 'Needs Review');
  if (page === 'search' && !state.currentJobId && $('#chat-messages').children.length === 0) resetChat();
}

function fillCounts(counts = {}) {
  $('#metric-creators').textContent = formatNumber(counts.creators);
  $('#metric-country').textContent = formatNumber(counts.country_verified);
  $('#metric-contact').textContent = formatNumber(counts.contact_ready);
  $('#metric-ready').textContent = formatNumber(counts.outreach_ready);
  $('#metric-duplicates').textContent = formatNumber(counts.duplicates_blocked || counts.selected_total);
  $('#nav-ready-count').textContent = formatNumber(counts.outreach_ready);
  $('#nav-review-count').textContent = formatNumber(counts.needs_review);
}

async function loadDashboard() {
  const result = await callApi('dashboard_data');
  if (!result.ok) return toast(result.error || 'Could not load dashboard.', 'error');
  fillCounts(result.counts);
  renderRecent(result.recent || []);
  renderDashboardJob(result.latest_job || {});
}

function renderRecent(creators) {
  const root = $('#recent-creators');
  if (!creators.length) {
    root.className = 'creator-list empty-state';
    root.textContent = 'No creator records yet. Start a search to build the database.';
    return;
  }
  root.className = 'creator-list';
  root.innerHTML = creators.map(c => `
    <div class="creator-list-row" data-creator-key="${escapeHtml(c.creator_key)}">
      <div class="creator-name-cell"><strong>${escapeHtml(c.creator_name)}</strong><small>${escapeHtml(c.primary_platform || 'Unknown platform')}</small></div>
      <span>${formatNumber(c.primary_followers)}</span>
      <span>${escapeHtml(c.country_code || '—')}</span>
      <span class="status-badge ${c.record_status === 'Outreach Ready' ? 'ready' : ''}">${escapeHtml(c.record_status || 'Unknown')}</span>
    </div>`).join('');
  root.querySelectorAll('[data-creator-key]').forEach(row => row.addEventListener('click', () => openCreator(row.dataset.creatorKey)));
}

function renderDashboardJob(job) {
  const empty = $('#dashboard-job-empty');
  const live = $('#dashboard-job-live');
  const badge = $('#dashboard-job-badge');
  if (!job?.job_id) {
    empty.classList.remove('hidden'); live.classList.add('hidden'); badge.textContent = 'IDLE'; badge.className = 'status-badge';
    return;
  }
  empty.classList.add('hidden'); live.classList.remove('hidden');
  badge.textContent = String(job.status || 'unknown').toUpperCase();
  badge.className = `status-badge ${statusClass(job.status)}`;
  $('#dashboard-job-progress').style.width = `${Math.max(0, Math.min(100, Number(job.progress || 0)))}%`;
  $('#dashboard-job-message').textContent = job.message || 'Search status available.';
  $('#dashboard-job-meta').textContent = `${formatDate(job.created_at)} · ${job.selected_count || 0} selected`;
  $('#dashboard-open-job').onclick = () => { state.currentJobId = job.job_id; showPage('search'); resumeJob(job); };
}

function addMessage(role, text) {
  const row = document.createElement('div');
  row.className = `message-row ${role}`;
  const time = new Date().toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
  if (role === 'bot') {
    row.innerHTML = `<img src="assets/robot_face_pixel.png" class="message-avatar pixel-image" alt=""><div class="message-content"><div class="message-bubble">${escapeHtml(text)}</div><div class="message-meta">SHADETOOLS · ${time}</div></div>`;
  } else {
    row.innerHTML = `<div class="message-content"><div class="message-bubble">${escapeHtml(text)}</div><div class="message-meta">YOU · ${time}</div></div>`;
  }
  $('#chat-messages').append(row);
  $('#chat-messages').scrollTop = $('#chat-messages').scrollHeight;
}

async function botMessage(text, delay = 480) {
  state.chatBusy = true;
  updateComposer();
  $('#typing-indicator').classList.remove('hidden');
  $('#chat-messages').scrollTop = $('#chat-messages').scrollHeight;
  if (state.settings.animations) await sleep(delay);
  $('#typing-indicator').classList.add('hidden');
  addMessage('bot', text);
  state.chatBusy = false;
  updateComposer();
}

function renderQuickReplies(items = []) {
  const root = $('#quick-replies');
  root.innerHTML = '';
  items.forEach(item => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'quick-chip';
    button.textContent = typeof item === 'string' ? item : item.label;
    button.addEventListener('click', () => {
      if (typeof item === 'string') submitAnswer(item);
      else item.action();
    });
    root.append(button);
  });
}

function updateComposer() {
  const form = $('#chat-form');
  const input = $('#chat-input');
  const question = questions[state.chatStep];
  const disabled = state.chatBusy || state.currentJobId || state.chatStep >= questions.length;
  form.classList.toggle('disabled', !!disabled);
  input.disabled = !!disabled;
  input.placeholder = question?.placeholder || 'Search brief complete';
  if (!disabled) setTimeout(() => input.focus(), 80);
}

async function resetChat() {
  state.chatStep = 0;
  state.chatAnswers = {};
  state.currentJobId = null;
  $('#chat-messages').innerHTML = '';
  $('#chat-error').classList.add('hidden');
  $('#search-progress-panel').classList.add('hidden');
  $('#open-results-after').classList.add('hidden');
  updateBrief();
  renderQuickReplies([]);
  await botMessage('Hi. I’ll build the creator search with you one question at a time. Country and contact verification stay strict by default.');
  askCurrentQuestion();
}

async function askCurrentQuestion() {
  const question = questions[state.chatStep];
  if (!question) return showConfirmation();
  await botMessage(question.prompt);
  renderQuickReplies(question.quick);
  updateComposer();
}

function isBuiltInBriefCommand(value) {
  const normalized = String(value || '').trim().toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  return [
    'use the shadetools default brief',
    'use shadetools default brief',
    'use default brief',
    'default brief',
    'use built in brief',
    'built in brief',
    'default search',
  ].includes(normalized);
}

async function useBuiltInBrief() {
  if (state.chatBusy || state.currentJobId) return;
  state.chatBusy = true;
  $('#chat-messages').innerHTML = '';
  $('#chat-error').classList.add('hidden');
  $('#search-progress-panel').classList.add('hidden');
  $('#open-results-after').classList.add('hidden');
  renderQuickReplies([]);
  addMessage('bot', 'I’ll use the built-in ShadeTools search brief. You can review it before anything starts.');
  addMessage('user', BUILT_IN_BRIEF_TEXT);
  state.chatAnswers = {
    target: BUILT_IN_BRIEF.target,
    countries: [...BUILT_IN_BRIEF.countries],
    platforms: [...BUILT_IN_BRIEF.platforms],
    niches: [...BUILT_IN_BRIEF.niches],
    speed: BUILT_IN_BRIEF.speed,
  };
  state.chatStep = questions.length;
  state.chatBusy = false;
  updateBrief();
  updateComposer();
  await showConfirmation();
}

async function submitAnswer(rawValue) {
  if (state.chatBusy || state.currentJobId) return;
  const question = questions[state.chatStep];
  if (!question) return;
  const value = String(rawValue ?? '').trim();
  if (!value) return showChatError('Please enter an answer.');
  if (isBuiltInBriefCommand(value)) {
    $('#chat-input').value = '';
    return useBuiltInBrief();
  }
  $('#chat-error').classList.add('hidden');
  let result;
  try { result = await callApi(question.validate, value); }
  catch (error) { return showChatError(error.message); }
  if (!result.ok) return showChatError(result.error || 'That answer is not valid.');

  addMessage('user', result.display || value);
  if (question.id === 'target') state.chatAnswers.target = result.value;
  if (question.id === 'countries') state.chatAnswers.countries = result.inputs || result.names;
  if (question.id === 'platforms') state.chatAnswers.platforms = result.value;
  if (question.id === 'niches') state.chatAnswers.niches = result.value;
  if (question.id === 'speed') state.chatAnswers.speed = result.value;
  state.chatStep += 1;
  $('#chat-input').value = '';
  renderQuickReplies([]);
  updateBrief();
  await askCurrentQuestion();
}

function showChatError(message) {
  const error = $('#chat-error');
  error.textContent = message;
  error.classList.remove('hidden');
  $('#chat-input').focus();
}

function updateBrief() {
  const rows = $$('#brief-summary > div');
  rows[0].querySelector('dd').textContent = state.chatAnswers.target ? `${state.chatAnswers.target} CREATORS` : '—';
  rows[1].querySelector('dd').textContent = state.chatAnswers.countries?.join(', ') || '—';
  rows[2].querySelector('dd').textContent = state.chatAnswers.platforms?.join(', ') || '—';
  rows[3].querySelector('dd').textContent = state.chatAnswers.niches?.join(', ') || '—';
  rows[4].querySelector('dd').textContent = (state.chatAnswers.speed || '—').toUpperCase();
  rows[7].querySelector('dd').textContent = state.settings.excludePrevious ? 'BLOCK PREVIOUS' : 'ALLOW REPEATS';
}

async function showConfirmation() {
  const a = state.chatAnswers;
  const summary = `I’m ready. I’ll run a ${a.speed || 'Balanced'} search in ${a.countries.join(', ')} for ${a.target} creators across ${a.platforms.join(', ')}, focused on ${a.niches.join(', ')}. Base country and public contact routes must be verified before a lead becomes Outreach Ready. I’ll protect the minimum 65% Low-tier mix and ${state.settings.excludePrevious ? 'block previously selected creators' : 'allow previous creators'}.`;
  await botMessage(summary);
  await botMessage('Start the search now?');
  renderQuickReplies([
    { label: '▶ START SEARCH', action: startSearch },
    { label: '↻ CHANGE ANSWERS', action: resetChat },
  ]);
  updateComposer();
}

async function startSearch() {
  renderQuickReplies([]);
  const mode = state.chatAnswers.speed || 'Balanced';
  const target = Number(state.chatAnswers.target || 50);
  const tiktokMode = state.settings.tiktok === 'disabled' ? 'disabled' : (mode === 'Deep' ? 'deep' : 'discovery');
  const payload = {
    ...state.chatAnswers,
    tiktok_mode: tiktokMode,
    exclude_previous: state.settings.excludePrevious,
    strict_email: true,
    strict_country: true,
    youtube_results: mode === 'Fast' ? Math.max(5, Math.ceil(target / 5)) : mode === 'Deep' ? Math.min(40, Math.ceil(target / 2)) : Math.min(30, Math.ceil(target / 4)),
    web_results: mode === 'Fast' ? 2 : mode === 'Deep' ? 7 : 4,
    max_profiles: mode === 'Fast' ? Math.max(40, target * 3) : mode === 'Deep' ? Math.min(1200, target * 6) : Math.min(800, target * 4),
    evidence_budget: mode === 'Fast' ? Math.max(20, target) : mode === 'Deep' ? Math.min(300, target * 4) : Math.min(180, target * 2),
  };
  const validation = await callApi('validate_request', payload);
  if (!validation.ok) {
    await botMessage(`I could not start: ${validation.error}`);
    renderQuickReplies([{label:'↻ REVIEW BRIEF', action:resetChat}]);
    return;
  }
  addMessage('user', 'Start search');
  await botMessage('Starting the creator engine now. The search runs inside this desktop app—no browser or command window will open.');
  const result = await callApi('start_search', payload);
  if (!result.ok) {
    await botMessage(`The search did not start: ${result.error}`);
    if (result.active_job?.job_id) {
      state.currentJobId = result.active_job.job_id;
      resumeJob(result.active_job);
    } else {
      renderQuickReplies([{label:'RESET SEARCH STATE', action:resetSearchState}, {label:'TRY AGAIN', action:startSearch}]);
    }
    return;
  }
  state.currentJobId = result.job_id;
  $('#search-progress-panel').classList.remove('hidden');
  setSystemStatus('running');
  updateComposer();
  beginPolling();
}

function resumeJob(job) {
  if (!job?.job_id) return;
  state.currentJobId = job.job_id;
  $('#search-progress-panel').classList.remove('hidden');
  updateProgress(job);
  if (['queued','running','stopping'].includes(job.status)) beginPolling();
  updateComposer();
}

function beginPolling() {
  clearInterval(state.pollTimer);
  pollJob();
  state.pollTimer = setInterval(pollJob, 1200);
}

async function pollJob() {
  if (!state.currentJobId) return;
  const result = await callApi('get_job', state.currentJobId);
  if (!result.ok) return;
  const job = result.job;
  updateProgress(job);
  if (!['queued','running','stopping'].includes(job.status)) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
    fillCounts(job.counts || {});
    setSystemStatus(job.status === 'completed' ? 'ready' : job.status);
    const finishedJobId = state.currentJobId;
    state.currentJobId = null;
    updateComposer();
    if (job.status === 'completed') {
      await botMessage(`Search complete. ${job.selected_count || 0} creators were selected and the database was updated.`);
      renderQuickReplies([{label:'VIEW OUTREACH READY', action:()=>showPage('outreach')}, {label:'NEW SEARCH', action:resetChat}]);
      $('#open-results-after').classList.remove('hidden');
    } else if (job.status === 'cancelled') {
      await botMessage('Search cancelled safely. Any creator records already saved were kept.');
      renderQuickReplies([{label:'NEW SEARCH', action:resetChat}]);
    } else {
      await botMessage(`The search stopped: ${job.error_text || job.message || 'Unknown error'}`);
      renderQuickReplies([{label:'RESET AND RETRY', action:async()=>{ await resetSearchState(); await resetChat(); }}]);
    }
  }
}

function updateProgress(job) {
  const progress = Math.max(0, Math.min(100, Number(job.progress || 0)));
  $('#progress-fill').style.width = `${progress}%`;
  $('#progress-percent').textContent = `${Math.round(progress)}%`;
  $('#progress-title').textContent = String(job.status || 'running').toUpperCase();
  $('#progress-current').textContent = job.current || 0;
  $('#progress-total').textContent = job.total || 0;
  $('#progress-selected').textContent = job.selected_count || 0;
  $('#progress-message').textContent = job.message || 'Working…';
  $('#live-log').textContent = (job.logs || []).join('\n');
  $('#cancel-search').classList.toggle('hidden', !['queued','running','stopping'].includes(job.status));
}

async function loadHistory() {
  const result = await callApi('list_jobs', 100);
  const root = $('#history-list');
  if (!result.ok || !result.jobs?.length) {
    root.innerHTML = '<div class="center-empty panel pixel-corners">No saved searches yet.</div>';
    return;
  }
  root.innerHTML = result.jobs.map(job => {
    const req = job.request || {};
    return `<article class="history-card pixel-corners" data-job-id="${escapeHtml(job.job_id)}">
      <div class="history-card-header"><h3>${escapeHtml((req.countries || []).join(' · ') || 'CREATOR SEARCH')}</h3><span class="status-badge ${statusClass(job.status)}">${escapeHtml(String(job.status).toUpperCase())}</span></div>
      <p>${escapeHtml((req.platforms || []).join(', '))}<br>${escapeHtml((req.niches || []).join(', '))}</p>
      <div class="history-meta"><div><span>REQUESTED</span><strong>${req.target || 0}</strong></div><div><span>SELECTED</span><strong>${job.selected_count || 0}</strong></div><div><span>DATE</span><strong>${escapeHtml(formatDate(job.created_at).split(',')[0])}</strong></div></div>
    </article>`;
  }).join('');
  root.querySelectorAll('[data-job-id]').forEach(card => card.addEventListener('click', async () => {
    const result = await callApi('get_job', card.dataset.jobId);
    if (!result.ok) return;
    state.currentJobId = result.job.job_id;
    showPage('search');
    resumeJob(result.job);
  }));
}

async function loadCreators(target, fixedStatus = '') {
  const filters = { status: fixedStatus, limit: 500 };
  if (target === 'database') {
    filters.search = $('#database-search')?.value || '';
    filters.country = $('#country-filter')?.value || '';
    filters.tier = $('#tier-filter')?.value || '';
    filters.platform = $('#platform-filter')?.value || '';
    filters.status = $('#status-filter')?.value || '';
  }
  const result = await callApi('list_creators', filters);
  if (!result.ok) return toast(result.error || 'Could not load creators.', 'error');
  if (target === 'database') {
    populateFilters(result.filters || {});
    renderDatabase(result.creators || []);
  } else if (target === 'outreach') renderOutreach(result.creators || []);
  else renderReview(result.creators || []);
}

function populateSelect(selector, values, label) {
  const select = $(selector);
  const current = select.value;
  select.innerHTML = `<option value="">${label}</option>` + (values || []).map(v => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join('');
  select.value = current;
}
function populateFilters(filters) {
  populateSelect('#country-filter', filters.countries, 'ALL COUNTRIES');
  populateSelect('#tier-filter', filters.tiers, 'ALL TIERS');
  populateSelect('#platform-filter', filters.platforms, 'ALL PLATFORMS');
  populateSelect('#status-filter', filters.statuses, 'ALL STATUSES');
}

function countryDisplay(c) {
  if (c.base_country) return c.base_country;
  return c.search_market ? `Not verified · searched in ${c.search_market}` : 'Not verified';
}
function contactDisplay(c) {
  if (c.primary_contact) return `${c.primary_contact_type || 'Contact'} · ${c.primary_contact}`;
  if (c.business_email) return `Email · ${c.business_email}`;
  return 'No verified contact';
}
function renderDatabase(creators) {
  const body = $('#database-body');
  $('#database-empty').classList.toggle('hidden', creators.length > 0);
  body.innerHTML = creators.map(c => `<tr data-key="${escapeHtml(c.creator_key)}"><td><strong>${escapeHtml(c.creator_name)}</strong><br><small>${escapeHtml(c.primary_platform || '')}</small></td><td>${formatNumber(c.primary_followers)}</td><td><strong>${escapeHtml(countryDisplay(c))}</strong><br><small>${escapeHtml(c.country_confidence || '')}</small></td><td>${escapeHtml(c.niche || '—')}</td><td><span class="status-badge">${escapeHtml(c.tier || '—')}</span></td><td><span class="status-badge ${c.record_status === 'Outreach Ready' ? 'ready' : ''}">${escapeHtml(c.record_status || '—')}</span></td><td class="contact-cell">${escapeHtml(contactDisplay(c))}</td><td><button class="table-action">→</button></td></tr>`).join('');
  bindCreatorRows(body);
}
function renderOutreach(creators) {
  const body = $('#outreach-body');
  $('#outreach-empty').classList.toggle('hidden', creators.length > 0);
  body.innerHTML = creators.map(c => `<tr data-key="${escapeHtml(c.creator_key)}"><td><strong>${escapeHtml(c.creator_name)}</strong></td><td>${formatNumber(c.primary_followers)}</td><td>${escapeHtml(countryDisplay(c))}</td><td>${escapeHtml(c.niche || '—')}</td><td>${escapeHtml(c.primary_platform || '—')}</td><td class="contact-cell">${escapeHtml(contactDisplay(c))}</td><td class="score-cell">${c.lead_score || 0}</td><td><button class="table-action">→</button></td></tr>`).join('');
  bindCreatorRows(body);
}
function reviewIssues(c) {
  const issues = [];
  const countryVerified = String(c.country_confidence || '').startsWith('Confirmed') || String(c.country_confidence || '').startsWith('Manually verified');
  if (!countryVerified || !c.base_country) issues.push('BASE COUNTRY');
  if (!c.contact_ready || !c.primary_contact) issues.push('CONTACT');
  if (!['Highly active','Active','Semi-active'].includes(c.activity_status)) issues.push('ACTIVITY');
  if (c.content_status !== 'Pass') issues.push('CONTENT');
  if (Number(c.identity_confidence || 0) < 75) issues.push('IDENTITY');
  if (!['Low','Mid','High'].includes(c.tier)) issues.push('FOLLOWERS');
  return issues;
}
function renderReview(creators) {
  const body = $('#review-body');
  $('#review-empty').classList.toggle('hidden', creators.length > 0);
  const sorted = [...creators].sort((a,b) => reviewIssues(b).length - reviewIssues(a).length || Number(b.primary_followers||0) - Number(a.primary_followers||0));
  body.innerHTML = sorted.map(c => {
    const issues = reviewIssues(c);
    const issueHtml = issues.length ? issues.map(issue => `<span class="issue-chip">${escapeHtml(issue)}</span>`).join('') : '<span class="issue-chip neutral">GENERAL REVIEW</span>';
    const reason = c.review_notes || c.contact_verification || 'Manual verification required';
    return `<tr data-key="${escapeHtml(c.creator_key)}"><td><strong>${escapeHtml(c.creator_name)}</strong><br><small>${escapeHtml(c.primary_platform || '')}</small></td><td>${formatNumber(c.primary_followers)}</td><td>${escapeHtml(countryDisplay(c))}</td><td>${escapeHtml(c.niche || '—')}</td><td><div class="issue-list">${issueHtml}</div><small class="issue-reason">${escapeHtml(reason)}</small></td><td class="score-cell">${c.lead_score || 0}</td><td><button class="table-action" title="Open verification record">VERIFY</button></td></tr>`;
  }).join('');
  bindCreatorRows(body);
}
function bindCreatorRows(root) {
  root.querySelectorAll('tr[data-key]').forEach(row => row.addEventListener('click', () => openCreator(row.dataset.key)));
}

async function openCreator(key) {
  const result = await callApi('get_creator', key);
  if (!result.ok) return toast(result.error || 'Creator not found.', 'error');
  const c = result.creator;
  const links = [['YouTube',c.youtube_url],['Instagram',c.instagram_url],['TikTok',c.tiktok_url],['Twitch',c.twitch_url],['Website',c.website_url]].filter(x=>x[1]);
  $('#creator-modal-content').innerHTML = `
    <div class="creator-detail-head"><div><span class="eyebrow">CREATOR RECORD</span><h2>${escapeHtml(c.creator_name)}</h2><p>${escapeHtml(c.niche || 'Niche requires review')}</p></div><span class="status-badge ${c.record_status === 'Outreach Ready' ? 'ready' : ''}">${escapeHtml(c.record_status || 'Unknown')}</span></div>
    <div class="creator-detail-grid">
      <div class="detail-block"><span>FOLLOWERS</span><strong>${formatNumber(c.primary_followers)}</strong></div>
      <div class="detail-block"><span>PRIMARY PLATFORM</span><strong>${escapeHtml(c.primary_platform || '—')}</strong></div>
      <div class="detail-block"><span>TIER</span><strong>${escapeHtml(c.tier || '—')}</strong></div>
      <div class="detail-block"><span>BASE COUNTRY</span><strong>${escapeHtml(countryDisplay(c))}</strong></div>
      <div class="detail-block"><span>ACTIVITY</span><strong>${escapeHtml(c.activity_status || '—')}</strong></div>
      <div class="detail-block"><span>LEAD SCORE</span><strong>${c.lead_score || 0}/100</strong></div>
      <div class="detail-block"><span>BEST CONTACT</span><strong>${escapeHtml(contactDisplay(c))}</strong></div>
      <div class="detail-block"><span>CONTACT VERIFICATION</span><strong>${escapeHtml(c.contact_verification || '—')}</strong></div>
      <div class="detail-block"><span>COUNTRY CONFIDENCE</span><strong>${escapeHtml(c.country_confidence || '—')}</strong></div>
      <div class="detail-block wide"><span>COUNTRY BASIS</span><strong>${escapeHtml(c.country_basis || 'No verified evidence')}</strong></div>
    </div>
    <div class="creator-links">${links.map(([name,url])=>`<button data-url="${escapeHtml(url)}">${name.toUpperCase()} ↗</button>`).join('')}</div>
    <div class="creator-note">${escapeHtml(c.review_notes || 'No additional review notes.')}</div>
    <details class="manual-verification">
      <summary>MANUAL VERIFICATION · USE WHEN A PLATFORM HIDES PUBLIC DATA</summary>
      <p>Only save information you personally confirmed from an official/public source. This is recorded as an operator override.</p>
      <div class="manual-grid">
        <label><span>BASE COUNTRY</span><input id="manual-country" value="${escapeHtml(c.base_country || '')}" placeholder="Example: UAE"></label>
        <label class="wide"><span>COUNTRY SOURCE / NOTE</span><input id="manual-country-basis" value="" placeholder="Example: official Instagram bio + management page"></label>
        <label><span>CONTACT TYPE</span><select id="manual-contact-type"><option value="">Choose</option><option>Email</option><option>WhatsApp</option><option>Phone</option><option>Contact form</option><option>Instagram DM</option><option>TikTok DM</option><option>Telegram</option><option>Management</option></select></label>
        <label><span>CONTACT VALUE</span><input id="manual-contact" value="" placeholder="Email, number, handle, or URL"></label>
        <label class="wide"><span>CONTACT SOURCE URL</span><input id="manual-contact-url" value="" placeholder="https://official-source.example/contact"></label>
      </div>
      <button id="save-manual-verification" class="primary-action compact">SAVE VERIFIED INFORMATION</button>
    </details>`;
  $('#creator-modal').classList.remove('hidden');
  $$('#creator-modal-content [data-url]').forEach(button => button.addEventListener('click', e => { e.stopPropagation(); callApi('open_external', button.dataset.url); }));
  $('#save-manual-verification').addEventListener('click', async () => {
    const payload = {
      country: $('#manual-country').value,
      country_basis: $('#manual-country-basis').value,
      contact_type: $('#manual-contact-type').value,
      contact: $('#manual-contact').value,
      contact_url: $('#manual-contact-url').value,
    };
    const saved = await callApi('verify_creator', key, payload);
    if (!saved.ok) return toast(saved.error || 'Could not save verification.', 'error');
    toast('Verified information saved.', 'success');
    await openCreator(key);
    fillCounts((await callApi('dashboard_data')).counts || {});
  });
}

async function resetSearchState() {
  const result = await callApi('reset_search_state');
  if (result.ok) {
    state.currentJobId = null;
    clearInterval(state.pollTimer);
    setSystemStatus('ready');
    toast('Active search state reset. Creator data was kept.', 'success');
    $('#search-progress-panel').classList.add('hidden');
    return true;
  }
  toast(result.error || 'Could not reset search state.', 'error');
  return false;
}

function bindEvents() {
  $$('.nav-item').forEach(button => button.addEventListener('click', () => showPage(button.dataset.page)));
  $$('[data-go-search]').forEach(button => button.addEventListener('click', () => showPage('search')));
  $$('[data-page-link]').forEach(button => button.addEventListener('click', () => showPage(button.dataset.pageLink)));
  $('#chat-form').addEventListener('submit', event => { event.preventDefault(); submitAnswer($('#chat-input').value); });
  $('#restart-chat').addEventListener('click', () => { if (state.currentJobId) return toast('Cancel the active search before restarting the chat.', 'error'); resetChat(); });
  $('#use-built-in-brief').addEventListener('click', useBuiltInBrief);
  $('#settings-use-built-in').addEventListener('click', () => { showPage('search'); setTimeout(useBuiltInBrief, 120); });
  $('#copy-built-in-answer').addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(BUILT_IN_BRIEF_TEXT);
      toast('Built-in answer copied.', 'success');
    } catch (_) {
      const field = $('#built-in-answer-text');
      field.focus(); field.select();
      toast('Answer selected. Press Ctrl+C to copy.', 'success');
    }
  });
  $('#cancel-search').addEventListener('click', async () => { if (!state.currentJobId) return; const r=await callApi('cancel_search',state.currentJobId); if(!r.ok) toast(r.error,'error'); });
  $('#open-results-after').addEventListener('click', () => showPage('outreach'));
  $('#refresh-database').addEventListener('click', () => loadCreators('database'));
  $('#database-search').addEventListener('keydown', event => { if(event.key==='Enter') loadCreators('database'); });
  ['#country-filter','#tier-filter','#platform-filter','#status-filter'].forEach(selector => $(selector).addEventListener('change', () => loadCreators('database')));
  $('#open-output').addEventListener('click', () => callApi('open_output_folder'));
  $('#open-excel').addEventListener('click', async () => { const r=await callApi('open_excel'); if(!r.ok) toast(r.error,'error'); });
  $('#outreach-excel').addEventListener('click', async () => { const r=await callApi('open_excel'); if(!r.ok) toast(r.error,'error'); });
  $('#close-modal').addEventListener('click', () => $('#creator-modal').classList.add('hidden'));
  $('#creator-modal').addEventListener('click', event => { if(event.target.id==='creator-modal') $('#creator-modal').classList.add('hidden'); });
  $('#reset-search-state').addEventListener('click', resetSearchState);
  $('#setting-tiktok').addEventListener('change', async event => { state.settings.tiktok=event.target.value; await callApi('save_setting','default_tiktok_mode',state.settings.tiktok); });
  $('#setting-duplicates').addEventListener('change', async event => { state.settings.excludePrevious=event.target.checked; updateBrief(); await callApi('save_setting','default_exclude_previous',state.settings.excludePrevious); });
  $('#setting-animations').addEventListener('change', async event => { state.settings.animations=event.target.checked; document.body.classList.toggle('no-animations',!state.settings.animations); await callApi('save_setting','animations',state.settings.animations); });
  $('#minimize-btn').addEventListener('click', () => callApi('window_minimize'));
  $('#maximize-btn').addEventListener('click', () => callApi('window_toggle_maximize'));
  $('#close-btn').addEventListener('click', () => callApi('window_close'));
  $('#startup-retry')?.addEventListener('click', () => {
    $('#startup-retry').classList.add('hidden');
    $('#startup-status').textContent = 'RECONNECTING TO YOUR CREATOR DESK';
    beginNativeHandshake();
  });
}

function showStartupFailure(message) {
  const startup = $('#startup-screen');
  if (!startup) return;
  startup.classList.remove('done');
  startup.classList.add('startup-failed');
  const status = $('#startup-status');
  if (status) status.textContent = message || 'The native desktop bridge did not start.';
  const retry = $('#startup-retry');
  if (retry) retry.classList.remove('hidden');
  setSystemStatus('error');
}

function finishStartup() {
  const startup = $('#startup-screen');
  if (!startup) return;
  startup.classList.remove('startup-failed');
  startup.classList.add('done');
}

async function initialize() {
  if (state.initialized || state.initializing) return;
  state.initializing = true;
  try {
    if (!state.eventsBound) {
      bindEvents();
      state.eventsBound = true;
    }
    const data = await callApi('bootstrap');
    if (!data?.ok) throw new Error(data?.error || 'Initialization failed.');
    state.bootstrap = data;
    $('#version-label').textContent = data.version || '6.2.2';
    fillCounts(data.counts || {});
    const settings = data.settings || {};
    state.settings.animations = settings.animations !== false;
    state.settings.tiktok = settings.default_tiktok_mode || 'discovery';
    state.settings.excludePrevious = settings.default_exclude_previous !== false;
    $('#setting-animations').checked = state.settings.animations;
    $('#setting-tiktok').value = state.settings.tiktok;
    $('#setting-duplicates').checked = state.settings.excludePrevious;
    document.body.classList.toggle('no-animations', !state.settings.animations);
    const apiState = $('#api-key-state');
    apiState.classList.remove('configured', 'missing');
    apiState.classList.add(data.youtube_key_configured ? 'configured' : 'missing');
    apiState.querySelector('strong').textContent = data.youtube_key_configured ? 'API KEY CONFIGURED' : 'API KEY MISSING';
    apiState.querySelector('p').textContent = data.youtube_key_configured ? 'YouTube public-data access is ready.' : 'Add YOUTUBE_API_KEY to the private .env file.';
    if (data.active_job?.job_id) {
      state.currentJobId = data.active_job.job_id;
      setSystemStatus('running');
      resumeJob(data.active_job);
    } else {
      setSystemStatus('ready');
    }
    state.initialized = true;
    finishStartup();
    loadDashboard().catch(error => {
      toast(error.message || 'Dashboard data could not be loaded.', 'error');
      callApi('client_log', 'error', 'Dashboard load failed', String(error?.stack || error)).catch(() => {});
    });
  } catch (error) {
    state.initialized = false;
    const message = error?.message || String(error);
    showStartupFailure(message);
    if (nativeApiAvailable()) {
      callApi('client_log', 'error', 'Frontend initialization failed', String(error?.stack || error)).catch(() => {});
    }
  } finally {
    state.initializing = false;
  }
}

// Never leave the user on an endless splash: wait for the native bridge, then show an actionable recovery screen.
async function waitForNativeBridge(timeoutMs = 12000) {
  if (PREVIEW_MODE) {
    state.apiReady = false;
    await initialize();
    return true;
  }
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    if (nativeApiAvailable()) {
      state.apiReady = true;
      await initialize();
      return true;
    }
    await sleep(100);
  }
  showStartupFailure('The desktop connection did not become ready. Close the app, then run START_SHADETOOLS_DIAGNOSTIC.bat.');
  return false;
}

function beginNativeHandshake() {
  waitForNativeBridge().catch(error => showStartupFailure(error?.message || String(error)));
}

window.__shadeToolsNativeLoaded = beginNativeHandshake;
window.addEventListener('pywebviewready', beginNativeHandshake);
document.addEventListener('pywebviewready', beginNativeHandshake);
window.addEventListener('shadetools:native-loaded', beginNativeHandshake);
document.addEventListener('DOMContentLoaded', beginNativeHandshake, { once: true });

window.addEventListener('error', event => {
  if (!nativeApiAvailable()) return;
  callApi('client_log', 'error', event.message || 'Unhandled JavaScript error', `${event.filename || ''}:${event.lineno || 0}:${event.colno || 0}`).catch(() => {});
});
window.addEventListener('unhandledrejection', event => {
  if (!nativeApiAvailable()) return;
  const reason = event.reason?.stack || event.reason?.message || String(event.reason || 'Unhandled promise rejection');
  callApi('client_log', 'error', 'Unhandled promise rejection', reason).catch(() => {});
});

setTimeout(() => {
  if (!state.initialized && !state.initializing) beginNativeHandshake();
}, 500);
