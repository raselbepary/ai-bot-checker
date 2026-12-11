'use strict';
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
const DEFAULT_MODELS = ["openai/gpt-4o-mini","anthropic/claude-3.5-haiku","google/gemini-2.0-flash-001","deepseek/deepseek-chat","x-ai/grok-3-mini"];
const QUESTIONS = {
  numbers: "List every statistic or number shown on this page and what each one refers to.",
  summary: "Summarize what this page is about in 4-5 sentences, including any key figures.",
  company: "What does this company do, and what concrete facts (sizes, counts, values, locations) does the page state?",
  missing: "Is any information on this page missing, contradictory, or shown as a placeholder (for example 0 values)? List it."
};
const PAGES = {dashboard: 'Overview', tasks: 'Tasks', content: 'Content', reviews: 'Reviews', traffic: 'AI traffic', accuracy: 'AI accuracy', costs: 'Costs', prospects: 'Prospects', projects: 'Clients', reports: 'Reports', monitor: 'Monitoring', bots: 'Bot view', jsgap: 'JavaScript gap', scan: 'Site scan', schema: 'Structured data', ready: 'AI readiness', access: 'AI access', logs: 'Crawler visits', llms: 'llms.txt', compare: 'Competitor sites', ai: 'AI test', cite: 'AI citations', settings: 'Settings'};
let LAST = null;
let SETTINGS = {key_source: 'none', key_hint: '', models: [], storage_ok: false, auth: false};

function store(k, v){ try{ localStorage.setItem(k, v); }catch(e){} }
function load(k){ try{ return localStorage.getItem(k); }catch(e){ return null; } }

async function api(path, opts){
  const res = await fetch(path, opts);
  if (res.status === 401){ location.href = '/login'; throw new Error('Login required'); }
  return res.json();
}
const post = (path, body) => api(path, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});

/* ---------------------------------------------------------------- routing */
function currentPage(){
  const m = location.hash.match(/^#\/([a-z]+)/);
  return m && PAGES[m[1]] ? m[1] : 'projects';
}
function route(){
  const p = currentPage();
  Object.keys(PAGES).forEach(k => $('#page-' + k).classList.toggle('hidden', k !== p));
  $$('.nav nav a[data-page]').forEach(a => a.dataset.page === p ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  $('#checkbar').classList.toggle('hidden', ['dashboard', 'tasks', 'content', 'reviews', 'traffic', 'accuracy', 'costs', 'prospects', 'settings', 'scan', 'access', 'llms', 'cite', 'projects', 'logs', 'ready', 'jsgap', 'compare', 'reports', 'monitor'].includes(p));
  openNavGroupFor(p);
  $('#ctx').classList.toggle('hidden', ['projects', 'monitor', 'settings', 'costs', 'prospects'].includes(p));
  if (p === 'prospects') renderProspects();
  if (p === 'costs') renderCosts();
  if (p === 'accuracy') renderAccuracy();
  if (p === 'projects') renderPortfolio();
  const head = $('#page-' + p + ' .pagehead');
  if (head && head.nextElementSibling !== $('#checkbar')) head.after($('#checkbar'));
  if (p === 'reports') renderReportsPage();
  if (p === 'monitor') renderMonitorPage();
  if (p === 'dashboard') renderDashboard();
  if (p === 'tasks') renderTasks();
  if (p === 'content') renderContent();
  if (p === 'reviews') renderReviews();
  if (p === 'traffic') renderTraffic();
  document.title = `${PAGES[p]} – Clay Visibility Studio`;
}
window.addEventListener('hashchange', () => { route(); window.scrollTo(0, 0); });

/* ---------------------------------------------------------------- settings */
function currentModels(){
  if (SETTINGS.models && SETTINGS.models.length) return SETTINGS.models;
  const local = (load('abvc_models') || '').split('\n').map(s => s.trim()).filter(Boolean);
  return local.length ? local : DEFAULT_MODELS;
}
function keyStatusHtml(s){
  if (s.key_source === 'saved') return `<span class="chip ok">Saved key in use</span> ${esc(s.key_hint)}`;
  if (s.key_source === 'env') return `<span class="chip ok">Server key in use</span> ${esc(s.key_hint)} (from OPENROUTER_API_KEY)`;
  return '<span class="chip warn">No key saved</span>';
}
function applySettings(s){
  SETTINGS = s;
  $('#keyStatus').innerHTML = keyStatusHtml(s);
  $('#aiKeyStatus').innerHTML = keyStatusHtml(s) + (s.key_source === 'none' ? ' <a class="links" href="#/settings">Add one in Settings</a>' : '');
  $('#clearKey').classList.toggle('hidden', s.key_source !== 'saved');
  $('#saveKey').disabled = !s.storage_ok;
  $('#keyNote').textContent = s.storage_ok
    ? 'A saved key works from any browser after you sign in.'
    : 'Saving is unavailable because the server has no writable storage. You can still paste a key on the AI test page for one test.';
  $('#models').value = currentModels().join('\n');
  renderModelPicks();
  renderCiteModels();
  if (document.activeElement !== $('#agencyName')) $('#agencyName').value = s.agency_name || '';
  if (document.activeElement !== $('#agencyContact')) $('#agencyContact').value = s.agency_contact || '';
  const sm = s.smtp || {};
  [['#smtpHost', sm.host], ['#smtpPort', sm.port], ['#smtpUser', sm.user], ['#smtpFrom', sm.from]]
    .forEach(([sel, v]) => { if (document.activeElement !== $(sel)) $(sel).value = v || ''; });
  if (sm.security) $('#smtpSec').value = sm.security;
  $('#smtpPass').placeholder = sm.password_set ? 'Saved (leave empty to keep it)' : '';
  renderLogos(s);
  scanEstimate();
  renderMcp(s);
  renderGoogle(s);
  $('#psiKey').placeholder = s.psi_key_set ? 'Saved (enter a new key to replace it)' : 'PageSpeed API key';
  loadServerIp();
  const df = s.dataforseo || {};
  [['#dfsLogin', df.login], ['#dfsLoc', df.location === 'United States' ? '' : df.location], ['#helperModel', s.helper_model]]
    .forEach(([sel, v]) => { if (document.activeElement !== $(sel)) $(sel).value = v || ''; });
  $('#dfsPass').placeholder = df.password_set ? 'Saved (leave empty to keep it)' : '';
  if ($('#citeModels')) renderCiteModels();
}
function renderModelPicks(){
  $('#modelPick').innerHTML = currentModels().map((m, i) =>
    `<label><input type="checkbox" class="model-cb" value="${esc(m)}" checked> ${esc(m)}</label>`).join('');
}

$('#saveKey').onclick = async () => {
  const k = $('#key').value.trim();
  if (!k){ $('#keyNote').textContent = 'Paste a key first, then save it.'; return; }
  $('#saveKey').disabled = true;
  try{
    const s = await post('/api/settings', {openrouter_key: k});
    if (s.error) throw new Error(s.error);
    $('#key').value = ''; applySettings(s); $('#keyNote').textContent = 'Key saved.';
  }catch(e){ $('#keyNote').textContent = 'Could not save the key: ' + e.message; $('#saveKey').disabled = false; }
};
$('#clearKey').onclick = async () => {
  if (!confirm('Remove the saved OpenRouter key from the server?')) return;
  try{
    const s = await post('/api/settings', {clear_key: true});
    if (s.error) throw new Error(s.error);
    applySettings(s); $('#keyNote').textContent = 'Saved key removed.';
  }catch(e){ $('#keyNote').textContent = 'Could not remove the key: ' + e.message; }
};
$('#saveModels').onclick = async () => {
  const models = $('#models').value.split('\n').map(s => s.trim()).filter(Boolean);
  if (!models.length){ $('#modelNote').textContent = 'Add at least one model ID.'; return; }
  store('abvc_models', models.join('\n'));
  if (!SETTINGS.storage_ok){
    applySettings({...SETTINGS, models: []});
    $('#modelNote').textContent = 'Saved in this browser only, because the server has no writable storage.';
    return;
  }
  try{
    const s = await post('/api/settings', {models, helper_model: $('#helperModel').value.trim()});
    if (s.error) throw new Error(s.error);
    applySettings(s); $('#modelNote').textContent = 'Models saved.';
  }catch(e){ $('#modelNote').textContent = 'Could not save models: ' + e.message; }
};
$('#loadModels').onclick = async () => {
  $('#loadModels').disabled = true; $('#modelNote').textContent = 'Loading model list…';
  try{
    const d = await api('/api/models');
    if (d.error) throw new Error(d.error);
    $('#modelList').innerHTML = d.models.map(m => `<option value="${esc(m)}">`).join('');
    $('#modelNote').textContent = `${d.models.length} models loaded. Type in the search box to find one, then click Add.`;
  }catch(e){ $('#modelNote').textContent = 'Could not load models: ' + e.message; }
  finally{ $('#loadModels').disabled = false; }
};
$('#addModel').onclick = () => {
  const m = $('#modelSearch').value.trim(); if (!m) return;
  const list = $('#models').value.split('\n').map(s => s.trim()).filter(Boolean);
  if (!list.includes(m)) list.push(m);
  $('#models').value = list.join('\n'); $('#modelSearch').value = '';
  $('#modelNote').textContent = 'Added. Click Save models to keep the change.';
};

/* ---------------------------------------------------------------- check */
function updateBotSummary(){
  const n = $$('.bot-cb:checked').length;
  $('#botSummary').textContent = `Bots to test: ${n} selected, plus a normal browser for comparison`;
}
$('#selAll').onclick = () => { $$('.bot-cb').forEach(c => c.checked = true); updateBotSummary(); };
$('#selNone').onclick = () => { $$('.bot-cb').forEach(c => c.checked = false); updateBotSummary(); };
$('#url').addEventListener('keydown', e => { if (e.key === 'Enter') runCheck(); });
$('#checkBtn').onclick = runCheck;

async function runCheck(){
  const url = $('#url').value.trim();
  if (!url){ $('#checkStatus').textContent = 'Enter a URL to check.'; return; }
  store('abvc_url', url);
  const bots = $$('.bot-cb:checked').map(c => c.value);
  $('#checkBtn').disabled = true;
  $('#checkStatus').textContent = `Fetching as ${bots.length + 1} user agents…`;
  try{
    const data = await post('/api/check', {url, bots});
    if (data.error){ $('#checkStatus').textContent = data.error; return; }
    LAST = data;
    try{ sessionStorage.setItem('abvc_last', JSON.stringify(data)); }catch(e){}
    $('#answers').innerHTML = ''; $('#askStatus').textContent = '';
    renderAll();
  }catch(e){
    $('#checkStatus').textContent = 'Check failed: ' + e.message;
  }finally{ $('#checkBtn').disabled = false; }
}

function renderAll(){
  if (!LAST) return;
  $$('[data-empty]').forEach(el => el.classList.add('hidden'));
  $$('[data-full]').forEach(el => el.classList.remove('hidden'));
  $('#checkStatus').textContent = `Showing ${LAST.url}, checked ${LAST.checked_at}.`;
  renderBots();
  setupSchema();
  setupAI();
}

/* ---------------------------------------------------------------- bot view */
function norm(v){ return String(v ?? '').replace(/[,\s]/g, ''); }
function counterInfo(r){
  if (!r.counters || !r.counters.length) return {html: '<span class="chip na">none</span>', bad: 0};
  let bad = 0;
  const html = r.counters.map(c => {
    const wrong = c.to !== null && c.to !== undefined && norm(c.shown) !== norm(c.to);
    if (wrong) bad++;
    return wrong ? `<span class="start" title="Shows ${esc(c.shown)}, final value is ${esc(c.to)}">${esc(c.shown || '∅')}</span>` : esc(c.shown);
  }).join(', ');
  return {html, bad};
}
function statusChip(r){
  if (r.error) return `<span class="chip bad">Error</span>`;
  if (r.challenge) return `<span class="chip bad">${r.status} challenge</span>`;
  if (r.status >= 200 && r.status < 300) return `<span class="chip ok">${r.status}</span>`;
  if (r.status >= 300 && r.status < 400) return `<span class="chip warn">${r.status}</span>`;
  return `<span class="chip bad">${r.status ?? '?'}</span>`;
}
function robotsChip(r){
  if (r.robots_allowed === null || r.robots_allowed === undefined) return '<span class="chip na">n/a</span>';
  return r.robots_allowed ? '<span class="chip ok">Allowed</span>' : '<span class="chip bad">Blocked</span>';
}
function schemaChip(r, base){
  const s = r.structured;
  if (!s) return '<span class="chip na">–</span>';
  if (!s.items.length) return '<a href="#/schema" class="chip bad" style="text-decoration:none">none</a>';
  let h = `<a href="#/schema" class="chip ${s.counts.error ? 'warn' : 'ok'}" style="text-decoration:none">${plural(s.items.length, 'item')}</a>`;
  if (base && base.structured && r.id !== 'browser' && s.types.join() !== base.structured.types.join())
    h += ' <span class="chip bad">differs from browser</span>';
  return h;
}

function renderBots(){
  const data = LAST;
  const rb = data.robots;
  $('#robotsLine').innerHTML = rb.status === 200
    ? `robots.txt found at <a href="${esc(rb.url)}" target="_blank" rel="noopener">${esc(rb.url)}</a>.`
    : rb.refused ? esc(rb.note) : `robots.txt returned ${esc(rb.status ?? rb.error)}; treated as allowing all bots.`;
  const base = data.results.find(r => r.id === 'browser');
  const rows = data.results.map(r => {
    const ci = counterInfo(r);
    let diff = '';
    if (base && base.words && r.id !== 'browser'){
      const pct = Math.round((r.words - base.words) / base.words * 100);
      diff = pct === 0 ? '<span class="chip ok">same</span>' : `<span class="chip ${Math.abs(pct) > 10 ? 'bad' : 'warn'}">${pct > 0 ? '+' : ''}${pct}%</span>`;
    }
    return `<tr>
      <td><strong>${esc(r.label)}</strong></td>
      <td>${statusChip(r)}</td>
      <td>${robotsChip(r)}</td>
      <td class="num">${r.ms ?? '–'} ms</td>
      <td class="num">${(r.bytes/1024).toFixed(0)} KB</td>
      <td class="num">${r.words.toLocaleString()}</td>
      <td>${diff}</td>
      <td class="counters">${ci.html}${ci.bad ? ` <span class="chip bad">${ci.bad} not final</span>` : ''}</td>
      <td>${schemaChip(r, base)}</td>
    </tr>`;
  }).join('');
  $('#summary').innerHTML = `<thead><tr><th>Bot</th><th>HTTP</th><th>robots.txt</th><th>Time</th><th>Size</th><th>Words</th><th>vs browser</th><th>Animated counters</th><th>Schema</th></tr></thead><tbody>${rows}</tbody>`;

  $('#details').innerHTML = data.results.map(r => {
    const heads = r.headings.length
      ? `<ul class="heads">${r.headings.map(h => `<li><span>${h.level}</span>${esc(h.text)}</li>`).join('')}</ul>`
      : '<div class="note">No H1–H3 headings found.</div>';
    const counters = r.counters.length
      ? `<div class="tablewrap"><table><thead><tr><th>Shown in HTML</th><th>Final (data-to-value)</th><th>Start (data-from-value)</th></tr></thead><tbody>${
          r.counters.map(c => `<tr><td>${esc(c.shown)}</td><td>${esc(c.to)}</td><td>${esc(c.from)}</td></tr>`).join('')}</tbody></table></div>`
      : '<div class="note">No animated counters detected.</div>';
    return `<details class="bot">
      <summary>${esc(r.label)} ${statusChip(r)} <span class="note" style="margin:0;font-weight:400">${r.words.toLocaleString()} words</span></summary>
      <div class="dbody">
        ${r.error ? `<p class="chip bad">${esc(r.error)}</p>` : ''}
        <dl class="kv">
          <dt>User agent</dt><dd>${esc(r.ua)}</dd>
          <dt>Final URL</dt><dd>${esc(r.final_url)}</dd>
          <dt>Title</dt><dd>${esc(r.title) || '<span class="chip bad">missing</span>'}</dd>
          <dt>Meta description</dt><dd>${esc(r.meta.description) || '<span class="chip warn">missing</span>'}</dd>
          <dt>Meta robots</dt><dd>${esc(r.meta.robots) || '–'}</dd>
          <dt>X-Robots-Tag</dt><dd>${esc(r.x_robots_tag) || '–'}</dd>
          <dt>Canonical</dt><dd>${esc(r.canonical) || '–'}</dd>
          <dt>Links / images</dt><dd>${r.links} links, ${r.images} images (${r.images_no_alt} without alt)</dd>
          <dt>Server / cache</dt><dd>${esc(r.server) || '–'}${r.cf_cache ? ' / Cloudflare ' + esc(r.cf_cache) : ''}</dd>
          ${r.insecure_ssl ? '<dt>SSL</dt><dd><span class="chip warn">Certificate could not be verified</span></dd>' : ''}
        </dl>
        <div class="subhead">Headings</div>${heads}
        <div class="subhead">Animated counters</div>${counters}
        <div class="subhead">Text this bot can read <a class="links" style="font-weight:400" data-copy="${esc(r.id)}">Copy text</a></div>
        <pre class="text">${esc(r.text) || '(no readable text)'}</pre>
      </div></details>`;
  }).join('');
  $$('[data-copy]').forEach(a => a.onclick = (e) => {
    e.preventDefault();
    const r = LAST.results.find(x => x.id === a.dataset.copy);
    navigator.clipboard.writeText(r.text).then(() => { a.textContent = 'Copied'; setTimeout(() => a.textContent = 'Copy text', 1500); });
  });
}

/* ---------------------------------------------------------------- structured data */
const LEVEL = {error: ['bad', 'Error'], warning: ['warn', 'Warning'], suggestion: ['na', 'Suggestion']};
function setupSchema(){
  const ss = $('#schemaBot'); const prev = ss.value;
  ss.innerHTML = LAST.results.map(r => `<option value="${r.id}">${esc(r.label)}</option>`).join('');
  ss.value = LAST.results.some(r => r.id === prev) ? prev : (LAST.results.some(r => r.id === 'gptbot') ? 'gptbot' : 'browser');
  renderSchema();
}
function renderSchema(){
  if (!LAST) return;
  const r = LAST.results.find(x => x.id === $('#schemaBot').value) || LAST.results[0];
  const s = r && r.structured;
  if (!s){ $('#schemaBody').innerHTML = '<div class="note" style="margin:0">This bot received no page content, so there is nothing to check.</div>'; return; }
  const c = s.counts;
  let h = `<div class="chips">
    <span class="chip ${s.items.length ? 'ok' : 'bad'}">${plural(s.items.length, 'item')} in ${plural(s.blocks, 'JSON-LD block')}</span>
    <span class="chip ${c.error ? 'bad' : 'ok'}">${plural(c.error, 'error')}</span>
    <span class="chip ${c.warning ? 'warn' : 'ok'}">${plural(c.warning, 'warning')}</span>
    <span class="chip na">${plural(c.suggestion, 'suggestion')}</span></div>`;
  if (s.types.length) h += `<div class="note" style="margin:0 0 6px">Types: ${s.types.map(esc).join(', ')}</div>`;
  if (s.microdata_types.length) h += `<div class="note" style="margin:0 0 6px">Microdata also found (listed only, not checked): ${s.microdata_types.map(esc).join(', ')}</div>`;
  if (s.error) h += `<p class="chip bad">Check failed: ${esc(s.error)}</p>`;
  if (s.facts.length){
    h += `<div class="subhead">What AI tools can read from your structured data</div><dl class="kv">${
      s.facts.map(f => `<dt>${esc(f.label)}</dt><dd>${esc(f.value)} <span class="note" style="margin:0">${esc(f.source)}</span></dd>`).join('')}</dl>`;
  }
  if (s.issues.length){
    h += `<div class="subhead">Findings</div><ul class="issues">${s.issues.map(i =>
      `<li><span class="chip ${LEVEL[i.level][0]}">${LEVEL[i.level][1]}</span><span>${esc(i.msg)}<span class="where">${esc(i.where)}</span></span></li>`).join('')}</ul>`;
  } else {
    h += '<div class="note">No problems found.</div>';
  }
  if (s.items.length){
    h += `<div class="subhead">Items</div><div class="tablewrap"><table><thead><tr><th>Type</th><th>Key properties present</th><th>Missing required</th><th>Could add</th></tr></thead><tbody>${
      s.items.map(it => `<tr><td><strong>${esc(it.types.join(' / '))}</strong> <span class="note" style="margin:0">${esc(it.id)}</span></td>
        <td>${it.present.length ? esc(it.present.join(', ')) : (it.family ? '–' : `<span class="note" style="margin:0">${it.props} properties (type not checked in detail)</span>`)}</td>
        <td>${it.missing_required.length ? `<span class="chip bad">${esc(it.missing_required.join(', '))}</span>` : '–'}</td>
        <td>${it.missing_recommended.length ? esc(it.missing_recommended.join(', ')) : '–'}</td></tr>`).join('')}</tbody></table></div>`;
  }
  if (s.suggested){
    h += `<div class="subhead">Suggested starting point <a class="links" style="font-weight:400" id="copySuggested">Copy</a></div>
      <div class="note" style="margin:0 0 4px">An Organization item built from this page. Replace the REPLACE values, and for a local service company use a LocalBusiness type such as HVACBusiness with a full address. Add it site-wide, for example in your SEO plugin's schema settings.</div>
      <pre class="text" id="suggestedJson">${esc(s.suggested)}</pre>`;
  }
  if (s.jsonld.length){
    h += `<details class="bot"><summary>Raw JSON-LD</summary><div class="dbody"><pre class="text">${esc(JSON.stringify(s.jsonld, null, 2))}</pre></div></details>`;
  }
  $('#schemaBody').innerHTML = h;
  const cp = $('#copySuggested');
  if (cp) cp.onclick = () => navigator.clipboard.writeText(s.suggested).then(() => { cp.textContent = 'Copied'; setTimeout(() => cp.textContent = 'Copy', 1500); });
}
$('#schemaBot').onchange = renderSchema;

/* ---------------------------------------------------------------- AI test */
function setupAI(){
  const sel = $('#viewBot'); const prev = sel.value;
  sel.innerHTML = LAST.results.filter(r => r.text).map(r => `<option value="${r.id}">${esc(r.label)} (${r.words.toLocaleString()} words)</option>`).join('');
  sel.value = LAST.results.some(r => r.id === prev && r.text) ? prev : (LAST.results.find(r => r.id === 'gptbot' && r.text) ? 'gptbot' : sel.options[0]?.value);
}
document.querySelectorAll('[data-q]').forEach(a => a.onclick = () => $('#question').value = QUESTIONS[a.dataset.q]);

function aiMode(){ return ($$('input[name=aimode]').find(r => r.checked) || {}).value || 'text'; }
function applyMode(){
  const m = aiMode();
  $('#textOpts').classList.toggle('hidden', m !== 'text');
  $('#fetchOpts').classList.toggle('hidden', m !== 'fetch');
  store('abvc_aimode', m);
}
$$('input[name=aimode]').forEach(r => r.onchange = applyMode);
$('#engine').onchange = () => store('abvc_engine', $('#engine').value);

$('#askBtn').onclick = async () => {
  if (!LAST){ $('#askStatus').textContent = 'Check a page first.'; return; }
  const key = $('#onceKey').value.trim();
  if (!key && SETTINGS.key_source === 'none'){ $('#askStatus').innerHTML = 'Add an OpenRouter key first, in <a class="links" href="#/settings">Settings</a>.'; return; }
  const models = $$('.model-cb:checked').map(c => c.value);
  if (!models.length){ $('#askStatus').textContent = 'Pick at least one model.'; return; }
  const mode = aiMode();
  const engine = $('#engine').value;
  const question = $('#question').value.trim() || QUESTIONS.numbers;
  let payload;
  if (mode === 'fetch'){
    payload = {key, url: LAST.url, question, mode: 'fetch', engine};
  } else {
    const view = LAST.results.find(r => r.id === $('#viewBot').value);
    if (!view){ $('#askStatus').textContent = 'Pick a bot view that has readable text.'; return; }
    let text = view.text;
    if ($('#incSchema').checked && view.structured && view.structured.jsonld.length)
      text += '\n\nSTRUCTURED DATA (JSON-LD) IN THE PAGE:\n' + JSON.stringify(view.structured.jsonld).slice(0, 15000);
    payload = {key, bot: view.label, url: LAST.url, text, question, mode: 'text'};
  }
  $('#askBtn').disabled = true;
  let done = 0;
  $('#askStatus').textContent = mode === 'fetch'
    ? `Asking ${plural(models.length, 'model')} to fetch the page with the ${engine} engine…`
    : `Asking ${plural(models.length, 'model')} using the ${payload.bot} view…`;
  $('#answers').innerHTML = models.map((m, i) =>
    `<div class="answer" id="ans${i}"><h3>${esc(m)}</h3><div class="meta">Waiting for answer…</div><div class="body"></div></div>`).join('');
  await Promise.all(models.map(async (model, i) => {
    const card = $('#ans' + i);
    try{
      const r = await post('/api/ask', {...payload, model});
      if (r.error){ card.classList.add('err'); card.querySelector('.meta').textContent = 'Failed'; card.querySelector('.body').textContent = r.error; }
      else{
        const tok = r.usage && r.usage.total_tokens ? `, ${r.usage.total_tokens.toLocaleString()} tokens` : '';
        let fetchInfo = '';
        let fetchCount = 0;
        if (r.mode === 'fetch'){
          const stu = Object.assign({}, (r.usage && r.usage.server_tool_use) || {}, (r.usage && r.usage.server_tool_use_details) || {});
          fetchCount = Object.entries(stu).filter(([k]) => k.includes('fetch')).reduce((a, [, v]) => a + (Number(v) || 0), 0);
          fetchInfo = `, ${r.engine} engine, ${fetchCount ? `${fetchCount} page ${fetchCount === 1 ? 'fetch' : 'fetches'} recorded by OpenRouter` : 'no fetch recorded'}`;
        }
        card.querySelector('.meta').textContent = `${(r.ms/1000).toFixed(1)} s${tok}${r.truncated ? ', page text truncated' : ''}${fetchInfo}`;
        card.querySelector('.body').textContent = r.answer;
        if (r.mode === 'fetch' && !fetchCount)
          card.insertAdjacentHTML('beforeend', '<div class="warnline">OpenRouter recorded no page fetch for this answer, so the model may have answered without reading your page.</div>');
      }
    }catch(e){ card.classList.add('err'); card.querySelector('.meta').textContent = 'Failed'; card.querySelector('.body').textContent = e.message; }
    done++; $('#askStatus').textContent = `${done} of ${models.length} answered.`;
  }));
  $('#askBtn').disabled = false;
};

/* ---------------------------------------------------------------- site scan */
const ISSUE_LABELS = {fetch: 'Fetch failed', blocked: 'Bot challenge page', http: 'HTTP error', robots: 'Blocked by robots.txt',
  counters: 'Counters at starting value', noindex: 'Noindex', thin: 'Little readable text', title: 'No title',
  description: 'No meta description', schema: 'No structured data', schema_errors: 'Structured data errors', redirect: 'Redirects'};
const LEVEL_CHIP = {error: 'bad', warning: 'warn', info: 'na', ok: 'ok'};
let SCAN = null, scanTimer = null, scanLevel = 'all', scanCode = '';

$('#scanBtn').onclick = startScan;
$('#scanUrl').addEventListener('keydown', e => { if (e.key === 'Enter') startScan(); });
$('#scanBot').onchange = () => store('abvc_scan_bot', $('#scanBot').value);
$('#stopBtn').onclick = async () => {
  if (!SCAN) return;
  try{ await post('/api/scan/stop', {id: SCAN.id}); }catch(e){}
  $('#scanStatus').textContent = 'Stopping after the pages in progress…';
};
$('#scanHistory').onchange = () => { const id = $('#scanHistory').value; if (id) pollScan(id); };
$('#scanFilter').oninput = renderScanTable;
$$('#scanLevels button').forEach(b => b.onclick = () => {
  scanLevel = b.dataset.level;
  $$('#scanLevels button').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
  renderScanTable();
});
$('#scanCsv').onclick = downloadCsv;

async function startScan(){
  const url = $('#scanUrl').value.trim();
  if (!url){ $('#scanStatus').textContent = 'Enter a site or sitemap URL.'; return; }
  const limit = Math.round(Number($('#scanLimit').value));
  if (!(limit >= 1 && limit <= scanMax())){ $('#scanStatus').textContent = `Choose between 1 and ${scanMax().toLocaleString()} pages.`; return; }
  store('abvc_scan_url', url);
  $('#scanBtn').disabled = true;
  $('#scanStatus').textContent = 'Starting…';
  try{
    const d = await post('/api/scan/start', {url, bot: $('#scanBot').value, limit});
    if (d.error){ $('#scanStatus').textContent = d.error; $('#scanBtn').disabled = false; return; }
    scanLevel = 'all'; scanCode = ''; $('#scanFilter').value = '';
    $$('#scanLevels button').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.level === 'all')));
    pollScan(d.id);
  }catch(e){ $('#scanStatus').textContent = 'Could not start the scan: ' + e.message; $('#scanBtn').disabled = false; }
}

async function pollScan(id){
  clearTimeout(scanTimer);
  const gen = SCAN_GEN;
  try{
    const have = SCAN && SCAN.id === id && SCAN.status === 'running' ? SCAN.results.length : 0;
    const d = await api('/api/scan/status?id=' + encodeURIComponent(id) + (have ? '&since=' + have : ''));
    if (gen !== SCAN_GEN) return;
    if (d.error){ $('#scanStatus').textContent = d.error; $('#scanBtn').disabled = false; return; }
    if (d.results_from){
      if (!SCAN || SCAN.id !== id || d.results_from !== SCAN.results.length){ scanTimer = setTimeout(() => { SCAN = null; pollScan(id); }, 200); return; }
      d.results = SCAN.results.concat(d.results);
      delete d.results_from;
    }
    SCAN = d; store('abvc_scan', id);
    renderScan();
    if (d.status === 'running') scanTimer = setTimeout(() => pollScan(id), d.total > 1000 ? 5000 : d.total > 300 ? 3000 : 1500);
    else loadScanHistory();
  }catch(e){
    $('#scanStatus').textContent = 'Lost contact with the scan, retrying… (' + e.message + ')';
    scanTimer = setTimeout(() => pollScan(id), 4000);
  }
}

function renderScan(){
  const d = SCAN;
  const running = d.status === 'running';
  $('#scanBtn').disabled = running;
  $('#stopBtn').classList.toggle('hidden', !running);
  $('#scanProgress').classList.toggle('hidden', !running);
  $('#scanBar').style.width = d.total ? `${Math.round(d.done / d.total * 100)}%` : '6%';
  const src = d.source === 'links' ? 'links on the start page (no sitemap found)' : 'the sitemap';
  const limited = d.found > d.total ? ` The sitemap lists ${d.found} pages; this scan covers the first ${d.total}.` : '';
  let msg;
  if (d.status === 'failed') msg = `Scan failed: ${d.error}`;
  else if (running && d.phase === 'discovering') msg = `Reading the sitemap for ${d.url}…`;
  else if (running) msg = `Checking as ${d.bot_label}: ${d.done} of ${d.total} pages from ${src}.${limited}`;
  else msg = `${d.status === 'stopped' ? 'Stopped' : 'Finished'}: ${d.done} of ${d.total} pages from ${src}, checked as ${d.bot_label} on ${d.started_at}.${limited}`;
  $('#scanStatus').textContent = msg;
  if (!$('#scanUrl').value) $('#scanUrl').value = d.url;
  $('#scanResults').classList.toggle('hidden', !d.results.length);
  if (!d.results.length) return;

  const by = {error: 0, warning: 0, ok: 0};
  d.results.forEach(r => { by[r.level] = (by[r.level] || 0) + 1; });
  $('#scanSummary').innerHTML = `<span class="chip ${by.error ? 'bad' : 'ok'}">${plural(by.error, 'page')} with errors</span>
    <span class="chip ${by.warning ? 'warn' : 'ok'}">${plural(by.warning, 'page')} with warnings</span>
    <span class="chip ok">${plural(by.ok, 'page')} OK</span>`;
  const codes = {};
  d.results.forEach(r => r.issues.forEach(i => { codes[i.code] = codes[i.code] || {n: 0, level: i.level}; codes[i.code].n++; }));
  const order = {error: 0, warning: 1, info: 2};
  const entries = Object.entries(codes).sort((a, b) => order[a[1].level] - order[b[1].level] || b[1].n - a[1].n);
  $('#scanIssueTotals').innerHTML = entries.length
    ? entries.map(([code, v]) => `<button class="chip ${LEVEL_CHIP[v.level]}${scanCode === code ? ' active' : ''}" data-code="${esc(code)}">${esc(ISSUE_LABELS[code] || code)}: ${v.n}</button>`).join('')
    : '<span class="note" style="margin:0">No issues found.</span>';
  $$('#scanIssueTotals [data-code]').forEach(b => b.onclick = () => { scanCode = scanCode === b.dataset.code ? '' : b.dataset.code; renderScan(); });
  renderScanTable();
}

function scanRows(){
  const q = $('#scanFilter').value.trim().toLowerCase();
  const rank = {error: 0, warning: 1, ok: 2};
  return (SCAN ? SCAN.results : []).filter(r =>
      (scanLevel === 'all' || r.level === scanLevel) &&
      (!scanCode || r.issues.some(i => i.code === scanCode)) &&
      (!q || r.url.toLowerCase().includes(q) || (r.title || '').toLowerCase().includes(q)))
    .sort((a, b) => rank[a.level] - rank[b.level] || a.url.localeCompare(b.url));
}
function pathOf(u){ try{ const x = new URL(u); return (x.pathname + x.search) || '/'; }catch(e){ return u; } }

function renderScanTable(){
  if (!SCAN) return;
  const rows = scanRows();
  $('#scanCount').textContent = `Showing ${rows.length} of ${plural(SCAN.results.length, 'page')}${scanCode ? `, only "${ISSUE_LABELS[scanCode] || scanCode}"` : ''}.`;
  if (!rows.length){ $('#scanTable').innerHTML = '<tbody><tr><td class="note">No pages match these filters.</td></tr></tbody>'; return; }
  $('#scanTable').innerHTML = `<thead><tr><th>Page</th><th>HTTP</th><th>Words</th><th>Counters</th><th>Schema</th><th>Issues</th><th></th></tr></thead><tbody>${
    rows.map(r => `<tr>
      <td class="pagecell"><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(pathOf(r.url))}</a><span>${esc(r.title)}</span></td>
      <td>${r.status ? `<span class="chip ${r.status < 300 ? 'ok' : r.status < 400 ? 'warn' : 'bad'}">${r.status}</span>` : '<span class="chip bad">–</span>'}</td>
      <td class="num">${(r.words || 0).toLocaleString()}</td>
      <td>${!r.counters ? '–' : r.counters_bad ? `<span class="chip bad">${r.counters_bad} of ${r.counters} at start</span>` : `<span class="chip ok">${r.counters} OK</span>`}</td>
      <td>${r.schema_items ? `<span class="chip ${r.schema_errors ? 'warn' : 'ok'}">${plural(r.schema_items, 'item')}</span>` : (r.status && r.status < 400 ? '<span class="chip bad">none</span>' : '–')}</td>
      <td>${r.issues.length ? r.issues.map(i => `<span class="issue"><span class="dot ${LEVEL_CHIP[i.level]}"></span><span>${esc(i.msg)}</span></span>`).join('') : '<span class="chip ok">OK</span>'}</td>
      <td><a class="links" data-inspect="${esc(r.url)}">Inspect</a></td>
    </tr>`).join('')}</tbody>`;
  $$('[data-inspect]').forEach(a => a.onclick = () => { $('#url').value = a.dataset.inspect; location.hash = '#/bots'; runCheck(); });
}

function downloadCsv(){
  if (!SCAN) return;
  const cols = ['url', 'final_url', 'status', 'words', 'counters', 'counters_at_start', 'schema_items', 'schema_errors', 'level', 'issues'];
  const q = v => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const lines = [cols.join(',')].concat(scanRows().map(r => [r.url, r.final_url, r.status, r.words, r.counters, r.counters_bad,
    r.schema_items, r.schema_errors, r.level, r.issues.map(i => i.msg).join('; ')].map(q).join(',')));
  const blob = new Blob(['\ufeff' + lines.join('\r\n')], {type: 'text/csv;charset=utf-8'});
  let host = 'site'; try{ host = new URL(SCAN.url).hostname; }catch(e){}
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `scan-${host}-${(SCAN.started_at || '').slice(0, 10)}.csv`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

async function loadScanHistory(){
  try{
    const d = await api('/api/scan/list');
    const cur = SCAN ? SCAN.id : '';
    const items = (d.scans || []).filter(s => belongsToProject(s.url));
    $('#scanHistory').innerHTML = (items.length ? '<option value="">Choose a scan…</option>' : '<option value="">None yet</option>') + items.map(s => {
      let host = s.url; try{ host = new URL(s.url).hostname; }catch(e){}
      return `<option value="${esc(s.id)}" ${s.id === cur ? 'selected' : ''}>${esc(host)}, ${esc((s.started_at || '').slice(0, 16))}, ${s.done} of ${s.total} pages${s.status === 'running' ? ' (running)' : ''}</option>`;
    }).join('');
  }catch(e){}
}

/* ---------------------------------------------------------------- AI access */
let ACCESS = null;
const VERDICT = {allowed: ['ok', 'Allowed'], blocked_robots: ['bad', 'Blocked by robots.txt'], blocked_server: ['bad', 'Blocked by server'], unverified: ['warn', "Couldn't test"]};
$('#accessBtn').onclick = runAccess;
$('#accessUrl').addEventListener('keydown', e => { if (e.key === 'Enter') runAccess(); });
$('#copyRobots').onclick = () => navigator.clipboard.writeText($('#robotsOut').textContent).then(() => {
  $('#copyRobots').textContent = 'Copied'; setTimeout(() => $('#copyRobots').textContent = 'Copy', 1500); });

async function runAccess(){
  const url = $('#accessUrl').value.trim();
  if (!url){ $('#accessStatus').textContent = 'Enter a page or site URL.'; return; }
  store('abvc_access_url', url);
  $('#accessBtn').disabled = true;
  $('#accessStatus').textContent = 'Reading robots.txt and testing each crawler…';
  try{
    const d = await post('/api/access', {url});
    if (d.error){ $('#accessStatus').textContent = d.error; return; }
    ACCESS = d; renderAccess();
    $('#accessStatus').textContent = `Checked ${d.url} at ${d.checked_at}.`;
  }catch(e){ $('#accessStatus').textContent = 'Check failed: ' + e.message; }
  finally{ $('#accessBtn').disabled = false; }
}
function liveChip(l){
  if (l.error) return `<span class="chip bad" title="${esc(l.error)}">Failed</span>`;
  if (l.challenge) return `<span class="chip bad">${l.status} challenge</span>`;
  return `<span class="chip ${l.status < 300 ? 'ok' : l.status < 400 ? 'warn' : 'bad'}">${l.status}</span>`;
}
function renderAccess(){
  const d = ACCESS;
  $('#accessResults').classList.remove('hidden');
  const n = k => d.agents.filter(a => a.verdict === k).length;
  $('#accessSummary').innerHTML = `<span class="chip ${n('allowed') ? 'ok' : 'na'}">${n('allowed')} allowed</span>
    <span class="chip ${n('blocked_robots') ? 'bad' : 'ok'}">${n('blocked_robots')} blocked by robots.txt</span>
    <span class="chip ${n('blocked_server') ? 'bad' : 'ok'}">${n('blocked_server')} blocked by the server</span>${n('unverified') ? `
    <span class="chip warn">${n('unverified')} couldn't be tested</span>` : ''}`;
  const notes = [];
  notes.push(d.robots.status === 200
    ? `robots.txt found at <a href="${esc(d.robots.url)}" target="_blank" rel="noopener">${esc(d.robots.url)}</a>.`
    : d.robots.refused ? esc(d.robots.note) : `No robots.txt (${esc(d.robots.status ?? d.robots.error)}), so robots rules allow every crawler.`);
  if (d.robots.status === 200 && d.robots.note) notes.push(esc(d.robots.note));
  if (d.shielded)
    notes.push(`<strong>${esc(d.firewall || "The site's firewall")} blocks our test server</strong>, even a normal browser request, so the live tests can't show what real AI crawlers receive. Real crawlers such as Googlebot and GPTBot are recognised by their IP addresses and may well get through. The robots.txt column is reliable; to confirm the rest, check the firewall's bot settings${d.firewall === 'Cloudflare' ? ' (Cloudflare: AI Crawl Control, and Security → Bots)' : ''}. To let this tool test the site, ask the owner to allow our server's IP address${d.server_ip ? ' <strong>' + esc(d.server_ip) + '</strong>' : ''} (Settings shows the steps).`);
  else if (d.browser_error || (d.browser_status || 0) >= 400)
    notes.push(`A normal browser request also failed (${esc(d.browser_error || 'HTTP ' + d.browser_status)}), so a block may not be specific to AI crawlers.`);
  if (d.page_robots) notes.push(`This page's robots instructions: ${esc(d.page_robots)}.`);
  $('#accessNotes').innerHTML = notes.join(' ');
  $('#accessTable').innerHTML = `<thead><tr><th>Crawler</th><th>Used for</th><th>robots.txt</th><th>Live test</th><th>Result</th><th>Your choice</th></tr></thead><tbody>${
    d.agents.map(a => `<tr>
      <td><strong>${esc(a.token)}</strong><span class="sub">${esc(a.company)}</span></td>
      <td>${esc(a.purpose)}</td>
      <td>${a.robots_allowed === false ? '<span class="chip bad">Disallowed</span>' : a.robots_allowed ? '<span class="chip ok">Allowed</span>' : '<span class="chip na">–</span>'}</td>
      <td>${a.live ? liveChip(a.live) : '<span class="note" style="margin:0">rule only</span>'}</td>
      <td><span class="chip ${VERDICT[a.verdict][0]}">${VERDICT[a.verdict][1]}</span></td>
      <td><select class="acc-choice" data-token="${esc(a.token)}" aria-label="Rule for ${esc(a.token)}">
        <option value="allow" ${a.robots_allowed === false ? '' : 'selected'}>Allow</option>
        <option value="block" ${a.robots_allowed === false ? 'selected' : ''}>Block</option></select></td>
    </tr>`).join('')}</tbody>`;
  $$('.acc-choice').forEach(s => s.onchange = renderRobots);
  $('#robotsCurrent').textContent = d.robots.status === 200 ? (d.robots.text || '(empty file)')
    : d.robots.refused ? '(the site refused to show its robots.txt to our checker; open it in your browser and copy your existing rules before replacing the file)' : '(no robots.txt file)';
  renderRobots();
}

const GEN_MARK = '# AI crawlers: generated by Clay Visibility Studio';
function buildRobots(){
  const text = ACCESS.robots.status === 200 ? (ACCESS.robots.text || '') : '';
  const choices = $$('.acc-choice').map(s => ({token: s.dataset.token, block: s.value === 'block'}));
  const ai = new Set(choices.map(c => c.token.toLowerCase()));
  const pre = [], groups = [], sitemaps = [];
  let cur = null, inAgents = false;
  for (const raw of text.replace(/\r/g, '').split('\n')){
    const t = raw.trim();
    if (t.startsWith('# AI crawlers: generated by') || t.startsWith('# All listed AI crawlers follow')) continue;
    const m = t.match(/^([A-Za-z-]+)\s*:\s*(.*)$/);
    const key = m ? m[1].toLowerCase() : '';
    if (key === 'sitemap'){ sitemaps.push(t); continue; }
    if (key === 'user-agent'){
      if (!cur || !inAgents){ cur = {agents: [], rules: []}; groups.push(cur); }
      cur.agents.push(m[2].split('#')[0].trim()); inAgents = true; continue;
    }
    if (!cur){ if (t || pre.length) pre.push(raw); continue; }
    if (t) inAgents = false;
    cur.rules.push(raw);
  }
  const trim = arr => { const a = arr.slice(); while (a.length && !a[a.length - 1].trim()) a.pop(); return a; };
  const kept = groups.map(g => ({agents: g.agents.filter(a => !ai.has(a.toLowerCase())), rules: trim(g.rules)})).filter(g => g.agents.length);
  const star = kept.find(g => g.agents.includes('*'));
  const starBlocksAll = !!star && star.rules.some(r => /^\s*disallow\s*:\s*\/\s*$/i.test(r));
  const blocked = choices.filter(c => c.block).map(c => c.token);
  const allowed = choices.filter(c => !c.block).map(c => c.token);
  const out = [];
  const p = trim(pre); if (p.length) out.push(...p, '');
  if (!kept.length) out.push('User-agent: *', 'Disallow:', '');
  kept.forEach(g => out.push(...g.agents.map(a => `User-agent: ${a}`), ...g.rules, ''));
  out.push(GEN_MARK);
  if (blocked.length) out.push(...blocked.map(t => `User-agent: ${t}`), 'Disallow: /', '');
  if (allowed.length && starBlocksAll) out.push(...allowed.map(t => `User-agent: ${t}`), 'Allow: /', '');
  if (!blocked.length && !(allowed.length && starBlocksAll)) out.push('# All listed AI crawlers follow the rules for all crawlers above.', '');
  out.push(...sitemaps);
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trim() + '\n';
}
function renderRobots(){ $('#robotsOut').textContent = buildRobots(); }

/* ---------------------------------------------------------------- llms.txt */
let LLMS = null;
$('#llmsBtn').onclick = runLlms;
$('#llmsGenBtn').onclick = runLlmsGen;
$('#llmsUrl').addEventListener('keydown', e => { if (e.key === 'Enter') runLlms(); });
$('#llmsCopy').onclick = () => navigator.clipboard.writeText($('#llmsText').value).then(() => {
  $('#llmsCopy').textContent = 'Copied'; setTimeout(() => $('#llmsCopy').textContent = 'Copy', 1500); });
$('#llmsDownload').onclick = () => {
  const blob = new Blob([$('#llmsText').value], {type: 'text/plain;charset=utf-8'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = 'llms.txt';
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};

async function runLlms(){
  const url = $('#llmsUrl').value.trim();
  if (!url){ $('#llmsStatus').textContent = 'Enter a site URL.'; return; }
  store('abvc_llms_url', url);
  $('#llmsBtn').disabled = true;
  $('#llmsStatus').textContent = 'Looking for llms.txt and checking its links…';
  try{
    const d = await post('/api/llms', {url});
    if (d.error){ $('#llmsStatus').textContent = d.error; return; }
    LLMS = d; renderLlms();
    if (LLMS_DRAFT_HOST && siteKeyOf(d.origin) !== LLMS_DRAFT_HOST) $('#llmsDraft').classList.add('hidden');
    $('#llmsStatus').textContent = `Checked ${d.origin} at ${d.checked_at}.`;
  }catch(e){ $('#llmsStatus').textContent = 'Check failed: ' + e.message; }
  finally{ $('#llmsBtn').disabled = false; }
}
function renderLlms(){
  const d = LLMS;
  $('#llmsResults').classList.remove('hidden');
  $('#llmsFiles').innerHTML = d.files.map(f => `<div class="filerow"><strong>/${esc(f.name)}</strong>
    ${f.exists
      ? `<span class="chip ok">Found</span><span class="note">${(f.bytes / 1024).toFixed(1)} KB, ${esc(f.content_type || 'no content type')}</span><a class="links" href="${esc(f.url)}" target="_blank" rel="noopener">Open</a>`
      : `<span class="chip ${f.name === 'llms.txt' ? 'warn' : 'na'}">Not found</span><span class="note">${esc(f.note || f.error || 'HTTP ' + f.status)}</span>`}
    </div>`).join('');
  $('#llmsIssues').innerHTML = d.issues.length
    ? d.issues.map(i => `<li><span class="chip ${LEVEL[i.level][0]}">${LEVEL[i.level][1]}</span><span>${esc(i.msg)}</span></li>`).join('')
    : '<li><span class="chip ok">OK</span><span>No problems found.</span></li>';
  if (d.links.length){
    $('#llmsLinks').innerHTML = `<div class="subhead">Links (${d.links.length} in ${plural(d.sections.length, 'section')})</div><div class="tablewrap"><table><thead><tr><th>Section</th><th>Link</th><th>Description</th><th>Status</th></tr></thead><tbody>${
      d.links.map(l => `<tr><td>${esc(l.section) || '–'}</td>
        <td><a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.title)}</a><span class="sub">${esc(l.url)}</span></td>
        <td>${esc(l.notes) || '–'}</td>
        <td>${l.status === undefined && !l.error ? '<span class="chip na">not checked</span>' : l.error || (l.status || 0) >= 400 ? `<span class="chip bad" title="${esc(l.error || '')}">${l.status || 'Failed'}</span>` : `<span class="chip ok">${l.status}</span>`}</td></tr>`).join('')}</tbody></table></div>`;
  } else $('#llmsLinks').innerHTML = '';
}
async function runLlmsGen(){
  const url = $('#llmsUrl').value.trim();
  if (!url){ $('#llmsStatus').textContent = 'Enter a site URL.'; return; }
  store('abvc_llms_url', url);
  $('#llmsGenBtn').disabled = true;
  $('#llmsStatus').textContent = 'Reading the sitemap and up to 40 pages. This can take a minute…';
  try{
    const d = await post('/api/llms/generate', {url});
    if (d.error){ $('#llmsStatus').textContent = d.error; return; }
    $('#llmsDraft').classList.remove('hidden');
    LLMS_DRAFT_HOST = siteKeyOf(url);
    $('#llmsText').value = d.markdown;
    $('#llmsDraftNote').textContent = `Built from ${plural(d.pages, 'page')} found through ${d.source === 'links' ? 'links on the homepage' : 'the sitemap'}, using each page's title and meta description. Pages marked noindex and category or tag pages are left out; blog posts go under “Optional”. Review it before publishing.`;
    $('#llmsStatus').textContent = 'Draft ready below.';
    $('#llmsDraft').scrollIntoView({behavior: 'smooth', block: 'start'});
  }catch(e){ $('#llmsStatus').textContent = 'Could not draft the file: ' + e.message; }
  finally{ $('#llmsGenBtn').disabled = false; }
}

/* ---------------------------------------------------------------- AI citations */
let CITE = null, citeTimer = null;
const CITE_FIELDS = ['citeDomain', 'citeBrand', 'citeComp', 'citePrompts', 'citeEngine', 'citeLocation'];
function renderCiteModels(){
  const box = $('#citeModels'); if (!box) return;
  const prev = new Set($$('.cite-model:checked').map(c => c.value));
  const pe = ((activeProject() || {}).engines || []).filter(m => !isDfs(m));
  const list = [...new Set(currentModels().concat(pe))];
  const dfs = (SETTINGS && SETTINGS.dataforseo) || {};
  const shown = new Set($$('.cite-model').map(c => c.value));
  box.innerHTML = list.map((m, i) => `<label><input type="checkbox" class="cite-model" value="${esc(m)}" ${(prev.size ? prev.has(m) : i < 3) ? 'checked' : ''}> ${esc(m)}</label>`).join('')
    + (dfs.ready ? DFS_ENGINES.map(([id, label, on]) => `<label><input type="checkbox" class="cite-model" value="${id}" ${(shown.has(id) ? prev.has(id) : on) ? 'checked' : ''}> ${label} <span class="note" style="margin:0">via DataForSEO</span></label>`).join('')
      : '<div class="note" style="margin:2px 0 0">Add a DataForSEO login in <a class="links" href="#/settings">Settings</a> to ask the real ChatGPT and Gemini apps and include Google AI Overviews and AI Mode.</div>');
  $$('.cite-model').forEach(c => c.onchange = citeEstimate);
  citeEstimate();
}
function citeLines(){ return $('#citePrompts').value.split('\n').map(s => s.trim()).filter(Boolean); }
function citeEstimate(){
  const q = citeLines().length, sel = $$('.cite-model:checked').map(c => c.value), m = sel.length, dfsN = sel.filter(isDfs).length;
  $('#citeCount').textContent = q ? `(${plural(q, 'question')}${q > citeMax() ? `; the limit is ${citeMax()}` : ''})` : '';
  $('#citeEstimate').textContent = q && m
    ? `This runs ${plural(q, 'question')} × ${plural(m, 'engine')} = ${plural(q * m, 'answer')}, about ${Math.max(1, Math.round(q * m / 6 * 25 / 60))} min. AI model answers cost the model's usage plus searches (roughly $0.005 to $0.02 per search with Exa, Parallel or Perplexity; Firecrawl costs more).`
      + (dfsN ? ` DataForSEO engines cost about $0.004 per question each: roughly $${(q * dfsN * 0.004).toFixed(2)} for this test.` : '')
      + ($('#citePositions') && $('#citePositions').checked ? ' Finding positions adds one short call per answer.' : '')
    : 'Add questions and pick models to see how many answers this will run.';
}
CITE_FIELDS.forEach(id => $('#' + id).addEventListener('input', () => {
  const form = {}; CITE_FIELDS.forEach(f => form[f] = $('#' + f).value); store('abvc_cite_form', JSON.stringify(form)); citeEstimate();
}));
$('#citeBtn').onclick = startCite;
$('#citeStop').onclick = async () => {
  if (!CITE) return;
  try{ await post('/api/cite/stop', {id: CITE.id}); }catch(e){}
  $('#citeStatus').textContent = 'Stopping after the answers in progress…';
};
$('#citeHistory').onchange = () => { const id = $('#citeHistory').value; if (id) pollCite(id); };
$('#citeCsv').onclick = citeCsv;

async function startCite(){
  if (SETTINGS.key_source === 'none'){ $('#citeStatus').innerHTML = 'Add an OpenRouter key first, in <a class="links" href="#/settings">Settings</a>.'; return; }
  const prompts = citeLines();
  const models = $$('.cite-model:checked').map(c => c.value);
  if (!$('#citeDomain').value.trim()){ $('#citeStatus').textContent = "Enter your site's domain."; return; }
  if (!prompts.length){ $('#citeStatus').textContent = 'Add at least one question.'; return; }
  if (prompts.length > citeMax()){ $('#citeStatus').textContent = `Use up to ${citeMax()} questions per test.`; return; }
  if (!models.length || models.filter(m => !isDfs(m)).length > 6){ $('#citeStatus').textContent = 'Pick at least one engine, and up to 6 AI models plus any DataForSEO engines.'; return; }
  const loc = $('#citeLocation').value.split(',').map(s => s.trim());
  const location = loc[0] ? {city: loc[0] || '', region: loc[1] || '', country: loc[2] || ''} : null;
  $('#citeBtn').disabled = true;
  $('#citeStatus').textContent = 'Starting…';
  try{
    const d = await post('/api/cite/start', {domain: $('#citeDomain').value, brands: $('#citeBrand').value, competitors: $('#citeComp').value,
      prompts, models, engine: $('#citeEngine').value, location, sentiment: $('#citeSentiment').checked, positions: $('#citePositions').checked,
      language: ((activeProject() || {}).language) || '', aio_location: ((activeProject() || {}).country) || ''});
    if (d.error){ $('#citeStatus').textContent = d.error; $('#citeBtn').disabled = false; return; }
    pollCite(d.id);
  }catch(e){ $('#citeStatus').textContent = 'Could not start the test: ' + e.message; $('#citeBtn').disabled = false; }
}

async function pollCite(id){
  clearTimeout(citeTimer);
  const gen = CITE_GEN;
  try{
    const d = await api('/api/cite/status?id=' + encodeURIComponent(id));
    if (gen !== CITE_GEN) return;
    if (d.error){ $('#citeStatus').textContent = d.error; $('#citeBtn').disabled = false; return; }
    CITE = d; store('abvc_cite', id);
    renderCite();
    if (d.status === 'running') citeTimer = setTimeout(() => pollCite(id), 2500);
    else loadCiteHistory();
  }catch(e){
    $('#citeStatus').textContent = 'Lost contact with the test, retrying… (' + e.message + ')';
    citeTimer = setTimeout(() => pollCite(id), 5000);
  }
}

function hostOf(u){ try{ return new URL(u).hostname.toLowerCase().replace(/^www\./, ''); }catch(e){ return ''; } }
function domMatch(h, d){ return !!h && !!d && (h === d || h.endsWith('.' + d)); }
function compDomains(){ return (CITE.results.find(r => r.competitors) || {competitors: []}).competitors.map(c => c.label); }
function citeStatusOf(r){
  if (r.error) return 'error';
  if (r.no_answer) return 'no answer';
  if (r.brand.cited) return 'cited';
  if (r.brand.mentioned) return 'mentioned';
  return 'none';
}
function citeChip(r){
  if (!r) return '<span class="chip na">…</span>';
  const s = citeStatusOf(r);
  if (s === 'error') return `<span class="chip bad" title="${esc(r.error)}">Error</span>`;
  if (s === 'no answer') return '<span class="chip na" title="Google showed no AI Overview for this search">No AI Overview</span>';
  if (r.brand && r.brand.pos) return `<span class="chip ok">#${r.brand.pos}${r.brand.cited ? ' · cited' : ''}</span>`;
  if (s === 'cited') return `<span class="chip ok">Cited #${r.brand.rank}${r.brand.mentioned ? ' + named' : ''}</span>`;
  if (s === 'mentioned') return '<span class="chip warn">Named, not cited</span>';
  return '<span class="chip na">Not found</span>';
}

function renderCite(){
  const d = CITE;
  const running = d.status === 'running';
  $('#citeBtn').disabled = running;
  $('#citeStop').classList.toggle('hidden', !running);
  $('#citeProgress').classList.toggle('hidden', !running);
  $('#citeBar').style.width = d.total ? `${Math.round(d.done / d.total * 100)}%` : '5%';
  const engineNote = `${d.engine} search${d.location ? ', searching from ' + Object.values(d.location).join(', ') : ''}`;
  $('#citeStatus').textContent = d.status === 'failed' ? `Test failed: ${d.error}`
    : running ? `Asking: ${d.done} of ${d.total} answers done for ${d.domain} (${engineNote})…`
    : `${d.status === 'stopped' ? 'Stopped' : 'Finished'}: ${d.done} of ${d.total} answers for ${d.domain}, ${engineNote}, started ${d.started_at}.`;
  $('#citeResults').classList.toggle('hidden', !d.results.length);
  if (!d.results.length) return;

  const ok = d.results.filter(r => !r.error && !r.no_answer);
  const errors = d.results.filter(r => r.error).length;
  const cited = ok.filter(r => r.brand.cited), named = ok.filter(r => r.brand.mentioned);
  const pct = (n, t) => t ? Math.round(n / t * 100) + '%' : '–';
  const ranks = cited.map(r => r.brand.rank);
  const avg = ranks.length ? (ranks.reduce((a, b) => a + b, 0) / ranks.length).toFixed(1) : null;
  const noSearch = ok.filter(r => !r.searches && !(r.citations || []).length).length;
  const score = ok.length ? Math.round(ok.reduce((a, r) => a + answerScore(r), 0) / ok.length) : null;
  const rated = ok.filter(r => r.sentiment), pos = rated.filter(r => r.sentiment === 'positive').length, neg = rated.filter(r => r.sentiment === 'negative').length;
  $('#citeSummary').innerHTML = `
    ${score !== null ? `<span class="chip ${score >= 50 ? 'ok' : score >= 20 ? 'warn' : 'bad'}">Visibility score ${score}/100</span>` : ''}
    ${rated.length ? `<span class="chip ${neg ? 'warn' : 'ok'}">Described positively in ${pos} of ${rated.length}${neg ? `, negatively in ${neg}` : ''}</span>` : ''}
    <span class="chip ${cited.length ? 'ok' : 'bad'}">Cited in ${cited.length} of ${ok.length} answers (${pct(cited.length, ok.length)})</span>
    <span class="chip ${named.length ? 'ok' : 'warn'}">Named in ${named.length} of ${ok.length} (${pct(named.length, ok.length)})</span>
    ${avg ? `<span class="chip na">Average position when cited: #${avg}</span>` : ''}
    ${errors ? `<span class="chip bad">${plural(errors, 'answer')} failed</span>` : ''}
    ${noSearch ? `<span class="chip warn" title="No search or sources were recorded for these answers">${noSearch} answered without searching</span>` : ''}`;

  const rows = [{label: `${d.domain} (you)`, get: r => r.brand}].concat(
    compDomains().map((label, i) => ({label, get: r => (r.competitors || [])[i] || {}})));
  $('#citeSov').innerHTML = `<thead><tr><th>Brand</th><th>Named in answers</th><th>Cited as a source</th><th>Best position</th></tr></thead><tbody>${
    rows.map(row => {
      const st = ok.map(row.get);
      const n = st.filter(s => s.mentioned).length, c = st.filter(s => s.cited).length;
      const best = st.filter(s => s.rank).map(s => s.rank).sort((a, b) => a - b)[0];
      return `<tr><td><strong>${esc(row.label)}</strong></td><td>${n} (${pct(n, ok.length)})</td><td>${c} (${pct(c, ok.length)})</td><td>${best ? '#' + best : '–'}</td></tr>`;
    }).join('')}</tbody>`;

  const idx = new Map(d.results.map((r, i) => [r.prompt + '\u0000' + r.model, i]));
  $('#citeMatrix').innerHTML = `<thead><tr><th>Question</th>${d.models.map(m => `<th>${esc(engineLabel(m))}</th>`).join('')}</tr></thead><tbody>${
    d.prompts.map(p => `<tr><td>${esc(p)}</td>${d.models.map(m => {
      const i = idx.get(p + '\u0000' + m);
      return `<td>${i === undefined ? citeChip(null) : `<button class="cell" data-ans="${i}">${citeChip(d.results[i])}</button>`}</td>`;
    }).join('')}</tr>`).join('')}</tbody>`;
  $$('#citeMatrix [data-ans]').forEach(b => b.onclick = () => {
    const el = $('#cans-' + b.dataset.ans); if (!el) return;
    el.open = true; el.scrollIntoView({behavior: 'smooth', block: 'start'});
  });

  const pIdx = new Map(d.prompts.map((x, k) => [x, k])), mIdx = new Map(d.models.map((x, k) => [x, k]));
  const order = d.results.map((r, k) => k).sort((x, y) => (pIdx.get(d.results[x].prompt) - pIdx.get(d.results[y].prompt)) || (mIdx.get(d.results[x].model) - mIdx.get(d.results[y].model)));
  $('#citeAnswers').innerHTML = order.map(i => {
    const r = d.results[i];
    const srcs = (r.citations || []).length ? r.citations : (r.text_links || []).map(u => ({url: u, title: ''}));
    return `<details class="bot" id="cans-${i}">
      <summary><span>${esc(engineLabel(r.model))}</span>${citeChip(r)}<span class="note" style="margin:0;font-weight:400">${esc(r.prompt)}</span></summary>
      <div class="dbody">
        ${r.error ? `<p class="chip bad" style="white-space:normal">${esc(r.error)}</p>` : `
        <div class="note" style="margin:0 0 8px">${r.searches ? plural(r.searches, 'search') + ' recorded by OpenRouter' : 'No search recorded by OpenRouter'}, ${(r.ms / 1000).toFixed(1)} s${r.tokens ? ', ' + r.tokens.toLocaleString() + ' tokens' : ''}</div>
        ${r.sentiment ? `<div class="note" style="margin:0 0 8px"><span class="chip ${SENT[r.sentiment][0]}">Described ${SENT[r.sentiment][1]}</span> ${esc(r.sentiment_reason || '')}</div>` : ''}
        <div class="answertext">${highlightAnswer(r.answer, d) || '(empty answer)'}</div>
        <div class="subhead">Sources (${srcs.length})</div>
        ${srcs.length ? `<ol class="sources">${srcs.map(c => {
          const h = hostOf(c.url);
          const mine = domMatch(h, d.domain);
          const comp = !mine && (r.competitors || []).some(x => x.domain && domMatch(h, x.domain));
          return `<li class="${mine ? 'mine' : comp ? 'comp' : ''}"><a href="${esc(c.url)}" target="_blank" rel="noopener">${esc(c.title || c.url)}</a> <span class="sub" style="display:inline">${esc(h)}</span></li>`;
        }).join('')}</ol>` : '<div class="note" style="margin:0">No sources were returned.</div>'}`}
      </div></details>`;
  }).join('');
  renderCiteInsights();
  renderCiteAudit();
  renderRivals();
  renderRates();
  renderTrend();
}

function citeCsv(){
  if (!CITE) return;
  const comps = compDomains();
  const cols = ['question', 'model', 'result', 'cited_position', 'named', 'searches', 'score', 'sentiment', ...comps.map(c => `competitor: ${c}`), 'sources'];
  const q = v => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const lines = [cols.map(q).join(',')].concat(CITE.results.map(r => [r.prompt, r.model,
    r.error ? 'error: ' + r.error : citeStatusOf(r), r.brand && r.brand.rank || '', r.brand && r.brand.mentioned ? 'yes' : 'no', r.searches || 0,
    r.error ? '' : answerScore(r), r.sentiment || '',
    ...comps.map((c, i) => { const x = (r.competitors || [])[i]; return !x ? '' : x.cited ? `cited #${x.rank}` : x.mentioned ? 'named' : 'no'; }),
    (r.hosts || []).join(' ')].map(q).join(',')));
  const blob = new Blob(['\ufeff' + lines.join('\r\n')], {type: 'text/csv;charset=utf-8'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `ai-citations-${CITE.domain}-${(CITE.started_at || '').slice(0, 10)}.csv`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

async function loadCiteHistory(){
  loadCmpHistory();
  try{
    const d = await api('/api/cite/list');
    const cur = CITE ? CITE.id : '';
    const items = (d.runs || []).filter(s => belongsToProject(s.domain));
    CITE_RUNS = items; renderTrend(); if (CITE){ renderRivals(); renderRates(); }
    $('#citeHistory').innerHTML = (items.length ? '<option value="">Choose a test…</option>' : '<option value="">None yet</option>') + items.map(s =>
      `<option value="${esc(s.id)}" ${s.id === cur ? 'selected' : ''}>${esc(s.domain)}, ${esc((s.started_at || '').slice(0, 16))}, ${s.done} of ${s.total}${s.status === 'running' ? ' (running)' : ''}</option>`).join('');
  }catch(e){}
}

/* ---------------------------------------------------------------- projects */
let PROJECTS = [], PROJ_STORAGE = true, EDITING = null;
const splitList = v => v.split(',').map(s => s.trim()).filter(Boolean);

async function loadProjects(){
  try{
    const d = await api('/api/projects');
    PROJECTS = d.projects || [];
    PROJ_STORAGE = d.storage_ok !== false;
  }catch(e){ PROJECTS = []; }
  const active = load('abvc_project') || '';
  $('#projectSel').innerHTML = '<option value="">Choose a client</option>' + PROJECTS.map(p => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
  $('#projectSel').value = PROJECTS.some(p => p.id === active) ? active : '';
  $('#projNew').disabled = !PROJ_STORAGE;
  if (!PROJ_STORAGE) $('#projStatus').textContent = 'Clients need writable storage on the server.';
  renderProjects();
  renderCtx();
  validateResults();
  if (!SCAN && load('abvc_scan')) restoreScan(load('abvc_scan'));
  if (!CITE && load('abvc_cite')) restoreCite(load('abvc_cite'));
  loadScanHistory();
  loadCiteHistory();
}

function activeProject(){ return PROJECTS.find(p => p.id === $('#projectSel').value) || null; }
function initialOf(name){ return (String(name || '').trim()[0] || '?').toUpperCase(); }
function renderCtx(){
  renderClientCard();
  const el = $('#ctx'); if (!el) return;
  const p = activeProject();
  el.innerHTML = p
    ? `<span class="avatar" aria-hidden="true">${esc(initialOf(p.name))}</span><span>Working on <strong>${esc(p.name)}</strong></span><span class="ctx-site">${esc(hostOf(p.site) || p.site)}</span><a class="links" href="#/projects">Change</a>`
    : `<span>No client selected.</span><a class="links" href="#/projects">Choose a client</a>`;
  if (location.hash === '#/reports') renderReportsPage();
  if (location.hash === '#/monitor') renderMonitorPage();
}

/* ---------------------------------------------------------------- per-client results */
let SCAN_GEN = 0, CITE_GEN = 0, LLMS_DRAFT_HOST = '';
function siteKeyOf(u){ u = String(u || '').trim(); return hostOf(/^https?:\/\//i.test(u) ? u : 'http://' + u); }
function belongsToProject(u){ const p = activeProject(); return !p || !u || siteKeyOf(u) === siteKeyOf(p.site); }
function resetCheck(){
  LAST = null; try{ sessionStorage.removeItem('abvc_last'); }catch(e){}
  $$('[data-empty]').forEach(el => el.classList.remove('hidden'));
  $$('[data-full]').forEach(el => el.classList.add('hidden'));
  $('#checkStatus').textContent = ''; $('#answers').innerHTML = ''; $('#askStatus').textContent = '';
}
function resetScan(){
  SCAN_GEN++; clearTimeout(scanTimer); SCAN = null; store('abvc_scan', '');
  $('#scanResults').classList.add('hidden'); $('#scanProgress').classList.add('hidden'); $('#stopBtn').classList.add('hidden');
  $('#scanStatus').textContent = ''; $('#scanBtn').disabled = false;
}
function resetCite(){
  CITE_GEN++; clearTimeout(citeTimer); CITE = null; store('abvc_cite', '');
  $('#citeResults').classList.add('hidden'); $('#citeProgress').classList.add('hidden'); $('#citeStop').classList.add('hidden');
  $('#citeStatus').textContent = ''; $('#citeBtn').disabled = false;
  $('#qList').innerHTML = ''; $('#qActions').classList.add('hidden'); $('#qStatus').textContent = '';
}
function resetResults(){
  resetCheck(); resetScan(); resetCite();
  ACCESS = null; $('#accessResults').classList.add('hidden'); $('#accessStatus').textContent = '';
  LLMS = null; LLMS_DRAFT_HOST = ''; $('#llmsResults').classList.add('hidden'); $('#llmsDraft').classList.add('hidden'); $('#llmsStatus').textContent = '';
  LOGS = null; $('#logResults').classList.add('hidden'); $('#logStatus').textContent = ''; $('#logFile').value = '';
  READY = null; $('#readyResults').classList.add('hidden'); $('#readyStatus').textContent = '';
  JSGAP = null; $('#jsgapResults').classList.add('hidden'); $('#jsgapStatus').textContent = '';
  CMP = null; $('#cmpResults').classList.add('hidden'); $('#cmpStatus').textContent = '';
}
function validateResults(){
  if (!activeProject()) return;
  if (LAST && !belongsToProject(LAST.url)) resetCheck();
  if (SCAN && !belongsToProject(SCAN.url)) resetScan();
  if (CITE && !belongsToProject(CITE.domain)) resetCite();
}
async function restoreScan(id){
  const gen = SCAN_GEN;
  try{
    const d = await api('/api/scan/status?id=' + encodeURIComponent(id));
    if (gen !== SCAN_GEN || d.error) return;
    if (!belongsToProject(d.url)){ store('abvc_scan', ''); return; }
    pollScan(id);
  }catch(e){}
}
async function restoreCite(id){
  const gen = CITE_GEN;
  try{
    const d = await api('/api/cite/status?id=' + encodeURIComponent(id));
    if (gen !== CITE_GEN || d.error) return;
    if (!belongsToProject(d.domain)){ store('abvc_cite', ''); return; }
    pollCite(id);
  }catch(e){}
}

function applyProject(p, openLatest){
  const changed = (p ? p.id : '') !== (load('abvc_project') || '');
  store('abvc_project', p ? p.id : '');
  $('#projectSel').value = p ? p.id : '';
  renderProjects();
  renderCtx();
  if (changed) resetResults();
  if (!p){ if (changed){ loadScanHistory(); loadCiteHistory(); } return; }
  const site = p.site;
  [['#url', 'abvc_url'], ['#scanUrl', 'abvc_scan_url'], ['#accessUrl', 'abvc_access_url'], ['#llmsUrl', 'abvc_llms_url'], ['#readyUrl', 'abvc_ready_url'], ['#jsgapUrl', 'abvc_jsgap_url']]
    .forEach(([sel, k]) => { $(sel).value = site; store(k, site); });
  $('#citeDomain').value = hostOf(site);
  $('#citeBrand').value = (p.brands || []).join(', ');
  $('#citeComp').value = (p.competitors || []).join(', ');
  $('#citeLocation').value = p.location || '';
  $('#citePrompts').value = (p.questions || []).join('\n');
  if ((p.engines || []).length){ renderCiteModels(); $$('.cite-model').forEach(cb => { cb.checked = p.engines.includes(cb.value); }); }
  $('#cmpSite').value = site; store('abvc_cmp_site', site);
  $('#cmpComps').value = cmpCompsFromProject(p).join('\n'); store('abvc_cmp_comps', $('#cmpComps').value);
  const form = {}; CITE_FIELDS.forEach(f => form[f] = $('#' + f).value); store('abvc_cite_form', JSON.stringify(form));
  citeEstimate();
  if (openLatest) openLatestFor(p.id);
  if (changed){ loadScanHistory(); loadCiteHistory(); }
}
async function openLatestFor(id){
  try{
    const d = await api('/api/projects');
    PROJECTS = d.projects || PROJECTS;
    renderProjects();
    const p = PROJECTS.find(x => x.id === id);
    if (!p || $('#projectSel').value !== id || !p.latest) return;
    if (p.latest.scan && p.latest.scan.id && !SCAN) pollScan(p.latest.scan.id);
    if (p.latest.cite && p.latest.cite.id && !CITE) pollCite(p.latest.cite.id);
  }catch(e){}
}
$('#projectSel').onchange = () => { applyProject(activeProject(), true); if (currentPage() === 'dashboard') renderDashboard(); if (currentPage() === 'tasks') renderTasks(); if (currentPage() === 'reviews') renderReviews(); if (currentPage() === 'traffic') renderTraffic(); if (currentPage() === 'accuracy') renderAccuracy(); if (currentPage() === 'content'){ CEDIT = null; $('#cEditor').classList.add('hidden'); renderContent(); } };

function renderProjects(){
  if (PORTFOLIO) drawPortfolio();
  if (currentPage() === 'projects') renderPortfolio();
  const box = $('#projList');
  if (!PROJECTS.length){
    box.innerHTML = '<div class="empty">No clients yet. Add one for each client, and every page will fill in for them automatically.</div>';
    return;
  }
  const active = $('#projectSel').value;
  const pct = (n, t) => t ? Math.round(n / t * 100) + '%' : '–';
  box.innerHTML = `<div class="projcards">${PROJECTS.map(p => {
    const s = p.latest && p.latest.scan, c = p.latest && p.latest.cite;
    const scanHtml = s
      ? `<div class="chips"><span class="chip ${s.errors ? 'bad' : 'ok'}">${plural(s.errors, 'error page')}</span><span class="chip ${s.warnings ? 'warn' : 'ok'}">${plural(s.warnings, 'warning page')}</span><span class="chip na">${plural(s.pages, 'page')}</span></div><span class="note" style="margin:0">${esc((s.started_at || '').slice(0, 16))}, as ${esc(s.bot || '')}</span>`
      : '<span class="note" style="margin:0">Not scanned yet</span>';
    const citeHtml = c
      ? `<div class="chips">${c.score !== null && c.score !== undefined ? `<span class="chip ${c.score >= 50 ? 'ok' : c.score >= 20 ? 'warn' : 'bad'}">Score ${c.score}</span>` : ''}<span class="chip ${c.cited ? 'ok' : 'bad'}">Cited ${pct(c.cited, c.answers)}</span><span class="chip ${c.named ? 'ok' : 'warn'}">Named ${pct(c.named, c.answers)}</span><span class="chip na">${plural(c.answers, 'answer')}</span></div><span class="note" style="margin:0">${esc((c.started_at || '').slice(0, 16))}</span>`
      : '<span class="note" style="margin:0">No test yet</span>';
    return `<article class="projcard ${p.id === active ? 'active' : ''}">
      <header><span class="avatar lg" aria-hidden="true">${esc(initialOf(p.name))}</span><div><h3>${esc(p.name)}</h3><span class="sub">${esc(p.site)}</span></div></header>
      <dl class="kv">
        <dt>Site scan</dt><dd>${scanHtml}</dd>
        <dt>AI citations</dt><dd>${citeHtml}</dd>
        <dt>Setup</dt><dd>${plural((p.competitors || []).length, 'competitor')}, ${plural((p.questions || []).length, 'question')}${p.location ? ', ' + esc(p.location) : ''}</dd>
      </dl>
      <div class="row actions">
        ${p.id === active ? '<span class="chip ok">In use</span>' : `<button class="ghost" data-use="${esc(p.id)}">Use this client</button>`}
        <a class="links" data-go="${esc(p.id)}" data-page="bots">Bot view</a>
        <a class="links" data-go="${esc(p.id)}" data-page="scan">Site scan</a>
        <a class="links" data-go="${esc(p.id)}" data-page="cite">AI citations</a>
        <a class="links" data-edit="${esc(p.id)}">Edit</a>
      </div>
    </article>`;
  }).join('')}</div>`;
  $$('[data-use]').forEach(b => b.onclick = () => applyProject(PROJECTS.find(p => p.id === b.dataset.use), true));
  $$('[data-go]').forEach(a => a.onclick = () => {
    const p = PROJECTS.find(x => x.id === a.dataset.go);
    if (p && p.id !== $('#projectSel').value) applyProject(p, true);
    location.hash = '#/' + a.dataset.page;
  });
  $$('[data-edit]').forEach(a => a.onclick = () => openProjectForm(PROJECTS.find(p => p.id === a.dataset.edit)));
}

function openProjectForm(p){
  EDITING = p || null;
  $('#projForm').classList.remove('hidden');
  $('#projFormTitle').textContent = p ? `Edit ${p.name}` : 'New client';
  $('#projDelete').classList.toggle('hidden', !p);
  $('#projFormNote').textContent = '';
  if (p){
    $('#pName').value = p.name; $('#pSite').value = p.site;
    $('#pBrands').value = (p.brands || []).join(', '); $('#pComp').value = (p.competitors || []).join(', ');
    $('#pLoc').value = p.location || ''; $('#pQuestions').value = (p.questions || []).join('\n');
  } else if ($('#projectSel').value){
    ['#pName', '#pSite', '#pBrands', '#pComp', '#pLoc', '#pQuestions'].forEach(s => $(s).value = '');
  } else {
    $('#pName').value = '';
    $('#pSite').value = $('#url').value.trim() || ($('#citeDomain').value.trim() ? 'https://' + $('#citeDomain').value.trim() : '');
    $('#pBrands').value = $('#citeBrand').value; $('#pComp').value = $('#citeComp').value;
    $('#pLoc').value = $('#citeLocation').value; $('#pQuestions').value = $('#citePrompts').value;
    if ($('#pSite').value || $('#pBrands').value) $('#projFormNote').textContent = 'Filled in from what you last used. Change anything before saving.';
  }
  $('#projForm').scrollIntoView({behavior: 'smooth', block: 'start'});
  $('#pName').focus();
}
$('#projNew').onclick = () => openWizard();
$('#projCancel').onclick = () => { $('#projForm').classList.add('hidden'); EDITING = null; };
$('#projSave').onclick = async () => {
  const questions = $('#pQuestions').value.split('\n').map(s => s.trim()).filter(Boolean);
  if (!$('#pName').value.trim()){ $('#projFormNote').textContent = 'Give the client a name.'; return; }
  if (!$('#pSite').value.trim()){ $('#projFormNote').textContent = 'Add the website address.'; return; }
  if (questions.length > citeMax()){ $('#projFormNote').textContent = `Use up to ${citeMax()} questions.`; return; }
  $('#projSave').disabled = true;
  try{
    const d = await post('/api/projects/save', {id: EDITING ? EDITING.id : '', name: $('#pName').value, site: $('#pSite').value,
      brands: splitList($('#pBrands').value), competitors: splitList($('#pComp').value), location: $('#pLoc').value, questions});
    if (d.error){ $('#projFormNote').textContent = d.error; return; }
    const wasActive = EDITING && EDITING.id === $('#projectSel').value;
    $('#projForm').classList.add('hidden'); EDITING = null;
    await loadProjects();
    const saved = PROJECTS.find(p => p.id === d.id);
    if (saved && (wasActive || !$('#projectSel').value)) applyProject(saved, false);
    $('#projStatus').textContent = `Saved ${d.name}.`;
  }catch(e){ $('#projFormNote').textContent = 'Could not save: ' + e.message; }
  finally{ $('#projSave').disabled = false; }
};
$('#projDelete').onclick = async () => {
  if (!EDITING || !confirm(`Delete the client "${EDITING.name}"? Saved scans, tests and reports are kept.`)) return;
  const id = EDITING.id;
  try{ await post('/api/projects/delete', {id}); }catch(e){}
  if ($('#projectSel').value === id) store('abvc_project', '');
  $('#projForm').classList.add('hidden'); EDITING = null;
  await loadProjects();
  $('#projStatus').textContent = 'Client deleted.';
};

/* ---------------------------------------------------------------- crawler visits */
let LOGS = null;
$('#logBtn').onclick = uploadLog;
$('#logFilter').oninput = renderLogPages;
$('#logCsv').onclick = logCsv;

function fmtBytes(n){ return n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB'; }
function uploadLog(){
  const f = $('#logFile').files[0];
  if (!f){ $('#logStatus').textContent = 'Choose a log file first.'; return; }
  if (f.size > 150 * 1024 * 1024){ $('#logStatus').textContent = 'The file is larger than 150 MB. Compress it with gzip or export a shorter period.'; return; }
  $('#logBtn').disabled = true;
  $('#logProgress').classList.remove('hidden'); $('#logBar').style.width = '0%';
  $('#logStatus').textContent = `Uploading ${f.name} (${fmtBytes(f.size)})…`;
  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/api/logs/analyze');
  xhr.setRequestHeader('Content-Type', 'application/octet-stream');
  xhr.setRequestHeader('X-File-Name', encodeURIComponent(f.name));
  xhr.upload.onprogress = e => {
    if (!e.lengthComputable) return;
    const pct = Math.round(e.loaded / e.total * 100);
    $('#logBar').style.width = pct + '%';
    $('#logStatus').textContent = pct < 100 ? `Uploading ${f.name}: ${pct}%…` : 'Analyzing the log and checking crawler addresses…';
  };
  const done = () => { $('#logBtn').disabled = false; $('#logProgress').classList.add('hidden'); };
  xhr.onerror = () => { done(); $('#logStatus').textContent = 'Upload failed. Check your connection and try again.'; };
  xhr.onload = () => {
    done();
    if (xhr.status === 401){ location.href = '/login'; return; }
    let d; try{ d = JSON.parse(xhr.responseText); }catch(e){ $('#logStatus').textContent = `The server returned an unexpected response (HTTP ${xhr.status}).`; return; }
    if (d.error && !d.stats){ $('#logStatus').textContent = d.error; return; }
    LOGS = d; renderLogs();
    $('#logStatus').textContent = d.error || `Analyzed ${d.file.name} (${fmtBytes(d.file.bytes)}${d.file.gzip ? ', gzip' : ''}) at ${d.analyzed_at}.`;
  };
  xhr.send(f);
}

function verifyChip(b){
  if (!b.verifiable && !b.verified && !b.fake) return `<span class="chip na" title="${esc(b.list_error || 'This company does not publish an IP address list')}">Can't verify</span>`;
  if (b.fake && !b.verified) return '<span class="chip bad">All fake</span>';
  if (b.fake) return `<span class="chip warn">${b.verified.toLocaleString()} real, ${b.fake.toLocaleString()} fake</span>`;
  return '<span class="chip ok">Verified</span>';
}
function renderLogs(){
  const d = LOGS, s = d.stats;
  $('#logResults').classList.toggle('hidden', !s.parsed);
  if (!s.parsed) return;
  const range = s.first ? (s.first === s.last ? s.first : `${s.first} to ${s.last}`) : 'unknown dates';
  $('#logSummary').innerHTML = `
    <span class="chip na">${s.lines.toLocaleString()} lines, ${range}</span>
    <span class="chip ${s.ai_visits ? 'ok' : 'warn'}">${s.ai_visits.toLocaleString()} AI crawler requests</span>
    <span class="chip ${s.verified ? 'ok' : 'na'}">${s.verified.toLocaleString()} verified by IP</span>
    ${s.fake ? `<span class="chip bad">${s.fake.toLocaleString()} fake</span>` : ''}
    ${s.unknown ? `<span class="chip na">${s.unknown.toLocaleString()} can't be verified</span>` : ''}
    ${s.proxy ? `<span class="chip warn">${s.proxy.toLocaleString()} through Cloudflare</span>` : ''}`;
  const warns = [];
  if (s.truncated) warns.push(['warning', 'Only the first 3 million lines were analyzed.']);
  if (s.unparsed) warns.push([s.unparsed > s.parsed ? 'error' : 'suggestion', `${s.unparsed.toLocaleString()} lines could not be read${d.unparsed_sample.length ? '. Example: ' + d.unparsed_sample[0] : ''}`]);
  if (s.no_ua > s.parsed / 2) warns.push(['warning', 'Most lines have no user agent, so crawlers cannot be recognized. Use the “combined” log format, which includes it.']);
  if (s.proxy) warns.push(['warning', 'Some crawler requests show Cloudflare addresses instead of the real visitor address, so they cannot be verified. Turn on real visitor IPs on the server (for example Apache mod_remoteip or Nginx real_ip with Cloudflare\'s ranges), or analyze Cloudflare\'s own logs.']);
  const LIST_NAMES = {'openai-gptbot': 'GPTBot', 'openai-searchbot': 'OAI-SearchBot', 'openai-chatgpt-user': 'ChatGPT-User', 'openai-adsbot': 'OAI-AdsBot',
    perplexitybot: 'PerplexityBot', 'perplexity-user': 'Perplexity-User', googlebot: 'Googlebot', bingbot: 'Bingbot', applebot: 'Applebot', 'mistralai-user': 'MistralAI-User'};
  const failed = Object.keys(d.list_errors || {}).filter(k => k !== 'cloudflare').map(k => LIST_NAMES[k] || k);
  if (failed.length) warns.push(['suggestion', `The published IP lists for ${failed.join(', ')} could not be loaded right now, so those crawlers show as “can't verify”. Try again later.`]);
  if (!s.ai_visits) warns.push(['warning', 'No AI crawler requests were found in this log. Check the period covered, and the AI access page in case crawlers are blocked.']);
  $('#logWarnings').innerHTML = warns.map(([l, m]) => `<li><span class="chip ${LEVEL[l][0]}">${LEVEL[l][1]}</span><span>${esc(m)}</span></li>`).join('');

  $('#logBots').innerHTML = d.bots.length ? `<thead><tr><th>Crawler</th><th>Requests</th><th>Identity</th><th>Pages</th><th>robots.txt</th><th>Errors</th><th>Last seen</th></tr></thead><tbody>${
    d.bots.map(b => `<tr>
      <td><strong>${esc(b.label)}</strong><span class="sub">${esc(b.company)}</span></td>
      <td class="num">${b.hits.toLocaleString()}</td>
      <td>${verifyChip(b)}${b.proxy ? ` <span class="chip warn">${b.proxy} via Cloudflare</span>` : ''}</td>
      <td class="num">${b.pages.toLocaleString()}</td>
      <td class="num">${b.robots ? b.robots.toLocaleString() : '–'}</td>
      <td>${b.errors ? `<span class="chip bad">${b.errors.toLocaleString()}</span>` : '<span class="chip ok">0</span>'}</td>
      <td class="num">${esc(b.last || '–')}</td></tr>`).join('')}</tbody>` : '<tbody><tr><td class="note">No AI crawlers found.</td></tr></tbody>';
  $('#logNotSeen').textContent = d.not_seen.length ? `Not seen in this log: ${d.not_seen.map(x => x.label).join(', ')}.` : '';

  const days = d.days.filter(x => x.date !== 'unknown');
  const max = Math.max(1, ...days.map(x => x.real + x.fake));
  $('#logDays').innerHTML = days.length ? days.map(x => `<div class="day" title="${esc(x.date)}: ${x.real} real or unverifiable, ${x.fake} fake">
      <span class="real" style="height:${x.real / max * 100}%"></span><span class="fake" style="height:${x.fake / max * 100}%"></span></div>`).join('') : '<div class="note">No dates found in the log.</div>';
  const old = $('#logDays').nextElementSibling;
  if (old && old.classList.contains('daylabels')) old.remove();
  if (days.length) $('#logDays').insertAdjacentHTML('afterend', `<div class="daylabels"><span>${esc(days[0].date)}</span><span>${esc(days[days.length - 1].date)}</span></div>`);

  renderLogPages();
  $('#logErrorsPanel').classList.toggle('hidden', !d.errors.length);
  $('#logErrors').innerHTML = `<thead><tr><th>Page</th><th>Crawler</th><th>Status</th><th>Times</th></tr></thead><tbody>${
    d.errors.map(e => `<tr><td>${esc(e.path)}</td><td>${esc(e.bot)}</td><td><span class="chip bad">${e.status}</span></td><td class="num">${e.count.toLocaleString()}</td></tr>`).join('')}</tbody>`;
  $('#logFakesPanel').classList.toggle('hidden', !d.fakes.length);
  $('#logFakes').innerHTML = `<thead><tr><th>Address</th><th>Claimed to be</th><th>Requests</th></tr></thead><tbody>${
    d.fakes.map(f => `<tr><td>${esc(f.ip)}</td><td>${esc(f.bot)}</td><td class="num">${f.count.toLocaleString()}</td></tr>`).join('')}</tbody>`;
}
function logRows(){
  const q = $('#logFilter').value.trim().toLowerCase();
  return (LOGS ? LOGS.pages : []).filter(p => !q || p.path.toLowerCase().includes(q));
}
function renderLogPages(){
  if (!LOGS) return;
  const rows = logRows();
  $('#logPagesNote').textContent = `${LOGS.total_pages.toLocaleString()} different pages were read by AI crawlers (files like images and scripts are left out). Showing the top ${Math.min(rows.length, 150)}${$('#logFilter').value ? ' matching the filter' : ''}.`;
  $('#logPages').innerHTML = rows.length ? `<thead><tr><th>Page</th><th>Requests</th><th>Crawlers</th><th>Errors</th></tr></thead><tbody>${
    rows.map(p => `<tr><td style="word-break:break-all">${esc(p.path)}</td><td class="num">${p.hits.toLocaleString()}</td>
      <td>${p.bots.slice(0, 5).map(([b, n]) => `<span class="chip na">${esc(b)} ${n}</span>`).join(' ')}</td>
      <td>${p.errors ? `<span class="chip bad">${p.errors.toLocaleString()}</span>` : '–'}</td></tr>`).join('')}</tbody>` : '<tbody><tr><td class="note">No pages match.</td></tr></tbody>';
}
function logCsv(){
  if (!LOGS) return;
  const q = v => `"${String(v ?? '').replace(/"/g, '""')}"`;
  const lines = [['page', 'requests', 'errors', 'crawlers'].map(q).join(',')].concat(logRows().map(p =>
    [p.path, p.hits, p.errors, p.bots.map(([b, n]) => `${b} ${n}`).join('; ')].map(q).join(',')));
  const blob = new Blob(['\ufeff' + lines.join('\r\n')], {type: 'text/csv;charset=utf-8'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `crawler-visits-${(LOGS.file.name || 'log').replace(/[^\w.-]+/g, '_')}.csv`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

/* ---------------------------------------------------------------- citation insights */
let CITE_RUNS = [], OPPS = [];
const SENT = {positive: ['ok', 'positively'], neutral: ['na', 'neutrally'], negative: ['bad', 'negatively']};
function answerScore(r){
  const b = r.brand || {}; let s = 0;
  if (b.mentioned) s += 40 + (r.sentiment === 'positive' ? 20 : r.sentiment === 'negative' ? 0 : 10);
  if (b.cited){ const k = b.rank || 9; s += k === 1 ? 40 : k === 2 ? 30 : k === 3 ? 20 : 10; }
  return s;
}
function cleanDom(s){ s = String(s || '').trim(); return hostOf(/^https?:\/\//i.test(s) ? s : 'http://' + s); }
function parseComps(list){
  return (list || []).map(e => {
    const m = e.match(/^(.*?)\s*\(([^)]+)\)\s*$/);
    if (m) return {label: e, names: m[1].trim() ? [m[1].trim()] : [], domain: cleanDom(m[2])};
    if (e.includes('.') && !e.includes(' ')) return {label: e, names: [], domain: cleanDom(e)};
    return {label: e, names: [e], domain: ''};
  });
}
function reEsc(s){ return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }
function highlightAnswer(text, d){
  const html = esc(text || '');
  const terms = [];
  (d.brands || []).forEach(n => n && n.length > 1 && terms.push([n, 'me']));
  if (d.domain) terms.push([d.domain, 'me']);
  parseComps(d.competitors).forEach(c => { c.names.forEach(n => n.length > 1 && terms.push([n, 'them'])); if (c.domain) terms.push([c.domain, 'them']); });
  if (!terms.length) return html;
  terms.sort((a, b) => b[0].length - a[0].length);
  const cls = new Map(terms.map(([t, c]) => [esc(t).toLowerCase(), c]));
  const re = new RegExp('(?<![\\w])(' + terms.map(([t]) => reEsc(esc(t))).join('|') + ')(?![\\w])', 'gi');
  return html.replace(re, m => `<mark class="${cls.get(m.toLowerCase()) || 'me'}">${m}</mark>`);
}

function renderCiteInsights(){
  const d = CITE; if (!d) return;
  const ok = d.results.filter(r => !r.error && !r.no_answer);
  const comps = parseComps(d.competitors);
  const compOf = h => comps.find(c => c.domain && domMatch(h, c.domain));
  const hosts = new Map(), opps = new Map();
  ok.forEach(r => {
    const srcs = (r.citations || []).length ? r.citations : (r.text_links || []).map(u => ({url: u, title: ''}));
    const named = (r.competitors || []).filter(x => x.mentioned || x.cited).map(x => x.label);
    const seen = new Set();
    srcs.forEach(c => {
      const h = hostOf(c.url); if (!h) return;
      if (!seen.has(h)){
        seen.add(h);
        const e = hosts.get(h) || {host: h, n: 0, qs: new Set()};
        e.n++; e.qs.add(r.prompt); hosts.set(h, e);
      }
      if (!r.brand.cited && !domMatch(h, d.domain) && !compOf(h)){
        const u = c.url.split('#')[0];
        const o = opps.get(u) || {url: u, title: c.title || '', host: h, n: 0, qs: new Set(), comps: new Set()};
        o.n++; o.qs.add(r.prompt); named.forEach(x => o.comps.add(x));
        if (!o.title && c.title) o.title = c.title;
        opps.set(u, o);
      }
    });
  });
  const hrows = [...hosts.values()].sort((a, b) => b.n - a.n).slice(0, 30);
  $('#citeSources').innerHTML = hrows.length ? `<thead><tr><th>Website</th><th>Cited in</th><th>Whose site</th><th>Example question</th></tr></thead><tbody>${
    hrows.map(e => {
      const mine = domMatch(e.host, d.domain), comp = compOf(e.host);
      return `<tr><td><strong>${esc(e.host)}</strong></td><td class="num">${e.n} of ${ok.length} (${Math.round(e.n / ok.length * 100)}%)</td>
        <td>${mine ? '<span class="chip ok">You</span>' : comp ? `<span class="chip warn">${esc(comp.label)}</span>` : '<span class="chip na">Third party</span>'}</td>
        <td>${esc([...e.qs][0])}${e.qs.size > 1 ? ` <span class="note" style="margin:0">+${e.qs.size - 1} more</span>` : ''}</td></tr>`;
    }).join('')}</tbody>` : '<tbody><tr><td class="note">No sources were returned.</td></tr></tbody>';
  OPPS = [...opps.values()].sort((a, b) => b.n - a.n || b.comps.size - a.comps.size).slice(0, 25);
  $('#citeOpps').innerHTML = OPPS.length ? OPPS.map((o, i) => `<div class="opp">
      <div class="opphead"><div><a href="${esc(o.url)}" target="_blank" rel="noopener"><strong>${esc(o.title || o.url)}</strong></a><span class="sub">${esc(o.host)}</span></div>
      <button class="ghost" data-brief="${i}">Draft outreach</button></div>
      <div class="note" style="margin:4px 0 0">Cited in ${plural(o.n, 'answer')} where you were not cited: ${[...o.qs].map(q => '“' + esc(q) + '”').join(', ')}${o.comps.size ? `. Competitors named there: ${esc([...o.comps].join(', '))}` : ''}.</div>
      <div class="brief hidden" id="brief-${i}"></div></div>`).join('')
    : '<div class="note">No opportunities found: your site was cited wherever sources were given, or the other sources were competitors\' own sites.</div>';
  $$('[data-brief]').forEach(b => b.onclick = () => draftBrief(Number(b.dataset.brief), b));
}

async function draftBrief(i, btn){
  const o = OPPS[i], box = $('#brief-' + i);
  const model = ($$('.cite-model:checked')[0] || {}).value || currentModels()[0];
  if (SETTINGS.key_source === 'none'){ box.classList.remove('hidden'); box.innerHTML = '<div class="note">Add an OpenRouter key first, in <a class="links" href="#/settings">Settings</a>.</div>'; return; }
  btn.disabled = true; box.classList.remove('hidden');
  box.innerHTML = `<div class="note">Reading the page and drafting with ${esc(model)}…</div>`;
  try{
    const r = await post('/api/brief', {url: o.url, title: o.title, domain: CITE.domain, brands: CITE.brands, question: [...o.qs][0], competitors: [...o.comps], model});
    if (r.error) throw new Error(r.error);
    box.innerHTML = `<div class="answertext">${esc(r.brief)}</div><div class="links"><a data-copybrief="1">Copy</a></div>`;
    box.querySelector('[data-copybrief]').onclick = e => navigator.clipboard.writeText(r.brief).then(() => { e.target.textContent = 'Copied'; });
  }catch(e){ box.innerHTML = `<div class="note" style="color:var(--bad)">Could not draft: ${esc(e.message)}</div>`; }
  finally{ btn.disabled = false; }
}

function renderTrend(){
  const box = $('#citeTrend'); if (!box || !CITE) return;
  const runs = CITE_RUNS.filter(s => s.domain === CITE.domain && s.summary && s.summary.score !== null && s.summary.score !== undefined)
    .sort((a, b) => (a.started_at || '').localeCompare(b.started_at || '')).slice(-12);
  if (runs.length < 2){
    box.innerHTML = runs.length ? '<div class="note">Run this test again later to see how the score changes over time.</div>' : '';
    return;
  }
  const last = runs[runs.length - 1], prev = runs[runs.length - 2];
  const delta = last.summary.score - prev.summary.score;
  box.innerHTML = `<div class="subhead">Visibility over time <span class="chip ${delta > 0 ? 'ok' : delta < 0 ? 'bad' : 'na'}">${delta > 0 ? '+' : ''}${delta} since ${esc((prev.started_at || '').slice(0, 10))}</span></div>
    <div class="trendbars">${runs.map(s => `<button class="tbar ${s.id === CITE.id ? 'cur' : ''}" data-run="${esc(s.id)}" title="${esc(s.started_at)}: score ${s.summary.score}, cited in ${s.summary.cited} of ${s.summary.answers} answers"><em>${s.summary.score}</em><span style="height:${Math.max(3, s.summary.score)}%"></span></button>`).join('')}</div>
    <div class="daylabels"><span>${esc((runs[0].started_at || '').slice(0, 10))}</span><span>${esc((last.started_at || '').slice(0, 10))}</span></div>`;
  $$('#citeTrend [data-run]').forEach(b => b.onclick = () => pollCite(b.dataset.run));
}

/* ---------------------------------------------------------------- question ideas */
$('#qOpen').onclick = () => $('#qIdeas').classList.toggle('hidden');
$('#qGen').onclick = async () => {
  const proj = activeProject();
  const dom = $('#citeDomain').value.trim();
  const site = proj ? proj.site : (dom ? 'https://' + dom.replace(/^https?:\/\//, '') : '');
  if (!site){ $('#qStatus').textContent = "Enter your site's domain first."; return; }
  if (SETTINGS.key_source === 'none'){ $('#qStatus').innerHTML = 'Add an OpenRouter key first, in <a class="links" href="#/settings">Settings</a>.'; return; }
  const model = ($$('.cite-model:checked')[0] || {}).value || currentModels()[0];
  $('#qGen').disabled = true;
  $('#qStatus').textContent = `Reading the site and asking ${model} for ideas…`;
  try{
    const r = await post('/api/questions', {site, brands: $('#citeBrand').value, location: $('#citeLocation').value,
      personas: $('#qPersonas').value, count: Number($('#qCount').value), model});
    if (r.error) throw new Error(r.error);
    $('#qList').innerHTML = r.questions.map((q, i) => `<label class="idea"><input type="checkbox" class="q-cb" value="${esc(q.question)}" ${i < 5 ? 'checked' : ''}>
      <span>${esc(q.question)}<span class="chips" style="margin:3px 0 0">${q.persona ? `<span class="chip na">${esc(q.persona)}</span>` : ''}${q.intent ? `<span class="chip na">${esc(q.intent)}</span>` : ''}</span></span></label>`).join('');
    $('#qActions').classList.remove('hidden');
    $('#qSaveProj').classList.toggle('hidden', !proj);
    $('#qStatus').textContent = `${plural(r.questions.length, 'idea')} from ${r.model}. Tick the ones to use.`;
  }catch(e){ $('#qStatus').textContent = 'Could not generate ideas: ' + e.message; }
  finally{ $('#qGen').disabled = false; }
};
function pickedIdeas(){ return $$('.q-cb:checked').map(c => c.value); }
$('#qAdd').onclick = () => {
  const cur = citeLines();
  const add = pickedIdeas().filter(q => !cur.includes(q));
  const all = cur.concat(add);
  $('#citePrompts').value = all.join('\n');
  $('#citePrompts').dispatchEvent(new Event('input'));
  $('#qStatus').textContent = all.length > citeMax()
    ? `Added ${plural(add.length, 'question')}. You now have ${all.length}; a test uses up to ${citeMax()}, so remove some before running.`
    : `Added ${plural(add.length, 'question')}.`;
};
$('#qSaveProj').onclick = async () => {
  const p = activeProject(); if (!p) return;
  const qs = (p.questions || []).concat(pickedIdeas().filter(q => !(p.questions || []).includes(q))).slice(0, citeMax());
  try{
    const r = await post('/api/projects/save', {id: p.id, name: p.name, site: p.site, brands: p.brands, competitors: p.competitors, location: p.location, questions: qs});
    if (r.error) throw new Error(r.error);
    await loadProjects();
    applyProject(PROJECTS.find(x => x.id === p.id), false);
    $('#qStatus').textContent = `Saved to ${p.name}: ${plural(qs.length, 'question')}.`;
  }catch(e){ $('#qStatus').textContent = 'Could not save: ' + e.message; }
};

/* ---------------------------------------------------------------- AI readiness */
let READY = null;
const RSTAT = {pass: ['ok', 'Good'], warn: ['warn', 'Improve'], fail: ['bad', 'Fix']};
$('#readyBtn').onclick = runReady;
$('#readyUrl').addEventListener('keydown', e => { if (e.key === 'Enter') runReady(); });

async function runReady(){
  const url = $('#readyUrl').value.trim();
  if (!url){ $('#readyStatus').textContent = 'Enter a page URL.'; return; }
  store('abvc_ready_url', url);
  $('#readyBtn').disabled = true;
  $('#readyStatus').textContent = 'Fetching the page as GPTBot and reviewing it…';
  try{
    const d = await post('/api/readiness', {url});
    if (d.error){ $('#readyStatus').textContent = d.error; return; }
    READY = d; renderReady();
    $('#readyStatus').textContent = `Reviewed ${d.final_url || d.url} at ${d.checked_at}.`;
  }catch(e){ $('#readyStatus').textContent = 'Review failed: ' + e.message; }
  finally{ $('#readyBtn').disabled = false; }
}

function renderReady(){
  const d = READY, c = d.counts;
  $('#readyResults').classList.remove('hidden');
  $('#readySummary').innerHTML = `<span class="chip ${d.score >= 75 ? 'ok' : d.score >= 50 ? 'warn' : 'bad'}">Readiness ${d.score}/100</span>
    <span class="chip ${c.fail ? 'bad' : 'ok'}">${plural(c.fail, 'thing')} to fix</span>
    <span class="chip ${c.warn ? 'warn' : 'ok'}">${plural(c.warn, 'thing')} to improve</span>
    <span class="chip ok">${c.pass} good</span>`;
  const rank = {fail: 0, warn: 1, pass: 2};
  const cats = [...new Set(d.checks.map(x => x.cat))];
  $('#readyChecks').innerHTML = cats.map(cat => `<div class="rcat"><h3>${esc(cat)}</h3><ul class="issues">${
    d.checks.filter(x => x.cat === cat).sort((a, b) => rank[a.status] - rank[b.status]).map(x =>
      `<li><span class="chip ${RSTAT[x.status][0]}">${RSTAT[x.status][1]}</span><span><strong>${esc(x.label)}</strong><span class="where">${esc(x.detail)}</span></span></li>`).join('')}</ul></div>`).join('');
  $('#readyIntro').innerHTML = d.intro ? `<div class="answertext">${esc(d.intro)}</div>` : '<div class="note" style="margin:0">No opening paragraph was found.</div>';
  $('#readyOutline').innerHTML = d.outline.length
    ? `<ul class="outline">${d.outline.map(o => `<li class="l${o.level}"><span class="chip na">H${o.level}</span><span>${esc(o.text)}</span></li>`).join('')}</ul>`
    : '<div class="note" style="margin:0">No headings were found.</div>';
  const prev = $('#readyModel').value;
  $('#readyModel').innerHTML = currentModels().map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join('');
  if (prev && currentModels().includes(prev)) $('#readyModel').value = prev;
  $('#readyAiOut').innerHTML = '';
}

$('#readyAiBtn').onclick = async () => {
  if (!READY) return;
  if (SETTINGS.key_source === 'none'){ $('#readyAiOut').innerHTML = '<div class="note">Add an OpenRouter key first, in <a class="links" href="#/settings">Settings</a>.</div>'; return; }
  const model = $('#readyModel').value;
  $('#readyAiBtn').disabled = true;
  $('#readyAiOut').innerHTML = `<div class="note">Asking ${esc(model)} for suggestions based on the page text…</div>`;
  try{
    const r = await post('/api/readiness/ai', {url: READY.final_url || READY.url, model});
    if (r.error) throw new Error(r.error);
    $('#readyAiOut').innerHTML = `
      ${r.main_question ? `<div class="subhead">Main question this page should answer</div><p style="margin:0">${esc(r.main_question)}</p>` : ''}
      ${r.bluf ? `<div class="subhead">Suggested opening <a class="links" style="font-weight:400" data-copytext="rBluf">Copy</a></div><div class="answertext" id="rBluf">${esc(r.bluf)}</div>` : ''}
      ${r.suggestions.length ? `<div class="subhead">Suggested changes</div><ul class="issues">${r.suggestions.map(x =>
        `<li><span class="chip warn">Change</span><span><strong>${esc(x.issue)}</strong><span class="where">${esc(x.fix)}</span></span></li>`).join('')}</ul>` : ''}
      ${r.faq.length ? `<div class="subhead">FAQ drafted from the page <a class="links" style="font-weight:400" data-copytext="rFaq">Copy</a></div><div class="answertext" id="rFaq">${esc(r.faq.map(f => 'Q: ' + f.q + '\n' + 'A: ' + f.a).join('\n\n'))}</div>` : ''}
      <div class="note">Drafted by ${esc(r.model)} from the page's own text. Check every fact before publishing.</div>`;
    $$('[data-copytext]').forEach(a => a.onclick = () => navigator.clipboard.writeText($('#' + a.dataset.copytext).textContent).then(() => { a.textContent = 'Copied'; }));
  }catch(e){ $('#readyAiOut').innerHTML = `<div class="note" style="color:var(--bad)">Could not get suggestions: ${esc(e.message)}</div>`; }
  finally{ $('#readyAiBtn').disabled = false; }
};

/* ---------------------------------------------------------------- JavaScript gap */
let JSGAP = null;
$('#jsgapBtn').onclick = runJsgap;
$('#jsgapUrl').addEventListener('keydown', e => { if (e.key === 'Enter') runJsgap(); });

async function runJsgap(){
  const url = $('#jsgapUrl').value.trim();
  if (!url){ $('#jsgapStatus').textContent = 'Enter a page URL.'; return; }
  store('abvc_jsgap_url', url);
  $('#jsgapBtn').disabled = true;
  $('#jsgapStatus').textContent = 'Loading the page in a headless browser and comparing it with the raw HTML… this can take up to a minute.';
  try{
    const d = await post('/api/jsgap', {url});
    if (d.error){ $('#jsgapStatus').textContent = d.error; return; }
    JSGAP = d; renderJsgap();
    $('#jsgapStatus').textContent = `Compared ${d.url} at ${d.checked_at} (browser load ${(d.render_ms / 1000).toFixed(1)} s).`;
  }catch(e){ $('#jsgapStatus').textContent = 'Comparison failed: ' + e.message; }
  finally{ $('#jsgapBtn').disabled = false; }
}

function renderJsgap(){
  const d = JSGAP, r = d.raw, v = d.rendered;
  $('#jsgapResults').classList.remove('hidden');
  const nT = d.js_only_text.length, nN = d.js_only_numbers.length, nL = d.js_only_links.length;
  $('#jsgapSummary').innerHTML = `
    <span class="chip ${d.visible_pct >= 95 ? 'ok' : d.visible_pct >= 70 ? 'warn' : 'bad'}">${d.visible_pct}% of the text is visible without JavaScript</span>
    <span class="chip ${nT ? 'warn' : 'ok'}">${plural(nT, 'text block')} only after JavaScript</span>
    <span class="chip ${nN ? 'bad' : 'ok'}">${plural(nN, 'number')} only after JavaScript</span>
    <span class="chip ${nL ? 'warn' : 'ok'}">${plural(nL, 'link')} added by JavaScript</span>
    ${v.jsonld > r.jsonld ? `<span class="chip bad">${plural(v.jsonld - r.jsonld, 'structured data block')} added by JavaScript</span>` : ''}`;
  const row = (label, a, b, isText) => {
    const diff = String(a) !== String(b);
    return `<tr><td><strong>${esc(label)}</strong></td><td class="${diff ? 'diff' : ''} ${isText ? '' : 'num'}">${esc(a === '' ? '–' : a)}</td><td class="${isText ? '' : 'num'}">${esc(b === '' ? '–' : b)}</td></tr>`;
  };
  $('#jsgapTable').innerHTML = `<thead><tr><th></th><th>Without JavaScript (what AI crawlers get)</th><th>With JavaScript (what visitors see)</th></tr></thead><tbody>
    ${row('Words', r.words.toLocaleString(), v.words.toLocaleString())}
    ${row('Headings', r.headings, v.headings)}
    ${row('Links to this site', r.links, v.links)}
    ${row('Structured data blocks', r.jsonld, v.jsonld)}
    ${row('Title', r.title, v.title, true)}
    ${row('Meta description', r.desc, v.desc, true)}
    ${r.counters.length || v.counters.length ? row('Animated counters', r.counters.join(', '), v.counters.join(', '), true) : ''}
  </tbody>`;
  $('#jsgapNumPanel').classList.toggle('hidden', !nN);
  $('#jsgapNums').innerHTML = `<thead><tr><th>Number</th><th>Where it appears</th></tr></thead><tbody>${
    d.js_only_numbers.map(n => `<tr><td class="num"><strong>${esc(n.number)}</strong></td><td>…${esc(n.context)}…</td></tr>`).join('')}</tbody>`;
  $('#jsgapTextPanel').classList.toggle('hidden', !nT);
  $('#jsgapText').innerHTML = d.js_only_text.map(t => `<li>${esc(t)}</li>`).join('');
  $('#jsgapHeadPanel').classList.toggle('hidden', !d.js_only_headings.length);
  $('#jsgapHeads').innerHTML = d.js_only_headings.map(t => `<li>${esc(t)}</li>`).join('');
  $('#jsgapLinkPanel').classList.toggle('hidden', !nL);
  $('#jsgapLinks').innerHTML = d.js_only_links.map(u => `<li><a href="${esc(u)}" target="_blank" rel="noopener">${esc(u)}</a></li>`).join('');
  $('#jsgapRemovedBox').classList.toggle('hidden', !d.removed_text.length);
  $('#jsgapRemoved').innerHTML = d.removed_text.map(t => `<li>${esc(t)}</li>`).join('');
}

/* ---------------------------------------------------------------- competitor comparison */
let CMP = null;
const CMP_LABELS = [
  ['access', 'AI crawlers allowed (of GPTBot, ClaudeBot, PerplexityBot, OAI-SearchBot, Googlebot)'],
  ['score', 'AI readiness score'], ['words', 'Words readable without JavaScript'], ['opening', 'Opening paragraph'],
  ['schema', 'Structured data'], ['schemaErr', 'Structured data errors'], ['counters', 'Animated counters'],
  ['dated', 'Shows a publish or update date'], ['llms', 'llms.txt'], ['sitemap', 'Sitemap listed in robots.txt'],
  ['speed', 'Response time to GPTBot']];
$('#cmpBtn').onclick = runCompare;
$('#cmpHistory').onchange = async () => {
  const id = $('#cmpHistory').value; if (!id) return;
  try{ const d = await api('/api/compare/get?id=' + encodeURIComponent(id)); if (!d.error){ CMP = d; renderCompare(); $('#cmpStatus').textContent = `Showing the comparison from ${d.checked_at}.`; } }catch(e){}
};
function cmpCompsFromProject(p){ return parseComps(p.competitors || []).filter(c => c.domain).map(c => 'https://' + c.domain + '/'); }

async function runCompare(){
  const site = $('#cmpSite').value.trim();
  const comps = $('#cmpComps').value.split('\n').map(s => s.trim()).filter(Boolean);
  if (!site){ $('#cmpStatus').textContent = 'Enter your page.'; return; }
  if (!comps.length){ $('#cmpStatus').textContent = 'Add at least one competitor page.'; return; }
  if (comps.length > 5){ $('#cmpStatus').textContent = 'Use up to 5 competitors.'; return; }
  store('abvc_cmp_site', site); store('abvc_cmp_comps', comps.join('\n'));
  $('#cmpBtn').disabled = true;
  $('#cmpStatus').textContent = `Checking ${plural(comps.length + 1, 'site')}… this can take up to a minute.`;
  try{
    const d = await post('/api/compare', {site, competitors: comps});
    if (d.error){ $('#cmpStatus').textContent = d.error; return; }
    CMP = d; renderCompare(); loadCmpHistory();
    $('#cmpStatus').textContent = `Compared ${plural(d.sites.length, 'site')} at ${d.checked_at}.`;
  }catch(e){ $('#cmpStatus').textContent = 'Comparison failed: ' + e.message; }
  finally{ $('#cmpBtn').disabled = false; }
}

function cmpMetrics(s){
  if (s.error) return null;
  const blocked = [...new Set([...(s.robots_blocked || []), ...(s.server_blocked || [])])];
  const sc = s.schema || {items: 0, types: [], errors: 0}, ct = s.counters || {total: 0, bad: 0};
  return {
    access: {text: blocked.length ? `${5 - blocked.length} of 5 (blocked: ${blocked.join(', ')})` : '5 of 5', v: 5 - blocked.length},
    score: {text: `${s.score}/100`, v: s.score},
    words: {text: (s.words || 0).toLocaleString(), v: s.words || 0},
    opening: {text: s.opening === 'pass' ? 'Direct answer' : s.opening === 'warn' ? 'Needs work' : 'Missing', v: s.opening === 'pass' ? 2 : s.opening === 'warn' ? 1 : 0},
    schema: {text: sc.items ? `${plural(sc.items, 'item')}: ${sc.types.join(', ')}` : 'None', v: sc.items ? 1 : 0},
    schemaErr: {text: sc.items ? String(sc.errors) : '–', v: sc.items ? -sc.errors : null},
    counters: {text: ct.total ? (ct.bad ? `${ct.bad} of ${ct.total} stuck at start` : `${ct.total} show final values`) : 'None', v: ct.total ? -ct.bad : null},
    dated: {text: s.dated ? 'Yes' : 'No', v: s.dated ? 1 : 0},
    llms: {text: s.llms ? 'Yes' : 'No', v: s.llms ? 1 : 0},
    sitemap: {text: s.sitemap ? 'Yes' : 'No', v: s.sitemap ? 1 : 0},
    speed: {text: s.ms == null ? '–' : s.ms < 1000 ? s.ms + ' ms' : (s.ms / 1000).toFixed(1) + ' s', v: s.ms != null ? -Math.round(s.ms / 100) : null},
  };
}

function renderCompare(){
  const d = CMP;
  $('#cmpResults').classList.remove('hidden');
  const ms = d.sites.map(cmpMetrics);
  const head = `<thead><tr><th>Check</th>${d.sites.map(s => `<th>${s.you ? '<span class="chip ok">You</span> ' : ''}<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.host)}</a></th>`).join('')}</tr></thead>`;
  const errRow = d.sites.some(s => s.error)
    ? `<tr><td>Could not check</td>${d.sites.map(s => `<td>${s.error ? `<span class="chip bad" style="white-space:normal">${esc(s.error)}</span>` : ''}</td>`).join('')}</tr>` : '';
  const rows = CMP_LABELS.map(([key, label]) => {
    const vals = ms.map(m => m && m[key] && m[key].v !== null ? m[key].v : null).filter(v => v !== null);
    const best = Math.max(...vals), worst = Math.min(...vals);
    return `<tr><td>${esc(label)}</td>${ms.map(m => {
      if (!m) return '<td>–</td>';
      const c = m[key], cls = c.v === null || best === worst ? '' : c.v === best ? 'best' : c.v === worst ? 'worst' : '';
      return `<td class="${cls}">${esc(c.text)}</td>`;
    }).join('')}</tr>`;
  }).join('');
  $('#cmpTable').innerHTML = head + '<tbody>' + errRow + rows + '</tbody>';
  const mine = ms[0], ahead = [];
  if (mine){
    CMP_LABELS.forEach(([key, label]) => {
      if (mine[key].v === null) return;
      const better = d.sites.map((s, i) => [s, ms[i]]).slice(1).filter(([s, m]) => m && m[key].v !== null && m[key].v > mine[key].v);
      if (better.length) ahead.push(`<li><span class="chip warn">Behind</span><span><strong>${esc(label)}</strong><span class="where">You: ${esc(mine[key].text)}. ${better.map(([s, m]) => `${esc(s.host)}: ${esc(m[key].text)}`).join('; ')}.</span></span></li>`);
    });
  }
  $('#cmpAhead').innerHTML = !mine ? '<li><span class="chip bad">Error</span><span>Your page could not be checked, see the table below.</span></li>'
    : ahead.length ? ahead.join('') : '<li><span class="chip ok">Ahead</span><span>You match or beat every competitor on these checks.</span></li>';
}

async function loadCmpHistory(){
  try{
    const d = await api('/api/compare/list');
    const items = (d.runs || []).filter(s => belongsToProject(s.site));
    const cur = CMP ? CMP.id : '';
    $('#cmpHistory').innerHTML = (items.length ? '<option value="">Choose a comparison…</option>' : '<option value="">None yet</option>') + items.map(s =>
      `<option value="${esc(s.id)}" ${s.id === cur ? 'selected' : ''}>${esc(s.host)}, ${esc((s.checked_at || '').slice(0, 16))}, ${plural(s.count, 'site')}</option>`).join('');
  }catch(e){}
}

/* ---------------------------------------------------------------- client reports */
const REP_LABELS = [['cite', 'Visibility in AI answers'], ['traffic', 'AI traffic'], ['reviews', 'Reviews'],
  ['access', 'AI crawler access'], ['readiness', 'AI readiness'], ['scan', 'Site scan'], ['speed', 'Page speed'],
  ['compare', 'Competitors'], ['tasks', 'Work plan'], ['monitor', 'Monitoring history']];
const REP_OLD = ['access', 'readiness', 'scan', 'cite', 'compare', 'monitor'];
let REP_SECS = REP_LABELS.map(x => x[0]);
async function renderReportsPage(){
  if (activeProject()){
    try{ const d = await api('/api/projects'); if (d.projects) PROJECTS = d.projects; }catch(e){}
  }
  const p = activeProject();
  $('#repEmpty').classList.toggle('hidden', !!p);
  $('#repMain').classList.toggle('hidden', !p);
  if (!p) return;
  $('#repClient').textContent = p.name;
  const s = p.latest && p.latest.scan, c = p.latest && p.latest.cite, m = p.monitor || {};
  const prefs = p.report_prefs || {};
  const avail = {
    access: 'Checked fresh when the report is created.',
    readiness: 'Checked fresh for the pages listed.',
    scan: s ? `Latest scan from ${(s.started_at || '').slice(0, 10)}.` : 'No scan yet; run one on Site scan.',
    cite: c ? `Latest citation test from ${(c.started_at || '').slice(0, 10)}.` : 'No test yet; run one on AI citations.',
    compare: 'The latest comparison for this client, if there is one.',
    monitor: (m.last_run ? `Latest check ${m.last_run.slice(0, 10)}.` : 'Monitoring has not run yet.') + ' Full reports only.',
    traffic: p.ga4_property || p.gsc_site ? 'The latest refresh on AI traffic.' : 'Link Google Analytics on AI traffic first.',
    reviews: 'The latest review check, if there is one.',
    speed: 'Mobile score from the latest dashboard refresh, or measured when the report is created.',
    tasks: 'What was completed since the last report, what is in progress and what is next.',
  };
  if ($('#repMain').dataset.loaded !== p.id){
    $('#repTitle').value = prefs.title || 'AI visibility report';
    $('#repDetail').value = prefs.detail || 'full';
    $('#repPages').value = (prefs.pages && prefs.pages.length ? prefs.pages : [p.site]).join('\n');
    $('#repNext').value = prefs.next_steps || '';
    $('#repNotes').value = '';
    REP_SECS = prefs.sections ? prefs.sections.concat(REP_LABELS.map(x => x[0]).filter(k => !(prefs.known || REP_OLD).includes(k))) : REP_LABELS.map(x => x[0]);
    $('#repMain').dataset.loaded = p.id;
    $('#repStatus').textContent = '';
  }
  $('#repSections').innerHTML = REP_LABELS.map(([k, label]) => `<label><input type="checkbox" class="rep-sec" value="${k}" ${REP_SECS.includes(k) ? 'checked' : ''}>
    <span><strong>${esc(label)}</strong><span class="where">${esc(avail[k])}</span></span></label>`).join('');
  $$('.rep-sec').forEach(cb => cb.onchange = () => { REP_SECS = $$('.rep-sec:checked').map(x => x.value); });
  $('#repBrandNote').innerHTML = SETTINGS.agency_name ? `Branded as ${esc(SETTINGS.agency_name)}.` : 'Add your agency name in <a class="links" href="#/settings">Settings</a> to brand reports.';
  loadReports();
  loadPortalUsers();
}

async function loadReports(){
  const p = activeProject(); if (!p) return;
  try{
    const d = await api('/api/reports?project=' + encodeURIComponent(p.id));
    const rows = d.reports || [];
    $('#repList').innerHTML = rows.length ? `<thead><tr><th>Created</th><th>Report</th><th></th></tr></thead><tbody>${rows.map(r => {
      const has = r.has || {};
      const parts = r.sections ? r.sections.map(k => (REP_LABELS.find(x => x[0] === k) || [k, k])[1]) :
        [has.access && 'AI crawler access', has.readiness && 'AI readiness', has.scan && 'Site scan', has.cite && 'Visibility in AI answers', has.compare && 'Competitors'].filter(Boolean);
      return `<tr><td class="num">${esc(r.created_at.slice(0, 16))}</td><td><strong>${esc(r.title || 'AI visibility report')}</strong>
        ${r.detail === 'summary' ? '<span class="chip na">Summary</span>' : '<span class="chip na">Full</span>'}<span class="sub">${esc(parts.join(', '))}</span></td>
        <td><div class="row" style="gap:12px">
          <a class="links" style="margin:0" href="/r/${esc(r.id)}" target="_blank" rel="noopener">Open</a>
          <a class="links" style="margin:0" href="/r/${esc(r.id)}.pdf">Download PDF</a>
          <a class="links" style="margin:0" data-copylink="${esc(r.id)}">Copy link</a>
          <a class="links" style="margin:0;color:var(--bad)" data-delrep="${esc(r.id)}">Delete</a></div></td></tr>`;
    }).join('')}</tbody>` : '<tbody><tr><td class="note">No reports yet for this client.</td></tr></tbody>';
    $$('[data-copylink]').forEach(a => a.onclick = () => navigator.clipboard.writeText(location.origin + '/r/' + a.dataset.copylink).then(() => { a.textContent = 'Copied'; }));
    $$('[data-delrep]').forEach(a => a.onclick = async () => {
      if (!confirm('Delete this report? Its link will stop working.')) return;
      try{ await post('/api/reports/delete', {id: a.dataset.delrep}); }catch(e){}
      loadReports();
    });
  }catch(e){}
}

$('#repBtn').onclick = async () => {
  const p = activeProject(); if (!p) return;
  $('#repBtn').disabled = true;
  const sections = $$('.rep-sec:checked').map(x => x.value);
  const pages = $('#repPages').value.split('\n').map(x => x.trim()).filter(Boolean);
  if (!sections.length){ $('#repStatus').textContent = 'Choose at least one section.'; $('#repBtn').disabled = false; return; }
  if (pages.length > 3){ $('#repStatus').textContent = 'List up to 3 pages to review.'; $('#repBtn').disabled = false; return; }
  $('#repStatus').textContent = sections.includes('readiness') ? `Checking crawler access and ${plural(Math.max(1, pages.length), 'page')}, then building the report…` : 'Building the report…';
  try{
    const d = await post('/api/report', {project_id: p.id, notes: $('#repNotes').value, next_steps: $('#repNext').value,
      title: $('#repTitle').value, detail: $('#repDetail').value, sections, pages});
    if (d.error){ $('#repStatus').textContent = d.error; return; }
    $('#repStatus').innerHTML = `Report created. <a class="links" href="/r/${esc(d.id)}" target="_blank" rel="noopener">Open it</a> or <a class="links" href="/r/${esc(d.id)}.pdf">download the PDF</a>.`;
    loadReports();
  }catch(e){ $('#repStatus').textContent = 'Could not create the report: ' + e.message; }
  finally{ $('#repBtn').disabled = false; }
};

$('#saveBrand').onclick = async () => {
  try{
    const s = await post('/api/settings', {agency_name: $('#agencyName').value, agency_contact: $('#agencyContact').value});
    if (s.error){ $('#brandNote').textContent = s.error; return; }
    applySettings(s);
    $('#brandNote').textContent = 'Saved.';
  }catch(e){ $('#brandNote').textContent = 'Could not save: ' + e.message; }
};

/* ---------------------------------------------------------------- monitoring */
let MON = null, monTimer = null;
function fmtWhen(ts){
  if (!ts) return '–';
  const d = new Date(ts * 1000);
  return d.toLocaleString(undefined, {month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit'});
}
async function renderMonitorPage(){
  clearTimeout(monTimer);
  try{ MON = await api('/api/monitor'); }catch(e){ return; }
  const smtp = MON.smtp || {};
  $('#monSmtp').innerHTML = smtp.ready
    ? `Alerts are sent from ${esc(smtp.from)} through ${esc(smtp.host)}.`
    : '<span class="chip warn">Email is not set up</span> Add your mail server in <a class="links" href="#/settings">Settings</a> so alerts can be sent.';
  const activeId = $('#projectSel').value;
  $('#monAll').innerHTML = MON.projects.length ? `<thead><tr><th>Client</th><th>Schedule</th><th>Checks</th><th>Last check</th><th>Next check</th><th>Last result</th><th></th></tr></thead><tbody>${
    MON.projects.map(p => {
      const m = p.monitor;
      const res = p.running ? `<span class="chip na">${esc(p.running)}…</span>`
        : !m.last_summary ? '–' : `<span class="chip ${/problem/.test(m.last_summary) ? 'bad' : m.last_summary === 'First check' ? 'na' : 'ok'}">${esc(m.last_summary)}</span>`;
      const checks = ['Access, homepage'].concat(m.scan ? ['site scan'] : [], m.cite ? ['AI answers'] : [], m.dashboard !== false ? ['scores and tasks'] : [],
        m.traffic !== false ? ['AI traffic'] : [], m.reviews ? ['reviews'] : []).join(', ');
      return `<tr class="${p.id === activeId ? 'cur' : ''}"><td><strong>${esc(p.name)}</strong><span class="sub">${esc(hostOf(p.site) || p.site)}</span></td>
        <td>${m.enabled ? (m.frequency === 'daily' ? 'Every day' : 'Every week') : '<span class="note" style="margin:0">Off</span>'}</td>
        <td class="monchecks">${m.enabled ? esc(checks) : '–'}</td>
        <td class="num">${esc(m.last_run ? m.last_run.slice(0, 16) : '–')}</td>
        <td class="num">${m.enabled ? esc(fmtWhen(m.next_run)) : '–'}</td><td>${res}</td>
        <td class="acts" style="white-space:nowrap"><button class="ghost" style="min-height:32px;padding:4px 10px" data-monrun="${esc(p.id)}" ${p.running ? 'disabled' : ''}>Run now</button>
          <a class="links" style="margin:0 0 0 8px" data-monset="${esc(p.id)}">Settings</a></td></tr>`;
    }).join('')}</tbody>` : '<tbody><tr><td class="note">No clients yet.</td></tr></tbody>';
  $$('[data-monset]').forEach(a => a.onclick = () => {
    const pr = PROJECTS.find(x => x.id === a.dataset.monset);
    if (pr && pr.id !== $('#projectSel').value) applyProject(pr, true);
    renderMonitorPage().then(() => $('#monMain').scrollIntoView({block: 'start', behavior: 'smooth'}));
  });
  $$('[data-monrun]').forEach(b => b.onclick = async () => {
    b.disabled = true;
    const r = await post('/api/monitor/run', {project_id: b.dataset.monrun});
    if (r.error){ b.disabled = false; alert(r.error); return; }
    setTimeout(renderMonitorPage, 800);
  });
  const p = activeProject();
  $('#monEmpty').classList.toggle('hidden', !!p);
  $('#monMain').classList.toggle('hidden', !p);
  if (!p) return;
  const row = MON.projects.find(x => x.id === p.id);
  const m = row ? row.monitor : {};
  $('#monClient').textContent = p.name;
  if (!$('#monMain').dataset.loaded || $('#monMain').dataset.loaded !== p.id){
    $('#monEnabled').checked = !!m.enabled;
    $('#monFreq').value = m.frequency || 'weekly';
    $('#monScan').checked = m.scan !== false;
    $('#monLimit').value = String(m.scan_limit || 50);
    $('#monCite').checked = !!m.cite;
    $('#monDash').checked = m.dashboard !== false; $('#monTraffic').checked = m.traffic !== false; $('#monReviews').checked = !!m.reviews;
    $('#monEmails').value = m.emails || '';
    $('#monNotify').value = m.notify || 'changes';
    $('#monMain').dataset.loaded = p.id;
    $('#monStatus').textContent = '';
  }
  loadMonRuns(p.id, row && row.running);
}

async function loadMonRuns(pid, running){
  try{
    const d = await api('/api/monitor/runs?project=' + encodeURIComponent(pid));
    const busy = d.running || running;
    const kinds = {worse: ['bad', 'Worse'], better: ['ok', 'Better'], same: ['na', 'Same'], info: ['na', 'Note']};
    $('#monRuns').innerHTML = (busy ? `<div class="status" style="margin:0 0 10px">Checking now: ${esc(busy)}…</div>` : '') + (d.runs.length ? d.runs.map(r => {
      const nWorse = r.changes.filter(c => c.kind === 'worse').length;
      const first = r.changes.length && r.changes[0].text.startsWith('First check');
      return `<details class="bot"${r === d.runs[0] ? ' open' : ''}><summary><span>${esc(r.at.slice(0, 16))}</span>
        <span class="chip ${nWorse ? 'bad' : first ? 'na' : 'ok'}">${nWorse ? plural(nWorse, 'problem') : first ? 'Starting point' : 'No new problems'}</span>
        <span class="note" style="margin:0;font-weight:400">${esc(r.summary || '')}</span></summary>
        <div class="dbody"><ul class="issues">${r.changes.map(c => `<li><span class="chip ${kinds[c.kind][0]}">${kinds[c.kind][1]}</span><span>${esc(c.text)}</span></li>`).join('')}
        ${r.errors.map(e => `<li><span class="chip warn">Note</span><span>${esc(e)}</span></li>`).join('')}</ul>
        <div class="note">Took ${r.secs} s. ${r.email ? 'Email: ' + esc(r.email) + '.' : 'No email addresses set.'}</div></div></details>`;
    }).join('') : (busy ? '' : '<div class="note" style="margin:0">No checks yet. Turn monitoring on, or run a check now.</div>'));
    if (busy && location.hash === '#/monitor' && activeProject() && activeProject().id === pid) monTimer = setTimeout(renderMonitorPage, 5000);
  }catch(e){}
}

$('#monSave').onclick = async () => {
  const p = activeProject(); if (!p) return;
  $('#monSave').disabled = true;
  try{
    const d = await post('/api/monitor/save', {project_id: p.id, enabled: $('#monEnabled').checked, frequency: $('#monFreq').value,
      scan: $('#monScan').checked, scan_limit: Number($('#monLimit').value), cite: $('#monCite').checked,
      dashboard: $('#monDash').checked, traffic: $('#monTraffic').checked, reviews: $('#monReviews').checked,
      emails: $('#monEmails').value, notify: $('#monNotify').value});
    if (d.error){ $('#monStatus').textContent = d.error; return; }
    $('#monStatus').textContent = d.monitor.enabled
      ? `Saved. The first check starts within a few minutes, then ${d.monitor.frequency === 'daily' ? 'every day' : 'every week'}.` + (d.smtp_ready ? '' : ' Email is not set up yet, so alerts cannot be sent until you add it in Settings.')
      : 'Saved. Automatic checks are off for this client.';
    renderMonitorPage();
  }catch(e){ $('#monStatus').textContent = 'Could not save: ' + e.message; }
  finally{ $('#monSave').disabled = false; }
};
$('#monRun').onclick = async () => {
  const p = activeProject(); if (!p) return;
  try{
    const d = await post('/api/monitor/run', {project_id: p.id});
    if (d.error){ $('#monStatus').textContent = d.error; return; }
    $('#monStatus').textContent = 'Check started. Results appear below when it finishes; a site scan can take a few minutes.';
    setTimeout(renderMonitorPage, 800);
  }catch(e){ $('#monStatus').textContent = 'Could not start: ' + e.message; }
};

function smtpPayload(){
  return {host: $('#smtpHost').value, port: $('#smtpPort').value, security: $('#smtpSec').value, user: $('#smtpUser').value,
          from: $('#smtpFrom').value, password: $('#smtpPass').value};
}
$('#saveSmtp').onclick = async () => {
  try{
    const s = await post('/api/settings', {smtp: smtpPayload()});
    if (s.error){ $('#smtpNote').textContent = s.error; return; }
    $('#smtpPass').value = ''; applySettings(s);
    $('#smtpNote').textContent = 'Saved.';
  }catch(e){ $('#smtpNote').textContent = 'Could not save: ' + e.message; }
};
$('#testSmtp').onclick = async () => {
  $('#testSmtp').disabled = true;
  $('#smtpNote').textContent = 'Saving and sending…';
  try{
    const s = await post('/api/settings', {smtp: smtpPayload()});
    if (!s.error){ $('#smtpPass').value = ''; applySettings(s); }
    const d = await post('/api/email/test', {to: $('#smtpTestTo').value});
    $('#smtpNote').textContent = d.error ? d.error : `Test email sent to ${d.to.join(', ')}. Check the inbox (and the spam folder).`;
  }catch(e){ $('#smtpNote').textContent = 'Could not send: ' + e.message; }
  finally{ $('#testSmtp').disabled = false; }
};

/* ---------------------------------------------------------------- client portal (agency side) */
async function loadPortalUsers(){
  const p = activeProject(); if (!p) return;
  $('#portalUrl').textContent = location.origin + '/portal';
  $('#portalPreview').href = '/portal?preview=' + encodeURIComponent(p.id);
  try{
    const d = await api('/api/portal/users?project=' + encodeURIComponent(p.id));
    const rows = d.users || [];
    $('#portalUsers').innerHTML = rows.length ? `<thead><tr><th>Name</th><th>Email</th><th>Last sign-in</th><th>Status</th><th></th></tr></thead><tbody>${rows.map(u => `<tr>
      <td><strong>${esc(u.name)}</strong></td><td>${esc(u.email)}</td><td class="num">${esc(u.last_login ? u.last_login.slice(0, 16) : 'Never')}</td>
      <td>${u.disabled ? '<span class="chip na">Disabled</span>' : '<span class="chip ok">Active</span>'}</td>
      <td><div class="row" style="gap:12px">
        <a class="links" style="margin:0" data-pureset="${esc(u.id)}" data-email="${esc(u.email)}">New password</a>
        <a class="links" style="margin:0" data-pudis="${esc(u.id)}" data-v="${u.disabled ? '0' : '1'}">${u.disabled ? 'Enable' : 'Disable'}</a>
        <a class="links" style="margin:0;color:var(--bad)" data-pudel="${esc(u.id)}">Delete</a></div></td></tr>`).join('')}</tbody>`
      : '<tbody><tr><td class="note">No client logins yet.</td></tr></tbody>';
    $$('[data-pureset]').forEach(a => a.onclick = async () => {
      if (!confirm(`Create a new password for ${a.dataset.email}? The old one stops working and they are signed out.`)) return;
      const r = await post('/api/portal/users/reset', {id: a.dataset.pureset});
      if (r.error){ $('#puStatus').textContent = r.error; return; }
      showPortalPassword(r.user.email, r.password); loadPortalUsers();
    });
    $$('[data-pudis]').forEach(a => a.onclick = async () => {
      await post('/api/portal/users/disable', {id: a.dataset.pudis, disabled: a.dataset.v === '1'});
      loadPortalUsers();
    });
    $$('[data-pudel]').forEach(a => a.onclick = async () => {
      if (!confirm('Delete this client login?')) return;
      await post('/api/portal/users/delete', {id: a.dataset.pudel});
      loadPortalUsers();
    });
  }catch(e){}
}
function showPortalPassword(email, pw){
  $('#puStatus').innerHTML = `Password for ${esc(email)}: <code id="puPw">${esc(pw)}</code> <a class="links" id="puPwCopy">Copy</a><br>
    <span class="note" style="margin:0">Send it to the client privately, with the portal address. It won't be shown again; use “New password” if it's lost.</span>`;
  $('#puPwCopy').onclick = () => navigator.clipboard.writeText(pw).then(() => { $('#puPwCopy').textContent = 'Copied'; });
}
$('#puAdd').onclick = async () => {
  const p = activeProject(); if (!p) return;
  $('#puAdd').disabled = true;
  try{
    const r = await post('/api/portal/users/add', {project_id: p.id, name: $('#puName').value, email: $('#puEmail').value});
    if (r.error){ $('#puStatus').textContent = r.error; return; }
    $('#puName').value = ''; $('#puEmail').value = '';
    showPortalPassword(r.user.email, r.password);
    loadPortalUsers();
  }catch(e){ $('#puStatus').textContent = 'Could not add the login: ' + e.message; }
  finally{ $('#puAdd').disabled = false; }
};
$('#portalCopy').onclick = () => navigator.clipboard.writeText($('#portalUrl').textContent).then(() => { $('#portalCopy').textContent = 'Copied'; });

/* ---------------------------------------------------------------- brand logos */
function renderLogos(s){
  const lg = (s && s.logo) || {};
  $('#lpLight').innerHTML = lg.light ? `<img src="/brand/logo-light?v=${lg.v}" alt="Logo for light backgrounds">` : '<span class="note">No logo yet</span>';
  $('#lpDark').innerHTML = lg.dark ? `<img src="/brand/logo-dark?v=${lg.v}" alt="Logo for dark backgrounds">` : '<span class="note">No logo yet</span>';
  $('#rmLight').classList.toggle('hidden', !lg.light);
  $('#rmDark').classList.toggle('hidden', !lg.dark);
}
function refreshSidebarLogo(v){
  const a = $('.nav .brand');
  a.classList.remove('has-logo');
  const old = $('#brandPic'); if (old) old.remove();
  const pic = document.createElement('picture');
  pic.id = 'brandPic';
  pic.innerHTML = `<source srcset="/brand/logo-dark?v=${v}" media="(prefers-color-scheme: dark)"><img id="brandLogo" alt="The Clay Media">`;
  const img = pic.querySelector('img');
  img.onload = () => a.classList.add('has-logo');
  img.onerror = () => pic.remove();
  img.src = '/brand/logo-light?v=' + v;
  a.prepend(pic);
}
async function uploadLogo(variant, input){
  const f = input.files[0]; if (!f) return;
  if (f.size > 1024 * 1024){ $('#logoNote').textContent = 'That file is larger than 1 MB.'; input.value = ''; return; }
  $('#logoNote').textContent = 'Uploading…';
  try{
    const r = await fetch('/api/brand/logo/' + variant, {method: 'POST', headers: {'Content-Type': f.type || 'application/octet-stream'}, body: f});
    if (r.status === 401){ location.href = '/login'; return; }
    const d = await r.json();
    if (d.error){ $('#logoNote').textContent = d.error; return; }
    applySettings(d); refreshSidebarLogo(d.logo.v);
    $('#logoNote').textContent = 'Logo saved.';
  }catch(e){ $('#logoNote').textContent = 'Upload failed: ' + e.message; }
  finally{ input.value = ''; }
}
async function removeLogo(variant){
  if (!confirm('Remove this logo?')) return;
  const d = await post('/api/brand/logo-delete', {variant});
  if (!d.error){ applySettings(d); refreshSidebarLogo(d.logo.v); $('#logoNote').textContent = 'Logo removed.'; }
}
$('#logoLight').onchange = () => uploadLogo('light', $('#logoLight'));
$('#logoDark').onchange = () => uploadLogo('dark', $('#logoDark'));
$('#rmLight').onclick = () => removeLogo('light');
$('#rmDark').onclick = () => removeLogo('dark');

/* ---------------------------------------------------------------- site scan size */
function scanMax(){ return (SETTINGS && SETTINGS.scan_max) || 2000; }
function scanEstimate(){
  const max = scanMax();
  $('#scanLimit').max = String(max);
  const n = Math.round(Number($('#scanLimit').value) || 0);
  let t = `Checks up to ${max.toLocaleString()} pages, 4 at a time, so the site's server isn't overloaded.`;
  if (n > max || n < 1) t = `Choose between 1 and ${max.toLocaleString()} pages.`;
  else if (n > 200){
    const lo = Math.max(2, Math.round(n * 0.4 / 60)), hi = Math.max(lo + 1, Math.round(n * 0.9 / 60));
    t = `A ${n.toLocaleString()}-page scan takes about ${lo} to ${hi} minutes. You can leave this page; the scan keeps running.`;
  }
  $('#scanEst').textContent = t;
}
$('#scanLimit').addEventListener('input', () => { store('abvc_scan_limit', $('#scanLimit').value); scanEstimate(); });

/* ---------------------------------------------------------------- answer audit */
const AIO_ID = 'google/ai-overviews';
const DFS_ENGINES = [['chatgpt/app', 'ChatGPT (app)', true], ['gemini/app', 'Gemini (app)', true], [AIO_ID, 'Google AI Overviews', true], ['google/ai-mode', 'Google AI Mode', false]];
const isDfs = m => DFS_ENGINES.some(e => e[0] === m);
function engineLabel(m){
  const e = DFS_ENGINES.find(x => x[0] === m); if (e) return e[1];
  const words = String(m).split('/').pop().split(':')[0].split(/[-_ ]+/).filter(Boolean)
    .map(w => ['gpt', 'ai', 'r1', 'v3'].includes(w.toLowerCase()) ? w.toUpperCase() : w);
  const out = words.join(' ') || String(m);
  return out.charAt(0).toUpperCase() + out.slice(1);
}
function citeMax(){ return (SETTINGS && SETTINGS.cite_max) || 200; }
function entKey(s){
  return String(s || '').toLowerCase().replace(/&/g, ' and ')
    .replace(/\b(inc|llc|l\.?p|ltd|limited|corp|corporation|co|company|plc|group|holdings|the|bdc)\b\.?/g, ' ')
    .replace(/[^a-z0-9 ]+/g, ' ').replace(/\s+/g, ' ').trim();
}
function isBrandName(n, d){
  const k = entKey(n), flat = k.replace(/ /g, '');
  const keys = (d.brands || []).map(entKey).filter(Boolean);
  if (keys.some(kk => kk === k || (Math.min(kk.length, k.length) >= 4 && (kk.includes(k) || k.includes(kk))))) return true;
  const stem = (d.domain || '').split('.')[0];
  return stem.length >= 4 && flat.length >= 4 && (flat.includes(stem) || stem.includes(flat));
}
function bars(rows){
  const max = Math.max(1, ...rows.map(r => r[1]));
  return rows.map(([name, v, me]) => `<div class="br${me ? ' me' : ''}"><span title="${esc(name)}">${esc(name)}</span><div class="bt"><i style="width:${Math.round(v / max * 100)}%"></i></div><b>${v}</b></div>`).join('');
}
function renderCiteAudit(){
  const d = CITE;
  const ok = d.results.filter(r => !r.error && !r.no_answer);
  $('#citeAuditPanel').classList.toggle('hidden', !ok.length);
  if (!ok.length) return;
  const byq = new Map();
  ok.forEach(r => { if (!byq.has(r.prompt)) byq.set(r.prompt, []); byq.get(r.prompt).push(r); });
  const qs = [...byq.values()];
  const namedQ = qs.filter(rs => rs.some(r => r.brand.mentioned)).length;
  const withPos = ok.filter(r => r.entities);
  const top3Q = qs.filter(rs => rs.some(r => r.brand.pos && r.brand.pos <= 3)).length;
  const best = withPos.filter(r => r.brand.pos).sort((a, b) => a.brand.pos - b.brand.pos)[0];
  const namedA = ok.filter(r => r.brand.mentioned).length;
  const noAio = d.results.filter(r => r.no_answer).length;
  const kpi = (big, small) => `<div class="akpi"><b>${esc(big)}</b><span>${esc(small)}</span></div>`;
  $('#citeAuditKpis').innerHTML = kpi(`${namedQ} of ${byq.size}`, 'questions where at least one engine names you')
    + (withPos.length ? kpi(String(top3Q), `question${top3Q === 1 ? '' : 's'} with you in a top 3` + (best ? ` (best: #${best.brand.pos} on ${engineLabel(best.model)}, “${best.prompt}”)` : '')) : '')
    + kpi(`${namedA} of ${ok.length}`, 'answers that name you' + (noAio ? ` (${noAio} Google search${noAio === 1 ? '' : 'es'} showed no AI Overview)` : ''));
  if (withPos.length){
    const counts = new Map();
    withPos.forEach(r => r.entities.forEach(n => {
      if (isBrandName(n, d)) return;
      const k = entKey(n); if (!k) return;
      const e = counts.get(k) || {name: n, qs: new Set()}; e.qs.add(r.prompt); counts.set(k, e);
    }));
    const top = [...counts.values()].sort((a, b) => b.qs.size - a.qs.size).slice(0, 10).map(e => [e.name, e.qs.size, false]);
    $('#citeInstead').innerHTML = bars(top.concat([[`${d.domain} (you)`, namedQ, true]]).sort((a, b) => b[1] - a[1]));
  } else {
    $('#citeInstead').innerHTML = ok.some(r => r.pos_error)
      ? `<div class="note" style="margin:0">Positions could not be found: the helper model (${esc((SETTINGS && SETTINGS.helper_model) || 'the first model in your list')}) did not give a usable answer. Check it in Settings and run the test again.</div>`
      : '<div class="note" style="margin:0">Turn on “Find where each answer places you” before the next test to see who AI names instead.</div>';
  }
  $('#citeByEngine').innerHTML = bars(d.models.map(m => {
    const rs = ok.filter(r => r.model === m);
    return [`${engineLabel(m)} (of ${rs.length})`, rs.filter(r => r.brand.mentioned).length, false];
  }));
  const pj = activeProject();
  const stageOf = new Map(((pj && hostOf(pj.site) === d.domain && pj.prompts) || []).filter(x => x.stage).map(x => [x.text, x.stage]));
  const stRows = ['top', 'middle', 'bottom'].map(st => {
    const qs2 = [...byq.entries()].filter(([q]) => stageOf.get(q) === st);
    return [`${STAGE_LABELS[st]} (of ${qs2.length})`, qs2.filter(([, rs]) => rs.some(r => r.brand.mentioned)).length, false, qs2.length];
  }).filter(r => r[3]);
  ['#citeStageHead', '#citeStageNote'].forEach(s => $(s).classList.toggle('hidden', !stRows.length));
  $('#citeStages').innerHTML = stRows.length ? bars(stRows.map(r => r.slice(0, 3))) : '';
  const comps = (ok.find(r => r.competitors) || {competitors: []}).competitors.map(c => c.label);
  const peerRows = comps.map((label, i) => [label, ok.filter(r => ((r.competitors || [])[i] || {}).mentioned).length, false]);
  $('#citePeers').innerHTML = comps.length ? bars(peerRows.concat([[`${d.domain} (you)`, namedA, true]]).sort((a, b) => b[1] - a[1]))
    : '<div class="note" style="margin:0">Add competitors to the client or the form to compare.</div>';
}

$('#saveDfs').onclick = async () => {
  try{
    const s = await post('/api/settings', {dataforseo: {login: $('#dfsLogin').value, password: $('#dfsPass').value, location: $('#dfsLoc').value}});
    if (s.error){ $('#dfsNote').textContent = s.error; return; }
    $('#dfsPass').value = ''; applySettings(s);
    $('#dfsNote').textContent = 'Saved.';
  }catch(e){ $('#dfsNote').textContent = 'Could not save: ' + e.message; }
};
$('#testDfs').onclick = async () => {
  $('#testDfs').disabled = true; $('#dfsNote').textContent = 'Saving and checking…';
  try{
    const s = await post('/api/settings', {dataforseo: {login: $('#dfsLogin').value, password: $('#dfsPass').value, location: $('#dfsLoc').value}});
    if (!s.error){ $('#dfsPass').value = ''; applySettings(s); }
    const d = await post('/api/dataforseo/check', {});
    $('#dfsNote').textContent = d.error ? d.error : `Connected.${d.balance !== null && d.balance !== undefined ? ` Balance: $${Number(d.balance).toFixed(2)}.` : ''}`;
  }catch(e){ $('#dfsNote').textContent = 'Could not check: ' + e.message; }
  finally{ $('#testDfs').disabled = false; }
};

/* ---------------------------------------------------------------- competitor research */
let RIVAL_KEY = '';
const MARKET = {}, MARKET_ASKED = {};
function keysMatch(a, b){ return !!a && !!b && (a === b || (Math.min(a.length, b.length) >= 4 && (a.includes(b) || b.includes(a)))); }
function rvHost(u){ try{ return new URL(u).hostname.replace(/^www\./, ''); }catch(e){ return ''; } }
function rivalList(d){
  const ok = d.results.filter(r => !r.error && !r.no_answer);
  const list = [];
  ((ok.find(r => r.competitors) || {}).competitors || []).forEach((c, i) => {
    const name = c.label.split(' (')[0];
    list.push({name, key: entKey(name), domain: (c.domain || '').replace(/^www\./, ''), idx: i});
  });
  const counts = new Map();
  ok.forEach(r => (r.entities || []).forEach(n => {
    if (isBrandName(n, d)) return;
    const k = entKey(n); if (!k) return;
    const e = counts.get(k) || {name: n, qs: new Set()}; e.qs.add(r.prompt); counts.set(k, e);
  }));
  [...counts.entries()].sort((a, b) => b[1].qs.size - a[1].qs.size).slice(0, 10).forEach(([k, e]) => {
    if (!list.some(x => keysMatch(x.key, k))) list.push({name: e.name, key: k, domain: '', idx: -1});
  });
  const hosts = new Set();
  ok.forEach(r => (r.citations || []).forEach(c => { const h = rvHost(c.url); if (h) hosts.add(h); }));
  list.forEach(x => {
    if (x.domain) return;
    const flat = x.key.replace(/ /g, '');
    if (flat.length < 5) return;
    const h = [...hosts].find(h => { const stem = h.split('.')[0].replace(/-/g, ''); return stem.length >= 5 && (stem.includes(flat) || flat.includes(stem)); });
    if (h) x.domain = h;
  });
  return list;
}
function rivalHit(r, rv){
  if (rv.idx >= 0){ const c = (r.competitors || [])[rv.idx] || {}; return {named: !!c.mentioned, pos: c.pos || null}; }
  const i = (r.entities || []).findIndex(n => keysMatch(entKey(n), rv.key));
  if (i >= 0) return {named: true, pos: i + 1};
  return {named: (r.answer || '').toLowerCase().includes(rv.name.toLowerCase()), pos: null};
}
function citedPages(ok, domain){
  if (!domain) return [];
  const m = new Map();
  ok.forEach(r => (r.citations || []).forEach(c => {
    const h = rvHost(c.url);
    if (!h || !(h === domain || h.endsWith('.' + domain))) return;
    const u = c.url.replace(/[?#].*$/, '');
    const e = m.get(u) || {url: u, title: c.title || '', answers: 0, qs: new Set()};
    e.answers++; e.qs.add(r.prompt); m.set(u, e);
  }));
  return [...m.values()].sort((a, b) => b.answers - a.answers);
}
function pagesHtml(pages, who){
  if (!pages.length) return `<li class="note" style="margin:0">No pages from ${esc(who)} were cited in this test.</li>`;
  return pages.slice(0, 20).map(p => `<li><a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.url.replace(/^https?:\/\/(www\.)?/, ''))}</a>
    <span class="where">Cited in ${plural(p.answers, 'answer')} for ${plural(p.qs.size, 'question')}${p.title ? ` · ${esc(p.title)}` : ''}</span></li>`).join('');
}
function renderRivals(){
  const d = CITE; if (!d) return;
  const ok = d.results.filter(r => !r.error && !r.no_answer);
  const list = rivalList(d);
  $('#citeRivalPanel').classList.toggle('hidden', !ok.length || !list.length);
  if (!ok.length || !list.length) return;
  if (!list.some(x => x.key === RIVAL_KEY)) RIVAL_KEY = list[0].key;
  $('#rivalSel').innerHTML = list.map(x => `<option value="${esc(x.key)}" ${x.key === RIVAL_KEY ? 'selected' : ''}>${esc(x.name)}${x.idx >= 0 ? '' : ' (found in answers)'}</option>`).join('');
  const rv = list.find(x => x.key === RIVAL_KEY);
  const byq = new Map();
  ok.forEach(r => { if (!byq.has(r.prompt)) byq.set(r.prompt, []); byq.get(r.prompt).push(r); });
  let both = 0, onlyThem = 0, onlyYou = 0;
  const gaps = [];
  byq.forEach((rs, q) => {
    const you = rs.some(r => r.brand.mentioned);
    const hits = rs.map(r => [r, rivalHit(r, rv)]).filter(h => h[1].named);
    if (you && hits.length) both++;
    else if (hits.length){ onlyThem++; gaps.push({q, hits}); }
    else if (you) onlyYou++;
  });
  const kpi = (big, small) => `<div class="akpi"><b>${esc(big)}</b><span>${esc(small)}</span></div>`;
  $('#rivalKpis').innerHTML = kpi(String(onlyThem), `questions where ${rv.name} is named and you are not`)
    + kpi(String(both), 'questions where you are both named') + kpi(String(onlyYou), `questions where you are named and ${rv.name} is not`);
  gaps.sort((a, b) => b.hits.length - a.hits.length);
  $('#rivalGaps').innerHTML = gaps.length ? gaps.slice(0, 60).map(g => `<li><strong>${esc(g.q)}</strong>
    <span class="where">${g.hits.map(([r, h]) => `${esc(engineLabel(r.model))}${h.pos ? ` #${h.pos}` : ''}`).join(' · ')}</span></li>`).join('')
    + (gaps.length > 60 ? `<li class="note" style="margin:0">And ${gaps.length - 60} more.</li>` : '')
    : `<li class="note" style="margin:0">None. Wherever ${esc(rv.name)} is named, you are too.</li>`;
  $('#rivalPages').innerHTML = rv.domain ? pagesHtml(citedPages(ok, rv.domain), rv.domain)
    : `<li class="note" style="margin:0">Their website isn't known. Add them to the competitors as “Name (domain.com)” to see their cited pages.</li>`;
  $('#rivalMine').innerHTML = pagesHtml(citedPages(ok, (d.domain || '').replace(/^www\./, '')), d.domain);
  const avg = xs => xs.length ? (xs.reduce((a, b) => a + b, 0) / xs.length).toFixed(1) : '–';
  $('#rivalEngines').innerHTML = `<thead><tr><th>Engine</th><th>You named</th><th>Your average position</th><th>${esc(rv.name)} named</th><th>Their average position</th></tr></thead><tbody>${
    d.models.map(m => {
      const rs = ok.filter(r => r.model === m);
      const th = rs.map(r => rivalHit(r, rv));
      return `<tr><td>${esc(engineLabel(m))}</td><td class="num">${rs.filter(r => r.brand.mentioned).length} of ${rs.length}</td>
        <td class="num">${avg(rs.filter(r => r.brand.pos).map(r => r.brand.pos))}</td>
        <td class="num">${th.filter(h => h.named).length} of ${rs.length}</td><td class="num">${avg(th.filter(h => h.pos).map(h => h.pos))}</td></tr>`;
    }).join('')}</tbody>`;
  const runs = CITE_RUNS.filter(s => s.domain === d.domain && s.rivals && s.rivals.questions).sort((a, b) => (a.started_at || '').localeCompare(b.started_at || '')).slice(-12);
  $('#rivalTrend').innerHTML = runs.length < 2
    ? '<div class="note" style="margin:0">Run this test again later to see how you and each competitor change over time.</div>'
    : `<div class="tablewrap"><table><thead><tr><th>Test</th><th>Questions</th><th>You named on</th><th>${esc(rv.name)} named on</th></tr></thead><tbody>${
      runs.map(s => {
        const e = Object.entries(s.rivals.rivals || {}).find(([k]) => keysMatch(k, rv.key));
        return `<tr${s.id === d.id ? ' style="font-weight:600"' : ''}><td class="num">${esc((s.started_at || '').slice(0, 16))}</td><td class="num">${s.rivals.questions}</td>
          <td class="num">${s.rivals.you}</td><td class="num">${e ? e[1].q : '–'}</td></tr>`;
      }).join('')}</tbody></table></div>`;
  if (MARKET[d.domain]) renderMarket(MARKET[d.domain]);
  else {
    $('#marketOut').innerHTML = ''; $('#marketNote').textContent = '';
    if (!MARKET_ASKED[d.domain]){
      MARKET_ASKED[d.domain] = true;
      api('/api/market?domain=' + encodeURIComponent(d.domain)).then(m => { if (m && m.platforms){ MARKET[d.domain] = m; if (CITE && CITE.domain === d.domain) renderMarket(m); } }).catch(() => {});
    }
  }
}
function renderMarket(m){
  const plats = m.platforms || [];
  const head = plats.map(p => `<th>${esc(p.label)} mentions</th><th>AI search volume</th>`).join('');
  const rows = (m.brands || []).map((b, i) => `<tr${i === 0 ? ' style="font-weight:600"' : ''}><td>${esc(b)}${i === 0 ? ' (you)' : ''}</td>${plats.map(p => {
    if (p.error) return '<td colspan="2" class="note">–</td>';
    const it = (p.items || {})[b] || {mentions: 0, volume: 0};
    return `<td class="num">${it.mentions.toLocaleString()}</td><td class="num">${it.volume.toLocaleString()}</td>`;
  }).join('')}</tr>`).join('');
  const lists = plats.filter(p => !p.error).map(p => `<div><div class="subhead">${esc(p.label)}: most-cited domains</div><ul class="gaplist rivlist">${
      (p.sources || []).map(x => `<li>${esc(x.key)} <span class="where">${Number(x.mentions || 0).toLocaleString()} mentions</span></li>`).join('') || '<li class="note" style="margin:0">None found.</li>'}</ul>
    <div class="subhead">${esc(p.label)}: brands often mentioned</div><ul class="gaplist rivlist">${
      (p.brands || []).map(x => `<li>${esc(x.key)} <span class="where">${Number(x.mentions || 0).toLocaleString()} mentions</span></li>`).join('') || '<li class="note" style="margin:0">None found.</li>'}</ul></div>`).join('');
  const errs = plats.filter(p => p.error).map(p => `<div class="note">${esc(p.label)}: ${esc(p.error)}</div>`).join('');
  $('#marketOut').innerHTML = `<div class="tablewrap"><table><thead><tr><th>Brand</th>${head}</tr></thead><tbody>${rows}</tbody></table></div>${errs}
    <div class="grid2" style="margin-top:6px">${lists}</div>`;
  $('#marketNote').textContent = `Checked ${(m.checked_at || '').slice(0, 16)} for ${m.location || 'United States'}${m.cost ? `, cost about $${Number(m.cost).toFixed(2)}` : ''}.`;
}
$('#rivalSel').onchange = () => { RIVAL_KEY = $('#rivalSel').value; renderRivals(); };
$('#marketBtn').onclick = async () => {
  const d = CITE; if (!d) return;
  const names = [(d.brands && d.brands[0]) || d.domain].concat(rivalList(d).map(x => x.name)).slice(0, 10);
  if (names.length < 2){ $('#marketNote').textContent = 'Add at least one competitor first.'; return; }
  $('#marketBtn').disabled = true; $('#marketNote').textContent = 'Checking DataForSEO, about a minute…';
  try{
    const m = await post('/api/market', {domain: d.domain, brands: names});
    if (m.error){ $('#marketNote').textContent = m.error; return; }
    MARKET[d.domain] = m; renderMarket(m);
  }catch(e){ $('#marketNote').textContent = 'Could not check: ' + e.message; }
  finally{ $('#marketBtn').disabled = false; }
};

/* ---------------------------------------------------------------- new project wizard */
const WIZ_LANGS = [['en', 'English'], ['es', 'Spanish'], ['fr', 'French'], ['de', 'German'], ['it', 'Italian'], ['pt', 'Portuguese'], ['nl', 'Dutch'],
  ['sv', 'Swedish'], ['pl', 'Polish'], ['tr', 'Turkish'], ['ar', 'Arabic'], ['hi', 'Hindi'], ['bn', 'Bengali'], ['ja', 'Japanese'], ['ko', 'Korean'], ['zh', 'Chinese']];
const WIZ_COUNTRIES = [['United States', 'US'], ['United Kingdom', 'GB'], ['Canada', 'CA'], ['Australia', 'AU'], ['Ireland', 'IE'], ['New Zealand', 'NZ'],
  ['India', 'IN'], ['Bangladesh', 'BD'], ['Singapore', 'SG'], ['United Arab Emirates', 'AE'], ['Germany', 'DE'], ['France', 'FR'], ['Spain', 'ES'],
  ['Italy', 'IT'], ['Netherlands', 'NL'], ['Sweden', 'SE'], ['South Africa', 'ZA'], ['Brazil', 'BR'], ['Mexico', 'MX'], ['Japan', 'JP']];
const STAGE_LABELS = {top: 'Top of funnel', middle: 'Middle of funnel', bottom: 'Bottom of funnel'};
const TRASH_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6"/></svg>';
let WIZ = null;
const stageOptions = v => Object.entries(STAGE_LABELS).map(([k, l]) => `<option value="${k}" ${k === v ? 'selected' : ''}>${l}</option>`).join('');

function wizShow(step){
  WIZ.step = step;
  $$('#wiz .wizstep').forEach(s => s.classList.toggle('hidden', Number(s.dataset.step) !== step));
  $('#wizDots').innerHTML = [1, 2, 3, 4, 5].map(i => `<span class="${i <= step ? 'on' : ''}"></span>`).join('');
  $('#wBack').classList.toggle('hidden', step === 1);
  $('#wNext').classList.toggle('hidden', step === 1);
  $('#wNext').disabled = false;
  $('#wNext').textContent = step === 5 ? 'Complete setup' : 'Continue';
  if (step === 3) renderWizPrompts();
  if (step === 4) renderWizComps();
  if (step === 5) renderWizEngines();
  $('#wiz').scrollIntoView({block: 'start', behavior: 'smooth'});
}
function openWizard(){
  WIZ = {step: 1, site: '', brand: null, prompts: null, comps: null, engines: null};
  $('#projForm').classList.add('hidden');
  $('#wiz').classList.remove('hidden');
  $('#wUrl').value = ''; $('#wStatus1').textContent = '';
  $('#wLang').innerHTML = WIZ_LANGS.map(([c, n]) => `<option value="${c}">${n}</option>`).join('');
  $('#wCountry').innerHTML = WIZ_COUNTRIES.map(([n]) => `<option>${esc(n)}</option>`).join('');
  $('#wNewStage').innerHTML = stageOptions('bottom');
  wizShow(1);
  $('#wUrl').focus();
}
function wizBrandFromForm(){
  return {brand_name: $('#wName').value.trim(), other_names: splitList($('#wOther').value), industry: $('#wIndustry').value.trim(),
    language: $('#wLang').value, country: $('#wCountry').value, city: $('#wCity').value.trim(), short_description: $('#wShort').value.trim(),
    key_features: $('#wFeatures').value.trim(), detailed_description: $('#wDetail').value.trim()};
}
function wizFillBrand(b){
  if (![...$('#wCountry').options].some(o => o.value === b.country)) $('#wCountry').insertAdjacentHTML('beforeend', `<option>${esc(b.country)}</option>`);
  $('#wName').value = b.brand_name || ''; $('#wOther').value = (b.other_names || []).join(', '); $('#wIndustry').value = b.industry || '';
  $('#wLang').value = b.language || 'en'; $('#wCountry').value = b.country || 'United States'; $('#wCity').value = b.city || '';
  $('#wShort').value = b.short_description || ''; $('#wFeatures').value = b.key_features || ''; $('#wDetail').value = b.detailed_description || '';
}
async function wizAnalyze(){
  const url = $('#wUrl').value.trim();
  if (!url){ $('#wStatus1').textContent = 'Enter the website address.'; return; }
  $('#wAnalyze').disabled = true;
  $('#wStatus1').textContent = 'Reading the website and drafting the brand profile. This takes about 20 to 40 seconds…';
  try{
    const d = await post('/api/onboard/brand', {url});
    if (d.error){ $('#wStatus1').textContent = d.error; return; }
    WIZ.site = d.site; WIZ.brand = d.brand; WIZ.prompts = null; WIZ.comps = null; WIZ.engines = null;
    wizFillBrand(d.brand);
    $('#wReadNote').className = 'wiznote' + (d.read ? '' : ' warn');
    $('#wReadNote').textContent = d.read
      ? 'Drafted by AI from the website. If anything is wrong or missing, correct it here.'
      : "We couldn't read the website, probably because it blocks bots (for example with Cloudflare). This draft is based on what the AI model already knows about the business, so check it carefully.";
    $('#wStatus1').textContent = '';
    wizShow(2);
  }catch(e){ $('#wStatus1').textContent = 'Could not analyze the site: ' + e.message; }
  finally{ $('#wAnalyze').disabled = false; }
}
$('#wAnalyze').onclick = wizAnalyze;
$('#wUrl').addEventListener('keydown', e => { if (e.key === 'Enter') wizAnalyze(); });

function renderWizPrompts(){
  const ps = WIZ.prompts || [];
  $('#wPrompts').innerHTML = ps.map((p, i) => `<div class="wizrow"><input type="text" class="wp-text" value="${esc(p.text)}" aria-label="Prompt ${i + 1}">
    <select class="wp-stage" aria-label="Funnel stage">${stageOptions(p.stage)}</select>
    <button class="del" data-wpdel="${i}" title="Remove" aria-label="Remove prompt">${TRASH_SVG}</button></div>`).join('')
    || '<div class="note" style="margin:0">No prompts yet.</div>';
  $$('[data-wpdel]').forEach(b => b.onclick = () => { readWizPrompts(); WIZ.prompts.splice(Number(b.dataset.wpdel), 1); renderWizPrompts(); });
  $$('#wPrompts .wp-stage').forEach(s => s.onchange = () => { readWizPrompts(); wizPromptCount(); });
  wizPromptCount();
}
function wizPromptCount(){
  const ps = WIZ.prompts || [], by = s => ps.filter(p => p.stage === s).length;
  $('#wPromptCount').textContent = ps.length ? `${plural(ps.length, 'prompt')}: ${by('top')} top, ${by('middle')} middle, ${by('bottom')} bottom of funnel` : '';
}
function readWizPrompts(){
  if (WIZ.step !== 3) return;
  WIZ.prompts = $$('#wPrompts .wizrow').map(r => ({text: r.querySelector('.wp-text').value.trim(), stage: r.querySelector('.wp-stage').value})).filter(p => p.text);
}
async function wizGenPrompts(){
  $('#wStatus3').textContent = 'Writing prompts for this business. This takes about 20 to 60 seconds…';
  $('#wRegen').disabled = true; $('#wNext').disabled = true;
  try{
    const d = await post('/api/onboard/prompts', {brand: WIZ.brand, site: WIZ.site, count: Number($('#wGenCount').value), language: WIZ.brand.language});
    if (d.error){ $('#wStatus3').textContent = d.error; return; }
    WIZ.prompts = d.prompts; $('#wStatus3').textContent = '';
    renderWizPrompts();
  }catch(e){ $('#wStatus3').textContent = 'Could not suggest prompts: ' + e.message; }
  finally{ $('#wRegen').disabled = false; $('#wNext').disabled = false; }
}
$('#wRegen').onclick = () => {
  readWizPrompts();
  if ((WIZ.prompts || []).length && !confirm('Replace the current prompts with new suggestions?')) return;
  wizGenPrompts();
};
$('#wAddPrompt').onclick = () => {
  const t = $('#wNewPrompt').value.trim(); if (!t) return;
  readWizPrompts();
  WIZ.prompts = (WIZ.prompts || []).concat([{text: t, stage: $('#wNewStage').value}]);
  $('#wNewPrompt').value = ''; renderWizPrompts();
};

function renderWizComps(){
  const cs = WIZ.comps || [];
  $('#wComps').innerHTML = cs.map((c, i) => `<div class="wizrow"><input type="text" class="wc-name" value="${esc(c.name)}" aria-label="Competitor name">
    <input type="text" class="wc-domain" value="${esc(c.domain || '')}" placeholder="domain.com" aria-label="Competitor domain">
    <select class="wc-type" aria-label="Competitor type"><option value="direct" ${c.type !== 'indirect' ? 'selected' : ''}>Direct competitor</option><option value="indirect" ${c.type === 'indirect' ? 'selected' : ''}>Indirect competitor</option></select>
    ${c.found === false ? '<span class="flag" title="This domain did not resolve. Check it.">Check domain</span>' : ''}
    <button class="del" data-wcdel="${i}" title="Remove" aria-label="Remove competitor">${TRASH_SVG}</button></div>`).join('')
    || '<div class="note" style="margin:0">No competitors yet.</div>';
  $$('[data-wcdel]').forEach(b => b.onclick = () => { readWizComps(); WIZ.comps.splice(Number(b.dataset.wcdel), 1); renderWizComps(); });
}
function readWizComps(){
  if (WIZ.step !== 4) return;
  const old = WIZ.comps || [];
  WIZ.comps = $$('#wComps .wizrow').map((r, i) => {
    const name = r.querySelector('.wc-name').value.trim(), domain = r.querySelector('.wc-domain').value.trim().replace(/^https?:\/\//, '').replace(/\/.*$/, '');
    return {name, domain, type: r.querySelector('.wc-type').value, found: (old[i] && old[i].domain === domain) ? old[i].found : undefined};
  }).filter(c => c.name || c.domain);
}
async function wizGenComps(){
  $('#wStatus4').textContent = 'Finding likely competitors…'; $('#wNext').disabled = true;
  try{
    const d = await post('/api/onboard/competitors', {brand: WIZ.brand, site: WIZ.site, count: 6});
    if (d.error){ $('#wStatus4').textContent = d.error; WIZ.comps = WIZ.comps || []; return; }
    WIZ.comps = d.competitors; $('#wStatus4').textContent = '';
    renderWizComps();
  }catch(e){ $('#wStatus4').textContent = 'Could not suggest competitors: ' + e.message; }
  finally{ $('#wNext').disabled = false; }
}
$('#wAddComp').onclick = () => {
  const name = $('#wNewCompName').value.trim(), domain = $('#wNewCompDomain').value.trim().replace(/^https?:\/\//, '').replace(/\/.*$/, '');
  if (!name && !domain) return;
  readWizComps();
  WIZ.comps = (WIZ.comps || []).concat([{name: name || domain, domain, type: $('#wNewCompType').value}]);
  $('#wNewCompName').value = ''; $('#wNewCompDomain').value = ''; renderWizComps();
};

function wizEngineDefs(){
  const dfs = ((SETTINGS || {}).dataforseo || {}).ready, ms = currentModels();
  const pick = (re, fb) => ms.find(m => re.test(m)) || fb;
  return [
    {id: dfs ? 'chatgpt/app' : pick(/^openai\//, 'openai/gpt-4o-mini'), name: 'ChatGPT', mono: 'C', color: '#0f766e',
      desc: dfs ? 'The real ChatGPT app, via DataForSEO' : 'OpenAI model with web search, via OpenRouter', on: true},
    {id: dfs ? 'gemini/app' : pick(/^google\/gemini/, 'google/gemini-2.0-flash-001'), name: 'Gemini', mono: 'G', color: '#4f46e5',
      desc: dfs ? 'The real Gemini app, via DataForSEO' : 'Google Gemini model with web search, via OpenRouter', on: true},
    {id: AIO_ID, name: 'Google AI Overviews', mono: 'AO', color: '#2563eb', desc: 'From real Google results, via DataForSEO', needs: !dfs, on: true},
    {id: 'google/ai-mode', name: 'Google AI Mode', mono: 'AM', color: '#1e3a8a', desc: "Google's AI search tab, via DataForSEO", needs: !dfs, on: false},
    {id: pick(/^anthropic\//, 'anthropic/claude-3.5-haiku'), name: 'Claude', mono: 'Cl', color: '#c2410c', desc: 'Anthropic model with web search, via OpenRouter', on: true},
    {id: pick(/^perplexity\//, 'perplexity/sonar'), name: 'Perplexity', mono: 'P', color: '#0e7490', desc: 'Perplexity model with live search, via OpenRouter', on: false},
  ];
}
function renderWizEngines(){
  const defs = wizEngineDefs();
  if (!WIZ.engines) WIZ.engines = defs.filter(d => d.on && !d.needs).map(d => d.id);
  $('#wEngines').innerHTML = defs.map(d => `<label class="engcard${d.needs ? ' off' : ''}"><span class="mono" style="background:${d.color}" aria-hidden="true">${d.mono}</span>
    <span><b>${esc(d.name)}</b><small>${esc(d.needs ? 'Needs a DataForSEO login in Settings' : d.desc)}</small><small class="eid">${esc(d.id)}</small></span>
    <input type="checkbox" class="w-eng" value="${esc(d.id)}" ${WIZ.engines.includes(d.id) && !d.needs ? 'checked' : ''} ${d.needs ? 'disabled' : ''} aria-label="${esc(d.name)}"></label>`).join('');
  $$('.w-eng').forEach(c => c.onchange = () => { readWizEngines(); wizEngCount(); });
  wizEngCount();
}
function readWizEngines(){ if ($('.w-eng')) WIZ.engines = $$('.w-eng:checked').map(c => c.value); }
function wizEngCount(){
  const n = (WIZ.engines || []).length, total = $$('.w-eng:not(:disabled)').length, q = (WIZ.prompts || []).length;
  $('#wEngCount').textContent = `Tracking ${n} of ${total} engines.`;
  $('#wRunEst').textContent = n ? `(${plural(q, 'prompt')} × ${plural(n, 'engine')} = ${plural(q * n, 'answer')})` : '';
  $('#wNext').disabled = WIZ.step === 5 && !n;
}

async function wizComplete(){
  readWizEngines();
  const b = WIZ.brand;
  const code = (WIZ_COUNTRIES.find(c => c[0] === b.country) || [b.country, ''])[1];
  const cityParts = b.city ? b.city.split(',').map(s => s.trim()) : [];
  const loc = cityParts.length ? [cityParts[0], cityParts[1] || '', code || b.country].join(', ') : '';
  $('#wNext').disabled = true; $('#wStatus5').textContent = 'Saving the client…';
  try{
    const d = await post('/api/projects/save', {id: '', name: b.brand_name.slice(0, 80), site: WIZ.site,
      brands: [b.brand_name].concat(b.other_names || []).slice(0, 10), location: loc, questions: [], competitors: [],
      prompts: WIZ.prompts, competitor_meta: WIZ.comps, engines: WIZ.engines, language: b.language, country: b.country, brand_book: b});
    if (d.error){ $('#wStatus5').textContent = d.error; $('#wNext').disabled = false; return; }
    const runNow = $('#wRunNow').checked;
    $('#wiz').classList.add('hidden');
    await loadProjects();
    $('#projectSel').value = d.id;
    applyProject(activeProject(), true);
    WIZ = null;
    if (runNow){
      location.hash = '#/cite';
      setTimeout(() => { if ($('#citeBtn') && !$('#citeBtn').disabled) $('#citeBtn').click(); }, 800);
    }
  }catch(e){ $('#wStatus5').textContent = 'Could not save: ' + e.message; $('#wNext').disabled = false; }
}

$('#wNext').onclick = async () => {
  if (WIZ.step === 2){
    const b = wizBrandFromForm();
    if (!b.brand_name){ $('#wStatus2').textContent = 'Add the brand name.'; return; }
    $('#wStatus2').textContent = '';
    WIZ.brand = b;
    wizShow(3);
    if (!WIZ.prompts) await wizGenPrompts();
    return;
  }
  if (WIZ.step === 3){
    readWizPrompts();
    if (!WIZ.prompts.length){ $('#wStatus3').textContent = 'Add at least one prompt.'; return; }
    if (WIZ.prompts.length > citeMax()){ $('#wStatus3').textContent = `Use up to ${citeMax()} prompts.`; return; }
    wizShow(4);
    if (!WIZ.comps) await wizGenComps();
    return;
  }
  if (WIZ.step === 4){ readWizComps(); if (WIZ.comps.length > 10){ $('#wStatus4').textContent = 'Use up to 10 competitors.'; return; } wizShow(5); return; }
  if (WIZ.step === 5) await wizComplete();
};
$('#wBack').onclick = () => {
  readWizPrompts(); readWizComps(); if (WIZ.step === 5) readWizEngines();
  wizShow(WIZ.step - 1);
};
$('#wCancel').onclick = () => {
  if (WIZ && WIZ.step > 1 && !confirm('Close the wizard? Nothing has been saved yet.')) return;
  $('#wiz').classList.add('hidden'); WIZ = null;
};
$('#wManual').onclick = () => { $('#wiz').classList.add('hidden'); WIZ = null; openProjectForm(null); };

/* ---------------------------------------------------------------- dashboard */
const CAT_LABELS = {technical: 'Technical', content: 'Content', citations: 'Citations', speed: 'Speed', reviews: 'Reviews'};
const STATUS_LABELS = {pending: 'Pending', in_progress: 'In progress', in_review: 'In review', completed: 'Completed', dismissed: 'Dismissed'};
let DASH = null, dashTimer = null;
function dialSvg(score, good = 75, fair = 50){
  if (score === null || score === undefined) return '<svg class="dial" width="64" height="64" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="26" fill="none" stroke="var(--line)" stroke-width="7"/><text x="32" y="38" text-anchor="middle" font-family="Archivo, sans-serif" font-weight="800" font-size="17" fill="var(--faint)">–</text></svg>';
  const color = score >= good ? 'var(--ok)' : score >= fair ? '#d97706' : 'var(--bad)', c = 2 * Math.PI * 26, off = c * (1 - Math.max(0, Math.min(100, score)) / 100);
  return `<svg class="dial" width="64" height="64" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="26" fill="none" stroke="var(--line)" stroke-width="7"/>
    <circle cx="32" cy="32" r="26" fill="none" stroke="${color}" stroke-width="7" stroke-linecap="round" stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 32 32)"/>
    <text x="32" y="38" text-anchor="middle" font-family="Archivo, sans-serif" font-weight="800" font-size="17" fill="var(--ink)">${score}</text></svg>`;
}
function scoreCard(label, score, sub, cat, good, fair, opts = {}){
  const n = cat && DASH ? (DASH.open_by_cat || {})[cat] || 0 : null;
  return `<div class="scard">${dialSvg(score, good, fair)}<div><div class="sl">${esc(label)}</div><div class="ss">${sub}</div>
    ${n !== null ? `<div class="st">${n ? `<a class="links" style="margin:0" href="#/tasks" data-tcat="${cat}">${plural(n, 'open task')}</a>` : '<span class="note" style="margin:0">No open tasks</span>'}</div>` : ''}${opts.extra || ''}</div></div>`;
}
async function renderDashboard(){
  const p = activeProject();
  $('#dashEmpty').classList.toggle('hidden', !!p); $('#dashMain').classList.toggle('hidden', !p);
  if (!p) return;
  try{ DASH = await api('/api/dash?project=' + encodeURIComponent(p.id)); }catch(e){ $('#dashNote').textContent = 'Could not load the dashboard.'; return; }
  if (DASH.error){ $('#dashNote').textContent = DASH.error; return; }
  const s = DASH.snapshot || {}, v = DASH.visibility;
  $('#dashScores').innerHTML =
    scoreCard('AI visibility', v ? v.score : null, v ? `Named on ${v.named_q || 0} of ${v.questions || 0} questions, ${esc(v.date)}` : 'No citation test yet. <a class="links" style="margin:0" href="#/cite">Run one</a>', 'content', 50, 20)
    + scoreCard('GEO score', s.geo, s.geo !== undefined ? `Readiness ${s.readiness.score}, ${s.access.ok} of ${s.access.total} crawlers allowed${s.access.unverified ? ' by robots.txt (firewall blocks our test)' : ''}, llms.txt ${s.llms ? 'yes' : 'no'}` : s.at ? "Couldn't check the site at the last refresh; it may be down or blocking the tool" : 'Refresh to calculate', 'technical')
    + scoreCard('Site health', s.health ? s.health.score : null, s.health ? `${s.health.errors} pages with errors, ${s.health.warnings} with warnings, of ${s.health.pages} (${esc(s.health.date)})` : 'No site scan yet. <a class="links" style="margin:0" href="#/scan">Run one</a>', null)
    + scoreCard('Page speed', s.speed && s.speed.score !== undefined ? s.speed.score : null, s.speed ? (s.speed.error ? esc(s.speed.error) : `Mobile${s.speed.metrics && s.speed.metrics['Largest contentful paint'] ? ', LCP ' + esc(s.speed.metrics['Largest contentful paint']) : ''}`) : 'Refresh to measure', 'speed', 90, 50)
    + scoreCard('Reviews', DASH.reviews ? DASH.reviews.score : null, DASH.reviews ? `Google ${DASH.reviews.google_rating ?? '–'}${DASH.reviews.google_count ? ' (' + DASH.reviews.google_count + ')' : ''}, Trustpilot ${DASH.reviews.tp_rating ?? '–'}` : 'Not checked yet. <a class="links" style="margin:0" href="#/reviews">Check reviews</a>', 'reviews', 85, 70)
    + (DASH.traffic ? numCard('AI traffic', DASH.traffic.ai_sessions.toLocaleString(), `visits from AI assistants, last ${DASH.traffic_days} days ${chg(DASH.traffic.ai_change)}${DASH.traffic.share !== null ? `, ${DASH.traffic.share}% of all` : ''}`)
      : numCard('AI traffic', '–', 'Not connected. <a class="links" style="margin:0" href="#/traffic">Set up</a>'));
  $$('[data-tcat]').forEach(a => a.onclick = () => { store('abvc_tcat', a.dataset.tcat); });
  const c = DASH.counts || {};
  $('#dashCounts').innerHTML = ['pending', 'in_progress', 'in_review', 'completed'].map(k => `<span class="chip ${k === 'completed' ? 'ok' : 'na'}">${STATUS_LABELS[k]}: ${c[k] || 0}</span>`).join('');
  $('#dashTop').innerHTML = (DASH.top || []).map(t => `<li><span class="chip ${t.priority === 'high' ? 'bad' : t.priority === 'medium' ? 'warn' : 'na'}">${esc(t.priority)}</span> <strong>${esc(t.title)}</strong>
    <span class="where">${esc(CAT_LABELS[t.category] || t.category)} · ${esc(STATUS_LABELS[t.status])}</span></li>`).join('')
    || `<li class="note" style="margin:0">${DASH.refreshed_at ? 'No open tasks. Nice.' : 'Click “Refresh scores and tasks” to find what to work on.'}</li>`;
  const tr = (DASH.trend || []).filter(x => x.score !== null && x.score !== undefined);
  $('#dashTrend').innerHTML = tr.length >= 2 ? `<div class="trendbars">${tr.map(x => `<div class="tbar cur" title="${esc(x.date)}: ${x.score}"><em>${x.score}</em><span style="height:${Math.max(3, x.score)}%"></span></div>`).join('')}</div>
    <div class="daylabels"><span>${esc(tr[0].date)}</span><span>${esc(tr[tr.length - 1].date)}</span></div>`
    : '<div class="note" style="margin:0">Run the citation test again over time to see the trend.</div>';
  $('#dashSov').innerHTML = (DASH.sov || []).length ? bars(DASH.sov.map(x => [x.name, x.q, !!x.you])) : '<div class="note" style="margin:0">No citation test yet.</div>';
  const sp = s.speed;
  $('#dashSpeed').innerHTML = !sp ? '<div class="note" style="margin:0">Refresh to measure page speed.</div>' : sp.error ? `<div class="note" style="margin:0">${esc(sp.error)}</div>`
    : `<div class="grid2"><div><table><tbody>${Object.entries(sp.metrics || {}).map(([k, val]) => `<tr><td>${esc(k)}</td><td class="num">${esc(val)}</td></tr>`).join('')}</tbody></table>
      ${sp.field ? `<p class="note">Real-user data from Chrome: ${esc(sp.field.toLowerCase())}.</p>` : ''}</div>
      <div><div class="subhead" style="margin-top:0">Biggest savings</div><ul class="gaplist rivlist">${(sp.opportunities || []).map(o => `<li>${esc(o.title)} <span class="where">${esc(o.saving || '')}</span></li>`).join('') || '<li class="note" style="margin:0">No major opportunities.</li>'}</ul></div></div>`;
  $('#dashNote').textContent = DASH.running ? 'Refreshing: checking crawler access, page readiness, llms.txt and page speed. This takes about a minute…'
    : DASH.error ? DASH.error : DASH.refreshed_at ? `Last refreshed ${DASH.refreshed_at.slice(0, 16)}.` : 'Not refreshed yet.';
  $('#dashRefresh').disabled = DASH.running;
  clearTimeout(dashTimer);
  if (DASH.running) dashTimer = setTimeout(() => { if (['dashboard', 'tasks'].includes(currentPage())) (currentPage() === 'dashboard' ? renderDashboard : renderTasks)(); }, 4000);
}
async function dashRefresh(){
  const p = activeProject(); if (!p) return;
  const d = await post('/api/dash/refresh', {project_id: p.id});
  if (d.error){ $('#dashNote').textContent = d.error; $('#tNote').textContent = d.error; return; }
  currentPage() === 'tasks' ? renderTasks() : renderDashboard();
}
$('#dashRefresh').onclick = dashRefresh;

/* ---------------------------------------------------------------- tasks */
let TASKS = null;
async function renderTasks(){
  const p = activeProject();
  $('#tasksEmpty').classList.toggle('hidden', !!p); $('#tasksMain').classList.toggle('hidden', !p);
  if (!p) return;
  if (load('abvc_tcat')){ $('#tFilterCat').value = load('abvc_tcat'); store('abvc_tcat', ''); }
  try{
    TASKS = await api('/api/tasks?project=' + encodeURIComponent(p.id));
    const st = await api('/api/dash?project=' + encodeURIComponent(p.id));
    $('#tNote').textContent = st.running ? 'Refreshing tasks, about a minute…' : st.error ? st.error : TASKS.refreshed_at ? `Last refreshed ${TASKS.refreshed_at.slice(0, 16)}.` : 'Not refreshed yet. Click “Refresh tasks”.';
    $('#tRefresh').disabled = st.running;
    clearTimeout(dashTimer);
    if (st.running) dashTimer = setTimeout(() => { if (currentPage() === 'tasks') renderTasks(); }, 4000);
  }catch(e){ $('#tNote').textContent = 'Could not load tasks.'; return; }
  drawBoard();
}
function drawBoard(){
  const cat = $('#tFilterCat').value, prio = $('#tFilterPrio').value, done = $('#tShowDone').checked;
  const order = {high: 0, medium: 1, low: 2};
  const list = (TASKS.tasks || []).filter(t => (!cat || t.category === cat) && (!prio || t.priority === prio))
    .sort((a, b) => (order[a.priority] - order[b.priority]) || (a.created_at || '').localeCompare(b.created_at || ''));
  const cols = ['pending', 'in_progress', 'in_review', 'completed'].concat(done ? ['dismissed'] : []);
  $('#tBoard').innerHTML = cols.map(col => {
    const items = list.filter(t => t.status === col);
    const shown = col === 'completed' && !done ? items.slice(0, 5) : items;
    return `<div class="bcol"><h3><span>${STATUS_LABELS[col]}</span><span>${items.length}</span></h3>${shown.map(t => `<div class="tcard">
      <span class="chip ${t.priority === 'high' ? 'bad' : t.priority === 'medium' ? 'warn' : 'na'}">${esc(t.priority)}</span> <span class="chip na">${esc(CAT_LABELS[t.category] || t.category)}</span>
      <div class="tt">${esc(t.title)}</div>${t.why ? `<div class="tw">${esc(t.why)}</div>` : ''}
      ${t.action ? `<div class="ta"><b>What to do:</b> ${esc(t.action)}</div>` : ''}${t.url ? `<div class="tw"><a class="links" style="margin:0" href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.url.replace(/^https?:\/\//, ''))}</a></div>` : ''}
      ${t.note ? `<div class="tn">${esc(t.note)}</div>` : ''}
      ${(t.key || '').startsWith('gap:') && t.status !== 'completed' ? `<div class="ta"><a class="links" style="margin:0" href="#/content" data-ctopic="${esc(t.title.replace(/^Answer: “|”$/g, ''))}" data-ctask="${esc(t.key)}">Draft content for this</a></div>` : ''}
      <div class="tf"><select data-tstat="${esc(t.id)}" aria-label="Status">${Object.entries(STATUS_LABELS).map(([k, l]) => `<option value="${k}" ${k === t.status ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <select data-tprio="${esc(t.id)}" aria-label="Priority">${['high', 'medium', 'low'].map(k => `<option value="${k}" ${k === t.priority ? 'selected' : ''}>${k}</option>`).join('')}</select>
        ${t.status !== 'dismissed' ? `<button class="del" data-tdel="${esc(t.id)}">${t.auto ? 'Dismiss' : 'Delete'}</button>` : ''}</div></div>`).join('')}
      ${items.length > shown.length ? `<div class="note" style="margin:4px">And ${items.length - shown.length} more; tick “Show completed” to see them.</div>` : ''}
      ${!items.length ? '<div class="note" style="margin:4px">Nothing here.</div>' : ''}</div>`;
  }).join('');
  const upd = async body => { const p = activeProject(); const r = await post('/api/tasks/update', Object.assign({project_id: p.id}, body)); if (r.error) $('#tNote').textContent = r.error; renderTasks(); };
  $$('[data-tstat]').forEach(s => s.onchange = () => upd({id: s.dataset.tstat, status: s.value}));
  $$('[data-tprio]').forEach(s => s.onchange = () => upd({id: s.dataset.tprio, priority: s.value}));
  $$('[data-tdel]').forEach(b => b.onclick = () => upd({id: b.dataset.tdel, delete: true}));
  $$('[data-ctopic]').forEach(a => a.onclick = () => store('abvc_ctopic', JSON.stringify({topic: a.dataset.ctopic, task: a.dataset.ctask})));
}
['#tFilterCat', '#tFilterPrio', '#tShowDone'].forEach(s => $(s).addEventListener('change', () => TASKS && drawBoard()));
$('#tRefresh').onclick = dashRefresh;
$('#tAdd').onclick = async () => {
  const p = activeProject(); if (!p) return;
  const r = await post('/api/tasks/add', {project_id: p.id, title: $('#tNewTitle').value, category: $('#tNewCat').value, priority: $('#tNewPrio').value});
  if (r.error){ $('#tNote').textContent = r.error; return; }
  $('#tNewTitle').value = ''; renderTasks();
};
let SERVER_IP = '';
async function loadServerIp(){
  if (SERVER_IP || !$('#srvIp')) return;
  try{ SERVER_IP = (await api('/api/server-ip')).ip || ''; }catch(e){ SERVER_IP = ''; }
  $('#srvIp').textContent = SERVER_IP || 'Unknown (set SERVER_PUBLIC_IP on the server)';
  $$('.srvIpVal').forEach(x => x.textContent = SERVER_IP || 'our IP');
}
$('#srvIpCopy').onclick = async () => {
  if (!SERVER_IP) return;
  try{ await navigator.clipboard.writeText(SERVER_IP); $('#srvIpNote').textContent = 'Copied.'; }
  catch(e){ const r = document.createRange(); r.selectNodeContents($('#srvIp')); const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); $('#srvIpNote').textContent = 'Selected: press Ctrl+C.'; }
};
$('#savePsi').onclick = async () => {
  const s = await post('/api/settings', {psi_key: $('#psiKey').value});
  if (s.error){ $('#psiNote').textContent = s.error; return; }
  $('#psiKey').value = ''; applySettings(s); $('#psiNote').textContent = 'Saved.';
};

/* ---------------------------------------------------------------- content */
let CONTENT = null, CKIND = 'answer', CEDIT = null, CTASK = '', CONTENT_PID = '';
const CSTATUS = {brief: 'Brief', draft: 'Draft', approved: 'Approved', published: 'Published'};
const CKINDS = {answer: 'Answer a question', optimize: 'Optimize a page', from_url: 'From a cited page'};
function setCKind(k){
  CKIND = k;
  $$('[data-ckind]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.ckind === k)));
  $$('[data-cform]').forEach(f => f.classList.toggle('hidden', f.dataset.cform !== k));
}
$$('[data-ckind]').forEach(b => b.onclick = () => setCKind(b.dataset.ckind));
async function renderContent(){
  const p = activeProject();
  $('#contentEmpty').classList.toggle('hidden', !!p); $('#contentMain').classList.toggle('hidden', !p);
  if (!p) return;
  try{ CONTENT = await api('/api/content?project=' + encodeURIComponent(p.id)); }catch(e){ $('#cStatus').textContent = 'Could not load content.'; return; }
  if (CONTENT.error){ $('#cStatus').textContent = CONTENT.error; return; }
  $('#cModel').innerHTML = currentModels().map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join('');
  if (SETTINGS && SETTINGS.helper_model && currentModels().includes(SETTINGS.helper_model)) $('#cModel').value = SETTINGS.helper_model;
  const gaps = CONTENT.gaps || [];
  $('#cGap').innerHTML = gaps.length ? '<option value="">Choose a question…</option>' + gaps.map(g => `<option value="${esc(g.question)}">${esc(g.question)}${g.named.length ? ' (AI names ' + esc(g.named.slice(0, 2).join(', ')) + ')' : ''}</option>`).join('')
    : '<option value="">None found: run a citation test with positions on</option>';
  $('#cGap').onchange = () => { if ($('#cGap').value) $('#cTopic').value = $('#cGap').value; };
  const cited = CONTENT.cited || [];
  $('#cCited').innerHTML = cited.length ? '<option value="">Choose a page…</option>' + cited.map(c => `<option value="${esc(c.url)}" data-q="${esc((c.questions || []).join('; '))}">${esc(c.url.replace(/^https?:\/\/(www\.)?/, ''))} (cited in ${c.answers})</option>`).join('')
    : '<option value="">None found yet</option>';
  $('#cCited').onchange = () => { if ($('#cCited').value) $('#cFromUrl').value = $('#cCited').value; };
  if (CONTENT_PID !== p.id){ $('#cOptUrl').value = p.site; $('#cTopic').value = ''; $('#cFromUrl').value = ''; $('#cStatus').textContent = ''; CONTENT_PID = p.id; }
  const pending = load('abvc_ctopic');
  if (pending){ const o = JSON.parse(pending); setCKind('answer'); $('#cTopic').value = o.topic; CTASK = o.task || ''; store('abvc_ctopic', ''); }
  drawContentList();
  if (CEDIT){ const it = (CONTENT.items || []).find(x => x.id === CEDIT); it ? openEditor(it) : $('#cEditor').classList.add('hidden'); }
  const wp = CONTENT.wp || {};
  $('#wpUser').value = wp.user || ''; $('#wpUrl').value = wp.url && hostOf(wp.url) !== hostOf(p.site) ? wp.url : ''; $('#wpPass').placeholder = wp.ready ? 'Saved (enter a new one to replace it)' : 'Application password';
  $('#wpNote').textContent = wp.ready ? `Connected as ${wp.user} to ${wp.url}.` : 'Not connected.';
}
function drawContentList(){
  const items = CONTENT.items || [];
  $('#cList').innerHTML = items.length ? `<thead><tr><th>Title</th><th>Kind</th><th>Status</th><th>Updated</th><th></th></tr></thead><tbody>${items.map(it => `<tr class="${it.id === CEDIT ? 'cur' : ''}">
    <td><strong>${esc(it.title)}</strong>${it.wp_edit ? `<span class="sub"><a class="links" style="margin:0" href="${esc(it.wp_edit)}" target="_blank" rel="noopener">WordPress draft</a></span>` : ''}</td>
    <td>${esc(CKINDS[it.kind] || it.kind)}</td><td><span class="chip ${it.status === 'published' ? 'ok' : it.status === 'approved' ? 'ok' : 'na'}">${esc(CSTATUS[it.status] || it.status)}</span></td>
    <td class="num">${esc((it.updated_at || '').slice(0, 16))}</td><td><a class="links" style="margin:0" data-cedit="${esc(it.id)}">Open</a></td></tr>`).join('')}</tbody>`
    : '<tbody><tr><td class="note">No content yet. Start with a question competitors win.</td></tr></tbody>';
  $$('[data-cedit]').forEach(a => a.onclick = () => openEditor((CONTENT.items || []).find(x => x.id === a.dataset.cedit)));
}
function openEditor(it){
  if (!it) return;
  const same = CEDIT === it.id && !$('#cEditor').classList.contains('hidden');
  CEDIT = it.id;
  $('#cEditor').classList.remove('hidden');
  $('#cEdTitle').value = it.title || ''; $('#cEdStatus').value = it.status; $('#cEdBrief').value = it.brief || ''; $('#cEdDraft').value = it.draft || '';
  $('#cDraft').textContent = it.draft ? 'Rewrite draft from brief' : 'Write draft from brief';
  $('#cFaq').textContent = it.faq_schema || 'Add a “Frequently asked questions” section with H3 questions to the draft to generate it.';
  drawContentList();
  if (same) return;
  $('#cEdNote').textContent = it.wp_edit ? 'A WordPress draft exists for this piece.' : '';
  $('#cEditor').scrollIntoView({block: 'start', behavior: 'smooth'});
}
$('#cBrief').onclick = async () => {
  const p = activeProject(); if (!p) return;
  const body = {project_id: p.id, kind: CKIND, model: $('#cModel').value, task_key: CKIND === 'answer' ? CTASK : ''};
  if (CKIND === 'answer') body.topic = $('#cTopic').value.trim();
  if (CKIND === 'optimize') body.url = $('#cOptUrl').value.trim();
  if (CKIND === 'from_url'){ body.url = $('#cFromUrl').value.trim(); const o = $('#cCited').selectedOptions[0]; body.topic = o && o.value === body.url ? o.dataset.q || '' : ''; }
  if (CKIND === 'answer' && !body.topic){ $('#cStatus').textContent = 'Enter the question or topic.'; return; }
  if (CKIND !== 'answer' && !body.url){ $('#cStatus').textContent = 'Enter the page address.'; return; }
  $('#cBrief').disabled = true; $('#cStatus').textContent = 'Writing the brief, about 30 to 60 seconds…';
  try{
    const r = await post('/api/content/brief', body);
    if (r.error){ $('#cStatus').textContent = r.error; return; }
    $('#cStatus').textContent = 'Brief ready.'; CTASK = '';
    CEDIT = r.id; await renderContent();
  }catch(e){ $('#cStatus').textContent = 'Could not write the brief: ' + e.message; }
  finally{ $('#cBrief').disabled = false; }
};
async function saveEditor(extra){
  const p = activeProject(); if (!p || !CEDIT) return {};
  return post('/api/content/save', Object.assign({project_id: p.id, id: CEDIT, title: $('#cEdTitle').value, brief: $('#cEdBrief').value,
    draft: $('#cEdDraft').value, status: $('#cEdStatus').value}, extra || {}));
}
$('#cSave').onclick = async () => { const r = await saveEditor(); $('#cEdNote').textContent = r.error || 'Saved.'; renderContent(); };
$('#cEdStatus').onchange = async () => { const r = await saveEditor(); $('#cEdNote').textContent = r.error || 'Status saved.'; renderContent(); };
$('#cDraft').onclick = async () => {
  const p = activeProject(); if (!p || !CEDIT) return;
  if ($('#cEdDraft').value.trim() && !confirm('Replace the current draft with a new one written from the brief?')) return;
  $('#cDraft').disabled = true; $('#cEdNote').textContent = 'Writing the draft, about 1 to 2 minutes…';
  try{
    await saveEditor();
    const r = await post('/api/content/draft', {project_id: p.id, id: CEDIT, brief: $('#cEdBrief').value, model: $('#cModel').value});
    if (r.error){ $('#cEdNote').textContent = r.error; return; }
    $('#cEdNote').textContent = 'Draft ready. Check every [confirm: …] before publishing.';
    await renderContent();
  }catch(e){ $('#cEdNote').textContent = 'Could not write the draft: ' + e.message; }
  finally{ $('#cDraft').disabled = false; }
};
$('#cCopy').onclick = () => navigator.clipboard.writeText($('#cEdDraft').value).then(() => { $('#cEdNote').textContent = 'Draft copied.'; });
$('#cDownload').onclick = () => {
  const blob = new Blob([$('#cEdDraft').value || $('#cEdBrief').value], {type: 'text/markdown'});
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
  a.download = ($('#cEdTitle').value || 'content').replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '').toLowerCase().slice(0, 60) + '.md';
  a.click(); URL.revokeObjectURL(a.href);
};
$('#cDelete').onclick = async () => {
  if (!confirm('Delete this content piece?')) return;
  await saveEditor({delete: true}); CEDIT = null; $('#cEditor').classList.add('hidden'); renderContent();
};
$('#cWp').onclick = async () => {
  const p = activeProject(); if (!p || !CEDIT) return;
  if (!(CONTENT.wp || {}).ready){ $('#cEdNote').textContent = 'Connect WordPress first (below).'; $$('#cEditor details')[1].open = true; return; }
  if (!$('#cEdDraft').value.trim()){ $('#cEdNote').textContent = 'Write the draft first.'; return; }
  $('#cWp').disabled = true; $('#cEdNote').textContent = 'Creating the WordPress draft…';
  try{
    await saveEditor();
    const r = await post('/api/wp/publish', {project_id: p.id, id: CEDIT});
    if (r.error){ $('#cEdNote').textContent = r.error; return; }
    $('#cEdNote').innerHTML = `WordPress draft created. <a class="links" style="margin:0" href="${esc(r.edit)}" target="_blank" rel="noopener">Open it in WordPress</a>`;
    renderContent();
  }catch(e){ $('#cEdNote').textContent = 'Could not create the draft: ' + e.message; }
  finally{ $('#cWp').disabled = false; }
};
$('#wpSave').onclick = async () => {
  const p = activeProject(); if (!p) return;
  const s = await post('/api/wp/save', {project_id: p.id, user: $('#wpUser').value, password: $('#wpPass').value, url: $('#wpUrl').value.trim()});
  if (s.error){ $('#wpNote').textContent = s.error; return; }
  $('#wpPass').value = '';
  const t = await post('/api/wp/test', {project_id: p.id});
  $('#wpNote').textContent = t.error ? t.error : `Connected as ${t.name || s.user}${(t.roles || []).length ? ' (' + t.roles.join(', ') + ')' : ''}.`;
  if (CONTENT) CONTENT.wp = s;
};
$('#wpDisconnect').onclick = async () => {
  const p = activeProject(); if (!p) return;
  await post('/api/wp/save', {project_id: p.id, disconnect: true});
  $('#wpNote').textContent = 'Disconnected.'; renderContent();
};

/* ---------------------------------------------------------------- visibility rate by prompt */
let RATES = null, RATES_FOR = '';
async function renderRates(force){
  const d = CITE; if (!d){ $('#citeRatePanel').classList.add('hidden'); return; }
  const key = d.domain + '|' + d.id + '|' + $('#rateRuns').value + '|' + (CITE_RUNS || []).length;
  if (!force && key === RATES_FOR && RATES){ drawRates(); return; }
  try{ RATES = await api(`/api/cite/rates?domain=${encodeURIComponent(d.domain)}&runs=${$('#rateRuns').value}&test=${encodeURIComponent(d.id || '')}`); RATES_FOR = key; }catch(e){ return; }
  drawRates();
}
function drawRates(){
  const r = RATES;
  $('#citeRatePanel').classList.toggle('hidden', !r || !r.runs);
  if (!r || !r.runs) return;
  const pj = activeProject();
  const stageOf = new Map(((pj && CITE && hostOf(pj.site) === CITE.domain && pj.prompts) || []).map(x => [x.text, x.stage]));
  $('#rateNote').textContent = r.runs < 2 ? 'Only one test so far: rates become meaningful as you repeat the test (weekly monitoring does this automatically).'
    : `How often each question in this test named you, on this test's ${plural(r.engines.length, 'engine')}, across the last ${r.runs} tests (${r.from} to ${r.to}). AI answers vary between runs, so a rate is more reliable than one result.`;
  const cell = c => {
    if (!c || !c.total) return '<td class="rate">–</td>';
    const pct = Math.round(100 * c.named / c.total);
    return `<td class="rate ${pct >= 60 ? 'r-hi' : pct >= 25 ? 'r-mid' : 'r-lo'}" title="Named in ${c.named} of ${c.total} answers; last: ${c.last ? 'named' : 'not named'}">${pct}%<small>${c.named} of ${c.total}</small></td>`;
  };
  $('#rateTable').innerHTML = `<thead><tr><th>Prompt</th>${r.engines.map(m => `<th>${esc(engineLabel(m))}</th>`).join('')}<th>Any engine</th></tr></thead><tbody>${
    r.rows.map(row => `<tr><td>${esc(row.prompt)}${stageOf.get(row.prompt) ? `<span class="sub">${esc(STAGE_LABELS[stageOf.get(row.prompt)] || '')}</span>` : ''}</td>
      ${r.engines.map(m => cell(row.cells[m])).join('')}${cell({named: row.named_tests, total: row.tests, last: null})}</tr>`).join('')}</tbody>`;
}
$('#rateRuns').onchange = () => renderRates(true);

/* ---------------------------------------------------------------- reviews */
let REVIEWS = null, rvTimer = null, REV_PID = '';
const starStr = r => r === null || r === undefined ? '' : '★'.repeat(Math.round(r)) + '☆'.repeat(Math.max(0, 5 - Math.round(r)));
async function renderReviews(){
  const p = activeProject();
  $('#reviewsEmpty').classList.toggle('hidden', !!p); $('#reviewsMain').classList.toggle('hidden', !p);
  if (!p) return;
  try{ REVIEWS = await api('/api/reviews?project=' + encodeURIComponent(p.id)); }catch(e){ $('#rvNote').textContent = 'Could not load reviews.'; return; }
  if (REVIEWS.error){ $('#rvNote').textContent = REVIEWS.error; return; }
  const st = REVIEWS.settings || {};
  if (REV_PID !== p.id){ $('#rvGoogle').value = st.google || ''; $('#rvTp').value = st.trustpilot || ''; $('#rvBrand').value = st.brand || ''; $('#rvWeb').checked = st.web !== false; REV_PID = p.id; }
  const L = REVIEWS.latest, s = (L && L.summary) || {};
  const dfs = ((SETTINGS || {}).dataforseo || {}).ready;
  $('#rvCheck').disabled = REVIEWS.running || !dfs;
  $('#rvNote').textContent = !dfs ? 'Add a DataForSEO login in Settings first.' : REVIEWS.running ? `${REVIEWS.step || 'Working'}…` : REVIEWS.error ? REVIEWS.error
    : L ? `Last checked ${L.at.slice(0, 16)}.${(L.errors || []).length ? ' ' + L.errors.join(' ') : ''}` : 'Not checked yet.';
  const g = (L && L.google) || null, tp = (L && L.trustpilot) || null, w = (L && L.web) || null;
  const card = (label, score, sub, good, fair) => `<div class="scard">${dialSvg(score, good, fair)}<div><div class="sl">${esc(label)}</div><div class="ss">${sub}</div></div></div>`;
  $('#rvCards').innerHTML = !L ? '' : card('Review score', s.score, s.score === null || s.score === undefined ? 'Needs a Google or Trustpilot rating' : 'Average rating as a percentage', 85, 70)
    + card('Google', g && g.rating ? Math.round(g.rating / 5 * 100) : null, g && g.rating ? `<span class="stars">${starStr(g.rating)}</span> ${g.rating} from ${g.count || 0} reviews` : 'No Google reviews found', 85, 70)
    + card('Trustpilot', tp && tp.rating ? Math.round(tp.rating / 5 * 100) : null, tp && tp.rating ? `<span class="stars">${starStr(tp.rating)}</span> ${tp.rating} from ${tp.count || 0} reviews` : (st.trustpilot ? 'No Trustpilot reviews found' : 'Not tracked'), 85, 70)
    + card('Web sentiment', w && w.total ? Math.round(100 * w.positive / Math.max(1, w.positive + w.negative + w.neutral)) : null, w && w.total ? `${w.total.toLocaleString()} mentions, ${w.negative.toLocaleString()} negative, ${w.forums.toLocaleString()} in forums` : 'No web mentions found', 60, 40);
  const th = L && L.themes;
  $('#rvThemes').innerHTML = !L ? '<div class="note" style="margin:0">Run a check to see what customers praise and complain about.</div>'
    : !th ? '<div class="note" style="margin:0">Not enough review text to summarise.</div>'
    : `<div class="themes"><h3>Praised</h3><ul>${(th.praise || []).map(x => `<li>${esc(x)}</li>`).join('') || '<li>Nothing stands out.</li>'}</ul>
      <h3>Complaints</h3><ul>${(th.complaints || []).map(x => `<li>${esc(x)}</li>`).join('') || '<li>None found.</li>'}</ul>
      <h3>What to do</h3><ul>${(th.actions || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>
      <p class="note">Review tasks are on the <a class="links" style="margin:0" href="#/tasks" onclick="store('abvc_tcat','reviews')">Tasks</a> board.</p>`;
  $('#rvWebOut').innerHTML = !w ? '<div class="note" style="margin:0">Not tracked or nothing found.</div>'
    : `<p class="note" style="margin-top:0">Mentions of the brand across news, blogs, forums and other sites, from DataForSEO's index.</p>
      <div class="barlist">${bars([['Positive', w.positive, false], ['Neutral', w.neutral, false], ['Negative', w.negative, false]])}</div>
      <div class="subhead">Sites mentioning the brand most</div><ul class="gaplist rivlist">${(w.top_domains || []).map(d => `<li>${esc(d.domain)} <span class="where">${Number(d.count || 0).toLocaleString()} mentions</span></li>`).join('') || '<li class="note" style="margin:0">None.</li>'}</ul>`;
  const items = ((g && g.items) || []).concat((tp && tp.items) || []).slice(0, 40);
  $('#rvList').innerHTML = items.length ? items.map(i => `<li><span class="stars">${starStr(i.rating)}</span> <span class="chip na">${esc(i.source)}</span>
      ${i.rating !== null && i.rating <= 3 && i.source === 'Google' ? (i.replied ? '<span class="chip ok">Replied</span>' : '<span class="chip bad">No reply</span>') : ''}
      <div style="margin-top:4px">${esc(i.text || '(no text)')}</div><span class="where">${esc(i.author || '')}${i.date ? ' · ' + esc(i.date.slice(0, 10)) : ''}</span></li>`).join('')
    : '<li class="note" style="margin:0">No reviews collected yet.</li>';
  const h = REVIEWS.history || [];
  $('#rvHistory').innerHTML = h.length ? `<thead><tr><th>Checked</th><th>Score</th><th>Google</th><th>Trustpilot</th><th>Positive · neutral · negative</th><th>Web mentions</th></tr></thead><tbody>${
    h.map(x => `<tr><td class="num">${esc(x.at.slice(0, 16))}</td><td class="num">${x.score ?? '–'}</td><td class="num">${x.google_rating ?? '–'}${x.google_count ? ` (${x.google_count})` : ''}</td>
      <td class="num">${x.tp_rating ?? '–'}${x.tp_count ? ` (${x.tp_count})` : ''}</td><td class="num">${x.positive || 0} · ${x.neutral || 0} · ${x.negative || 0}</td><td class="num">${x.web_total ?? '–'}</td></tr>`).join('')}</tbody>`
    : '<tbody><tr><td class="note">No checks yet.</td></tr></tbody>';
  clearTimeout(rvTimer);
  if (REVIEWS.running) rvTimer = setTimeout(() => { if (currentPage() === 'reviews') renderReviews(); }, 5000);
}
$('#rvCheck').onclick = async () => {
  const p = activeProject(); if (!p) return;
  const r = await post('/api/reviews/check', {project_id: p.id, google: $('#rvGoogle').value, trustpilot: $('#rvTp').value, brand: $('#rvBrand').value, web: $('#rvWeb').checked});
  if (r.error){ $('#rvNote').textContent = r.error; return; }
  renderReviews();
};

/* ---------------------------------------------------------------- MCP connection */
function renderMcp(s){
  const tok = s.mcp_token;
  $('#mcpBox').innerHTML = tok ? `<div class="row" style="gap:8px"><code id="mcpUrl">${esc(location.origin + '/mcp/' + tok)}</code><a class="links" style="margin:0" id="mcpCopy">Copy</a></div>`
    : '<div class="note" style="margin:0">Not set up.</div>';
  $('#mcpCreate').textContent = tok ? 'Regenerate address' : 'Create connector address';
  $('#mcpOff').classList.toggle('hidden', !tok);
  if (tok) $('#mcpCopy').onclick = () => navigator.clipboard.writeText($('#mcpUrl').textContent).then(() => { $('#mcpNote').textContent = 'Copied.'; });
}
$('#mcpCreate').onclick = async () => {
  if ((SETTINGS || {}).mcp_token && !confirm('Regenerate the address? Connectors using the old one will stop working.')) return;
  const s = await post('/api/mcp/token', {action: 'create'}); applySettings(s); $('#mcpNote').textContent = 'Ready. Add this address as a custom connector.';
};
$('#mcpOff').onclick = async () => {
  if (!confirm('Turn off the MCP connection? Connectors using it will stop working.')) return;
  const s = await post('/api/mcp/token', {action: 'off'}); applySettings(s); $('#mcpNote').textContent = 'Turned off.';
};

/* ---------------------------------------------------------------- AI traffic */
let TRAFFIC = null, GPROPS = null;
const chg = v => v === null || v === undefined ? '' : `<span class="chg ${v > 0 ? 'up' : v < 0 ? 'down' : ''}">${v > 0 ? '+' : ''}${v}%</span>`;
const numCard = (label, value, sub) => `<div class="scard num"><div><div class="sl">${esc(label)}</div><div class="sv">${value}</div><div class="ss">${sub}</div></div></div>`;
async function renderTraffic(){
  const p = activeProject();
  $('#trafficEmpty').classList.toggle('hidden', !!p); $('#trafficMain').classList.toggle('hidden', !p);
  if (!p) return;
  const g = (SETTINGS || {}).google || {};
  $('#trNoGoogle').classList.toggle('hidden', !!g.connected);
  if (g.connected && !GPROPS){
    try{ GPROPS = await api('/api/google/properties'); }catch(e){ GPROPS = {ga4: [], gsc: [], errors: ['Could not load the Google properties.']}; }
  }
  const host = hostOf(p.site);
  const ga = (GPROPS || {}).ga4 || [], gs = (GPROPS || {}).gsc || [];
  const gaPick = p.ga4_property || '', gsPick = p.gsc_site || (gs.find(s => s.site.replace(/^sc-domain:/, '').replace(/^https?:\/\/(www\.)?/, '').replace(/\/$/, '') === host) || {}).site || '';
  $('#trGa4').innerHTML = '<option value="">Not linked</option>' + ga.map(x => `<option value="${esc(x.id)}" ${x.id === gaPick ? 'selected' : ''}>${esc(x.name)} (${esc(x.account || '')})</option>`).join('');
  $('#trGsc').innerHTML = '<option value="">Not linked</option>' + gs.map(x => `<option value="${esc(x.site)}" ${x.site === gsPick ? 'selected' : ''}>${esc(x.site)}</option>`).join('');
  try{ TRAFFIC = await api('/api/traffic?project=' + encodeURIComponent(p.id)); }catch(e){ TRAFFIC = {}; }
  if (TRAFFIC.days) $('#trDays').value = String(TRAFFIC.days);
  $('#trNote').textContent = ((GPROPS || {}).errors || []).concat(TRAFFIC.errors || []).join(' ') || (TRAFFIC.fetched_at ? `Last refreshed ${TRAFFIC.fetched_at.slice(0, 16)}.` : (p.ga4_property || p.gsc_site ? 'Not refreshed yet.' : 'Link GA4 or Search Console, save, then refresh.'));
  drawTraffic();
}
function drawTraffic(){
  const t = TRAFFIC || {}, a = t.ga4, s = t.gsc, d = t.days || 28;
  $('#trCards').innerHTML = (a ? numCard('AI visits', a.ai_sessions.toLocaleString(), `last ${d} days ${chg(a.ai_change)}`)
      + numCard('Share of all visits', a.share === null ? '–' : a.share + '%', `${a.all_sessions.toLocaleString()} visits in total`)
      + numCard('Engagement', a.ai_engagement === null ? '–' : a.ai_engagement + '%', `of AI visits are engaged; organic search ${a.organic_engagement === null ? '–' : a.organic_engagement + '%'}`)
      + numCard('Key events from AI', a.key_events.toLocaleString(), a.revenue ? `revenue ${a.revenue.toLocaleString()}` : 'conversions set up in GA4') : '')
    + (s ? numCard('Search clicks', s.clicks.toLocaleString(), `${s.impressions.toLocaleString()} impressions ${chg(s.clicks_change)}`) : '');
  $('#trEngines').innerHTML = a && a.engines.length ? `<thead><tr><th>Assistant</th><th>Visits</th><th>Change</th><th>Engaged</th><th>Key events</th>${a.revenue ? '<th>Revenue</th>' : ''}</tr></thead><tbody>${
    a.engines.map(e => `<tr><td><strong>${esc(e.name)}</strong><span class="sub">${esc(e.sources.join(', '))}</span></td><td class="num">${e.sessions.toLocaleString()}</td>
      <td class="num">${chg(e.change) || (e.prev ? '' : 'new')}</td><td class="num">${e.engagement === null ? '–' : e.engagement + '%'}</td><td class="num">${e.key_events}</td>${a.revenue ? `<td class="num">${e.revenue.toLocaleString()}</td>` : ''}</tr>`).join('')}</tbody>`
    : `<tbody><tr><td class="note">${a ? 'No visits from AI assistants in this period.' : 'Link a GA4 property and refresh.'}</td></tr></tbody>`;
  $('#trEngNote').textContent = a ? 'Counted from the session source in GA4. Some AI visits arrive without a source (for example from apps) and show up as direct traffic, so these numbers are a minimum.' : '';
  const daily = (a && a.daily) || [];
  const max = Math.max(1, ...daily.map(x => x.sessions));
  $('#trDaily').innerHTML = daily.length ? `<div class="daybars">${daily.map(x => `<div class="day" title="${esc(x.date)}: ${x.sessions}"><span class="real" style="height:${Math.round(100 * x.sessions / max)}%"></span></div>`).join('')}</div>
    <div class="daylabels"><span>${esc(fmtYmd(daily[0].date))}</span><span>${esc(fmtYmd(daily[daily.length - 1].date))}</span></div>` : '<div class="note" style="margin:0">No daily data yet.</div>';
  $('#trPages').innerHTML = a && a.pages.length ? `<thead><tr><th>Landing page</th><th>Visits</th><th>Key events</th></tr></thead><tbody>${
    a.pages.map(x => `<tr><td class="url">${esc(x.page)}</td><td class="num">${x.sessions}</td><td class="num">${x.key_events}</td></tr>`).join('')}</tbody>` : '';
  $('#trGscPanel').classList.toggle('hidden', !s);
  if (s){
    $('#trGscNote').innerHTML = `${esc(s.from)} to ${esc(s.to)}: ${s.clicks.toLocaleString()} clicks ${chg(s.clicks_change)}, ${s.impressions.toLocaleString()} impressions ${chg(s.impressions_change)}, CTR ${s.ctr}%, average position ${s.position}.`;
    const qt = rows => rows.length ? `<thead><tr><th>Search</th><th>Clicks</th><th>Impressions</th><th>Position</th></tr></thead><tbody>${rows.map(r => `<tr><td>${esc(r.key)}</td><td class="num">${r.clicks}</td><td class="num">${r.impressions}</td><td class="num">${r.position}</td></tr>`).join('')}</tbody>`
      : '<tbody><tr><td class="note">None in this period.</td></tr></tbody>';
    $('#trQuestions').innerHTML = qt(s.questions); $('#trQueries').innerHTML = qt(s.queries);
  }
}
const fmtYmd = v => v && v.length === 8 ? `${v.slice(0, 4)}-${v.slice(4, 6)}-${v.slice(6)}` : (v || '');
$('#trLink').onclick = async () => {
  const p = activeProject(); if (!p) return;
  const r = await post('/api/google/link', {project_id: p.id, ga4_property: $('#trGa4').value, gsc_site: $('#trGsc').value});
  if (r.error){ $('#trNote').textContent = r.error; return; }
  p.ga4_property = $('#trGa4').value; p.gsc_site = $('#trGsc').value;
  $('#trNote').textContent = 'Saved. Click “Refresh data”.';
};
$('#trRefresh').onclick = async () => {
  const p = activeProject(); if (!p) return;
  if ($('#trGa4').value !== (p.ga4_property || '') || $('#trGsc').value !== (p.gsc_site || '')) await $('#trLink').onclick();
  $('#trRefresh').disabled = true; $('#trNote').textContent = 'Fetching from Google…';
  try{
    const r = await post('/api/traffic/refresh', {project_id: p.id, days: $('#trDays').value});
    if (r.error){ $('#trNote').textContent = r.error; return; }
    TRAFFIC = r; drawTraffic();
    $('#trNote').textContent = (r.errors || []).join(' ') || `Refreshed ${r.fetched_at.slice(0, 16)}.`;
  }catch(e){ $('#trNote').textContent = 'Could not fetch: ' + e.message; }
  finally{ $('#trRefresh').disabled = false; }
};

/* ---------------------------------------------------------------- Google connection (settings) */
function renderGoogle(s){
  const g = s.google || {};
  $('#gRedirect').textContent = location.origin + '/oauth/google/callback';
  if (document.activeElement !== $('#gClientId')) $('#gClientId').value = g.client_id || '';
  $('#gClientSecret').placeholder = g.secret_set ? 'Saved (enter a new one to replace it)' : '';
  $('#gConnect').textContent = g.connected ? 'Reconnect' : 'Connect Google account';
  $('#gConnect').classList.toggle('off', !(g.client_id && g.secret_set));
  $('#gDisconnect').classList.toggle('hidden', !g.connected);
  $('#gNote').textContent = g.error ? g.error : g.connected ? `Connected as ${g.email || 'your Google account'}.` : (g.client_id && g.secret_set ? 'Ready to connect.' : 'Add the client ID and secret first.');
}
$('#gRedirectCopy').onclick = () => navigator.clipboard.writeText($('#gRedirect').textContent).then(() => { $('#gNote').textContent = 'Redirect URI copied.'; });
$('#gSave').onclick = async () => {
  const s = await post('/api/settings', {google_client: {client_id: $('#gClientId').value, client_secret: $('#gClientSecret').value}});
  if (s.error){ $('#gNote').textContent = s.error; return; }
  $('#gClientSecret').value = ''; applySettings(s);
};
$('#gDisconnect').onclick = async () => {
  if (!confirm('Disconnect the Google account? AI traffic data will stop refreshing until you connect again.')) return;
  const s = await post('/api/google/disconnect', {}); GPROPS = null; applySettings(s);
};

/* ---------------------------------------------------------------- agency navigation and portfolio */
let PORTFOLIO = null;
function renderClientCard(){
  const p = activeProject();
  $('#ccAvatar').textContent = p ? initialOf(p.name) : '?';
  $('#ccSite').textContent = p ? (hostOf(p.site) || p.site) : 'Choose a client';
  $('#wsNav').classList.toggle('noclient', !p);
}
const NAV_OPEN_KEY = 'abvc_navgroups';
function setupNavGroups(){
  const mobile = window.matchMedia('(max-width:860px)');
  const saved = (load(NAV_OPEN_KEY) || '').split(',').filter(Boolean);
  $$('details.navgroup').forEach(d => {
    d.open = mobile.matches || saved.includes(d.dataset.group);
    d.addEventListener('toggle', () => {
      if (mobile.matches) return;
      store(NAV_OPEN_KEY, $$('details.navgroup').filter(x => x.open).map(x => x.dataset.group).join(','));
    });
  });
  mobile.addEventListener('change', () => { if (mobile.matches) $$('details.navgroup').forEach(d => { d.open = true; }); });
}
function openNavGroupFor(page){
  const a = document.querySelector(`.nav a[data-page="${page}"]`);
  const g = a && a.closest('details.navgroup');
  if (g && !g.open) g.open = true;
}
async function renderPortfolio(){
  try{ PORTFOLIO = await api('/api/portfolio'); }catch(e){ return; }
  drawPortfolio();
}
function drawPortfolio(){
  const rows = (PORTFOLIO && PORTFOLIO.clients) || [];
  const active = $('#projectSel').value;
  const alerts = rows.filter(r => r.alert).length, high = rows.reduce((a, r) => a + (r.high || 0), 0);
  const visits = rows.reduce((a, r) => a + (r.ai_visits || 0), 0), withVisits = rows.filter(r => r.ai_visits !== null && r.ai_visits !== undefined).length;
  const ps = (big, small) => `<div class="ps"><b>${big}</b><span>${small}</span></div>`;
  $('#portSum').innerHTML = rows.length ? ps(rows.length, rows.length === 1 ? 'client' : 'clients') + ps(alerts, alerts === 1 ? 'client with a new problem' : 'clients with new problems')
    + ps(high, 'open high-priority tasks') + ps(withVisits ? visits.toLocaleString() : '–', withVisits ? `AI visits across ${plural(withVisits, 'client')}` : 'AI visits (connect Google Analytics)') : '';
  const sort = $('#portSort').value;
  const num = v => v === null || v === undefined ? -1 : v;
  const sorted = rows.slice().sort((a, b) => sort === 'name' ? a.name.localeCompare(b.name)
    : sort === 'visibility' ? num(b.visibility) - num(a.visibility)
    : sort === 'visits' ? num(b.ai_visits) - num(a.ai_visits)
    : (b.alert - a.alert) || (b.high - a.high) || (num(a.visibility) - num(b.visibility)) || a.name.localeCompare(b.name));
  const change = (v, unit) => v === null || v === undefined || v === 0 ? '' : `<span class="chg ${v > 0 ? 'up' : v < 0 ? 'down' : ''}">${v > 0 ? '+' : ''}${v}${unit}</span>`;
  const mon = r => {
    const m = r.monitor || {};
    if (r.running) return `<span class="chip na">${esc(r.running)}…</span>`;
    if (!m.enabled) return '<span class="note" style="margin:0">Off</span>';
    if (!m.last_summary) return `<span class="chip na">Scheduled</span><span class="sub">${esc(fmtWhen(m.next_run))}</span>`;
    return `<span class="chip ${r.alert ? 'bad' : m.last_summary === 'First check' ? 'na' : 'ok'}">${esc(m.last_summary)}</span><span class="sub">${esc((m.last_run || '').slice(0, 10))}</span>`;
  };
  $('#portTable').innerHTML = rows.length ? `<thead><tr><th>Client</th><th>AI visibility</th><th>AI visits</th><th>Reviews</th><th>Open tasks</th><th>Monitoring</th><th></th></tr></thead><tbody>${
    sorted.map(r => `<tr data-open="${esc(r.id)}" class="${r.id === active ? 'cur' : ''}">
      <td class="client"><div class="cl"><span class="avatar" aria-hidden="true">${esc(initialOf(r.name))}</span><div><strong>${esc(r.name)}</strong><span class="sub">${esc(hostOf(r.site) || r.site)}</span></div></div></td>
      <td>${r.visibility === null || r.visibility === undefined ? '<span class="note" style="margin:0">No test yet</span>'
        : `<span class="big">${r.visibility}</span> ${change(r.visibility_change, '')}<span class="sub">named on ${r.named_q ?? '–'} of ${r.questions ?? '–'}, ${esc(r.tested_at)}</span>`}</td>
      <td>${r.ai_visits === null || r.ai_visits === undefined ? '<span class="note" style="margin:0">Not linked</span>' : `<span class="big">${r.ai_visits.toLocaleString()}</span> ${change(r.ai_change, '%')}`}</td>
      <td>${r.reviews === null || r.reviews === undefined ? '<span class="note" style="margin:0">–</span>' : `<span class="big">${r.reviews}</span>`}</td>
      <td>${r.open ? `<span class="big">${r.open}</span>${r.high ? ` <span class="chip bad">${r.high} high</span>` : ''}` : '<span class="note" style="margin:0">None</span>'}</td>
      <td>${mon(r)}</td>
      <td class="acts"><a class="links" style="margin:0" data-edit="${esc(r.id)}">Edit</a></td></tr>`).join('')}</tbody>`
    : '<tbody><tr><td class="note">No clients yet. Click “New client” to add the first one.</td></tr></tbody>';
  $$('#portTable [data-open]').forEach(tr => tr.onclick = e => {
    if (e.target.closest('[data-edit]')) return;
    const p = PROJECTS.find(x => x.id === tr.dataset.open);
    if (p && p.id !== $('#projectSel').value) applyProject(p, true);
    location.hash = '#/dashboard';
  });
  $$('#portTable [data-edit]').forEach(a => a.onclick = () => openProjectForm(PROJECTS.find(p => p.id === a.dataset.edit)));
}
$('#portSort').onchange = drawPortfolio;
setupNavGroups();

/* ---------------------------------------------------------------- costs */
const money = v => { const n = Number(v || 0); return '$' + (n === 0 ? '0' : n < 1 ? n.toFixed(3) : n < 100 ? n.toFixed(2) : n.toFixed(0)); };
async function renderCosts(){
  const sel = $('#costMonth');
  let d;
  try{ d = await api('/api/costs' + (sel.value ? '?month=' + encodeURIComponent(sel.value) : '')); }catch(e){ $('#costNote').textContent = 'Could not load costs.'; return; }
  sel.innerHTML = d.months.map(m => `<option value="${esc(m)}" ${m === d.month ? 'selected' : ''}>${esc(m)}</option>`).join('');
  const ps = (big, small) => `<div class="ps"><b>${big}</b><span>${small}</span></div>`;
  $('#costSum').innerHTML = ps(money(d.total), 'total this month') + ps(money(d.by_provider.OpenRouter), 'OpenRouter') + ps(money(d.by_provider.DataForSEO), 'DataForSEO') + ps(d.calls.toLocaleString(), 'paid requests');
  $('#costNote').textContent = d.calls ? '' : 'No paid requests recorded this month yet. Costs are recorded from now on.';
  $('#costClients').innerHTML = d.by_client.length ? `<thead><tr><th>Client</th><th>OpenRouter</th><th>DataForSEO</th><th>Total</th></tr></thead><tbody>${
    d.by_client.map(c => `<tr><td>${esc(c.name)}<span class="sub">${plural(c.calls, 'request')}</span></td><td class="num">${money(c.OpenRouter)}</td><td class="num">${money(c.DataForSEO)}</td><td class="num"><strong>${money(c.total)}</strong></td></tr>`).join('')}</tbody>`
    : '<tbody><tr><td class="note">Nothing yet.</td></tr></tbody>';
  $('#costFeat').innerHTML = d.by_feature.length ? `<thead><tr><th>Feature</th><th>Cost</th></tr></thead><tbody>${d.by_feature.map(f => `<tr><td>${esc(f.name)}</td><td class="num">${money(f.cost)}</td></tr>`).join('')}</tbody>`
    : '<tbody><tr><td class="note">Nothing yet.</td></tr></tbody>';
  const max = Math.max(0.0001, ...d.by_day.map(x => x.cost));
  $('#costDays').innerHTML = d.by_day.length ? `<div class="daybars">${d.by_day.map(x => `<div class="day" title="Day ${esc(x.day)}: ${money(x.cost)}"><span class="real" style="height:${Math.max(2, Math.round(100 * x.cost / max))}%"></span></div>`).join('')}</div>
    <div class="daylabels"><span>Day ${esc(d.by_day[0].day)}</span><span>Day ${esc(d.by_day[d.by_day.length - 1].day)}</span></div>` : '<div class="note" style="margin:0">No spend yet.</div>';
}
$('#costMonth').onchange = renderCosts;
$('#costBalBtn').onclick = async () => {
  $('#costBal').textContent = 'Checking…';
  try{
    const b = await api('/api/costs/balances');
    const part = (n, x) => x ? `${n}: ${x.error ? esc(x.error) : '<strong>' + money(x.balance) + '</strong> left'}` : `${n}: not connected`;
    $('#costBal').innerHTML = part('OpenRouter', b.OpenRouter) + ' · ' + part('DataForSEO', b.DataForSEO);
  }catch(e){ $('#costBal').textContent = 'Could not check balances.'; }
};

/* ---------------------------------------------------------------- AI accuracy */
let ACC = null, accTimer = null, ACC_PID = '';
async function renderAccuracy(){
  const p = activeProject();
  $('#accEmpty').classList.toggle('hidden', !!p); $('#accMain').classList.toggle('hidden', !p);
  if (!p) return;
  try{ ACC = await api('/api/accuracy?project=' + encodeURIComponent(p.id)); }catch(e){ $('#accNote').textContent = 'Could not load.'; return; }
  if (ACC.error && !ACC.facts && !ACC.runs){ $('#accNote').textContent = ACC.error; return; }
  if (ACC_PID !== p.id){
    $('#accFacts').value = ACC.facts || ACC.suggested || ''; $('#accQs').value = (ACC.questions || []).join('\n'); ACC_PID = p.id;
    $('#accFactsNote').textContent = ACC.facts ? '' : 'Starting point from the client profile. Add or correct facts, or draft them from the website.';
  }
  $('#accEngines').textContent = `Engines: ${(ACC.engines || []).map(engineLabel).join(', ') || 'none'} (from the client's setup). About ${(ACC.questions || []).length * (ACC.engines || []).length} answers.`;
  $('#accRun').disabled = ACC.running;
  $('#accNote').textContent = ACC.running ? `Asking and checking… ${ACC.done} of ${ACC.total} answers` : (ACC.error || '');
  const run = (ACC.runs || [])[0];
  const s = run && run.summary;
  $('#accCards').innerHTML = !s ? '' : `<div class="scard">${dialSvg(s.accuracy, 90, 70)}<div><div class="sl">Accuracy</div><div class="ss">${s.correct} correct and ${s.wrong} wrong claims, ${esc(run.at.slice(0, 16))}</div></div></div>`
    + numCard('Wrong facts', String((s.wrong_list || []).length), 'different things AI gets wrong')
    + numCard('Unverified claims', String(s.unverified), 'not covered by the fact sheet; add facts to check them')
    + numCard('Not recognised', String(s.unrecognised), `of ${s.answers} answers did not know the business`);
  $('#accWrongPanel').classList.toggle('hidden', !s);
  if (s) $('#accWrong').innerHTML = (s.wrong_list || []).length ? s.wrong_list.map(w => `<div class="wrongitem"><div class="w1">${esc(w.topic ? w.topic.charAt(0).toUpperCase() + w.topic.slice(1) : 'Claim')}: “${esc(w.claim)}”</div>
      ${w.correct ? `<div class="w2"><span class="chip ok">Correct</span> ${esc(w.correct)}</div>` : ''}
      <div class="w3">Said by ${esc(w.engines.map(engineLabel).join(', '))}${w.count > 1 ? ` (${w.count} times)` : ''}. <strong>Where to fix:</strong> ${esc(w.fix)}</div></div>`).join('')
      + '<p class="note">These are on the <a class="links" style="margin:0" href="#/tasks">Tasks</a> board and close themselves when AI gets them right.</p>'
    : '<div class="note" style="margin:0">Nothing wrong found against the fact sheet. Nice.</div>';
  $('#accEng').innerHTML = s ? `<thead><tr><th>Engine</th><th>Accuracy</th><th>Correct</th><th>Wrong</th><th>Unverified</th><th>Not recognised</th></tr></thead><tbody>${
    Object.entries(s.by_engine).map(([e, x]) => `<tr><td>${esc(engineLabel(e))}</td><td class="num">${x.accuracy === null ? '–' : x.accuracy + '%'}</td><td class="num">${x.correct}</td><td class="num">${x.wrong}</td><td class="num">${x.unverified}</td><td class="num">${x.unrecognised}${x.errors ? ` <span class="note" style="margin:0">(${x.errors} failed)</span>` : ''}</td></tr>`).join('')}</tbody>`
    : '<tbody><tr><td class="note">Run a check to see results.</td></tr></tbody>';
  $('#accHist').innerHTML = (ACC.runs || []).length ? `<thead><tr><th>Checked</th><th>Accuracy</th><th>Wrong</th><th>Answers</th></tr></thead><tbody>${
    ACC.runs.map(r => `<tr><td class="num">${esc(r.at.slice(0, 16))}</td><td class="num">${r.summary.accuracy ?? '–'}${r.summary.accuracy !== null && r.summary.accuracy !== undefined ? '%' : ''}</td><td class="num">${r.summary.wrong}</td><td class="num">${r.summary.answers}</td></tr>`).join('')}</tbody>`
    : '<tbody><tr><td class="note">No checks yet.</td></tr></tbody>';
  const vchip = v => `<span class="chip ${v === 'correct' ? 'ok' : v === 'wrong' ? 'bad' : 'na'}">${v}</span>`;
  $('#accAnswers').innerHTML = run ? run.results.map(r => `<details class="acc-ans"><summary>${esc(engineLabel(r.engine))}: ${esc(r.question)}
      ${r.error ? '<span class="chip warn">' + esc(r.error) + '</span>' : r.recognised === false ? '<span class="chip warn">Did not know the business</span>' : `<span class="note" style="margin:0"> · ${(r.claims || []).filter(c => c.verdict === 'wrong').length} wrong</span>`}</summary>
      ${r.answer ? `<div class="ans">${esc(r.answer)}</div>` : ''}
      ${(r.claims || []).map(c => `<div class="claim">${vchip(c.verdict)}<div>${esc(c.claim)}${c.verdict === 'wrong' && c.correct ? `<span class="fix">Correct: ${esc(c.correct)}</span>` : ''}</div></div>`).join('')}</details>`).join('')
    : '<div class="note" style="margin:0">Run a check to see each answer and its claims.</div>';
  clearTimeout(accTimer);
  if (ACC.running) accTimer = setTimeout(() => { if (currentPage() === 'accuracy') renderAccuracy(); }, 4000);
}
const accQuestions = () => $('#accQs').value.split('\n').map(x => x.trim()).filter(Boolean);
$('#accSaveFacts').onclick = async () => {
  const p = activeProject(); if (!p) return;
  const r = await post('/api/accuracy/save', {project_id: p.id, facts: $('#accFacts').value, questions: accQuestions()});
  $('#accFactsNote').textContent = r.error || 'Saved.';
};
$('#accDraft').onclick = async () => {
  const p = activeProject(); if (!p) return;
  if ($('#accFacts').value.trim() && !confirm('Replace the fact sheet with a draft from the website?')) return;
  $('#accDraft').disabled = true; $('#accFactsNote').textContent = 'Reading the website…';
  try{
    const r = await post('/api/accuracy/draft', {project_id: p.id});
    if (r.error){ $('#accFactsNote').textContent = r.error; return; }
    $('#accFacts').value = r.facts; $('#accFactsNote').textContent = 'Drafted from the website. Check each line, then save.';
  }catch(e){ $('#accFactsNote').textContent = 'Could not draft: ' + e.message; }
  finally{ $('#accDraft').disabled = false; }
};
$('#accRun').onclick = async () => {
  const p = activeProject(); if (!p) return;
  const r = await post('/api/accuracy/start', {project_id: p.id, facts: $('#accFacts').value, questions: accQuestions()});
  if (r.error){ $('#accNote').textContent = r.error; return; }
  renderAccuracy();
};

/* ---------------------------------------------------------------- prospects */
let PROS = null, prTimer = null;
async function renderProspects(){
  try{ PROS = await api('/api/prospects'); }catch(e){ $('#prNote').textContent = 'Could not load prospects.'; return; }
  const n = Number($('#prCount').value), eng = PROS.engines || [];
  $('#prNote').textContent = eng.length ? `Asks ${n} buyer questions on ${eng.map(engineLabel).join(', ')}: ${n * eng.length} answers${PROS.dfs ? `, roughly $${(n * eng.length * 0.006).toFixed(2)} with position finding` : ''}. Takes about 5 to 15 minutes.` : 'Add AI models in Settings first.';
  const rows = PROS.prospects || [];
  $('#prTable').innerHTML = rows.length ? `<thead><tr><th>Prospect</th><th>Audited</th><th>Result</th><th></th></tr></thead><tbody>${rows.map(x => {
    const s = x.summary || {};
    const res = x.running || x.status === 'running' ? `<span class="chip na">${esc(x.step || 'Working')}…</span>`
      : x.status === 'failed' ? `<span class="chip bad">Failed</span><span class="sub">${esc(x.error || '')}</span>`
      : `<strong>Named on ${s.named_q ?? '–'} of ${s.questions ?? '–'}</strong>${(s.rivals || [])[0] ? `<span class="sub">${esc(s.rivals[0].name)}: ${s.rivals[0].q}</span>` : ''}`;
    const acts = x.status === 'done' ? `<a class="links" style="margin:0" href="/r/${esc(x.report_id)}" target="_blank" rel="noopener">Open snapshot</a>
        <a class="links" style="margin:0 0 0 10px" href="/r/${esc(x.report_id)}.pdf">PDF</a>
        ${x.client_id ? '<span class="chip ok" style="margin-left:10px">Client</span>' : `<button class="ghost" style="min-height:32px;padding:4px 10px;margin-left:10px" data-prconv="${esc(x.id)}">Make client</button>`}` : '';
    return `<tr><td><strong>${esc(x.name)}</strong><span class="sub">${esc(hostOf(x.site) || x.site)}</span></td><td class="num">${esc((x.created_at || '').slice(0, 16))}</td>
      <td>${res}</td><td class="acts" style="white-space:nowrap">${acts}${x.running ? '' : `<a class="links" style="margin:0 0 0 10px" data-prdel="${esc(x.id)}">Delete</a>`}</td></tr>`;
  }).join('')}</tbody>` : '<tbody><tr><td class="note">No audits yet.</td></tr></tbody>';
  $$('[data-prconv]').forEach(b => b.onclick = async () => {
    b.disabled = true;
    const r = await post('/api/prospects/convert', {id: b.dataset.prconv});
    if (r.error){ b.disabled = false; $('#prNote').textContent = r.error; return; }
    await loadProjects();
    const p = PROJECTS.find(x => x.id === r.id);
    if (p) applyProject(p, true);
    location.hash = '#/dashboard';
  });
  $$('[data-prdel]').forEach(a => a.onclick = async () => {
    if (!confirm('Delete this audit and its snapshot?')) return;
    const r = await post('/api/prospects/delete', {id: a.dataset.prdel});
    if (r.error){ $('#prNote').textContent = r.error; return; }
    renderProspects();
  });
  clearTimeout(prTimer);
  if (rows.some(x => x.running || x.status === 'running')) prTimer = setTimeout(() => { if (currentPage() === 'prospects') renderProspects(); }, 4000);
}
$('#prCount').onchange = renderProspects;
$('#prRun').onclick = async () => {
  const url = $('#prUrl').value.trim();
  if (!url){ $('#prNote').textContent = 'Enter the prospect’s website.'; return; }
  $('#prRun').disabled = true;
  try{
    const r = await post('/api/prospects/start', {url, count: Number($('#prCount').value)});
    if (r.error){ $('#prNote').textContent = r.error; return; }
    $('#prUrl').value = ''; renderProspects();
  }catch(e){ $('#prNote').textContent = 'Could not start: ' + e.message; }
  finally{ $('#prRun').disabled = false; }
};

/* ---------------------------------------------------------------- helper text */
// Plain-language explanations, keyed by the label shown in the app. A "page:label" key wins over a plain label on that page.
const GLOSS = {
  // scores and summary figures
  'ai visibility': 'A 0 to 100 score from the latest AI answer test. Each answer earns up to 40 points for naming the client, up to 40 for citing their site (more for a higher position) and up to 20 for describing them positively; the score is the average across all answers.',
  'geo score': 'Generative engine optimization score: how ready the site is for AI tools to read and quote. Page readiness counts 50%, AI crawler access 40% and having an llms.txt file 10%.',
  'site health': 'The share of pages in the latest site scan without problems. Pages with errors count against it fully, pages with warnings partly.',
  'page speed': 'Google PageSpeed’s mobile score for the homepage, from 0 to 100. 90 or more is good, 50 to 89 needs work, below 50 is slow.',
  'review score': 'The average star rating across Google and Trustpilot, shown as a percentage (4.5 stars = 90). 10 points are taken off when there are fewer than 20 reviews in total, because a few reviews are less convincing.',
  'reviews': 'The review score: the average Google and Trustpilot star rating as a percentage, minus 10 when there are fewer than 20 reviews.',
  'web sentiment': 'Of the mentions of the brand found on news sites, blogs and forums, the share that read as positive.',
  'ai visits': 'Visits Google Analytics credits to AI assistants such as ChatGPT, Perplexity, Gemini, Copilot and Claude. It is a minimum: visits from apps that hide where they came from are counted as direct traffic.',
  'ai traffic': 'Visits Google Analytics credits to AI assistants such as ChatGPT, Perplexity, Gemini, Copilot and Claude, with the change against the period before.',
  'share of all visits': 'AI visits as a percentage of all visits to the site in the same period.',
  'engagement': 'The share of AI visits that Google Analytics counts as engaged: staying 10 seconds or more, viewing 2 or more pages, or completing a key event. Compared with organic search to show whether AI visitors are as interested.',
  'engaged': 'The share of visits Google Analytics counts as engaged: 10 seconds or more, 2 or more pages, or a key event.',
  'key events': 'Actions you marked as important in Google Analytics, such as form sends, calls or purchases (formerly “conversions”).',
  'key events from ai': 'Key events (form sends, calls, purchases and other actions marked as important in Google Analytics) completed during visits from AI assistants.',
  'search clicks': 'Clicks from Google Search to the site in the period, from Search Console, with the change against the period before.',
  'work completed': 'Tasks finished since the previous report. “Verified fixed” means a refresh confirmed the problem is gone.',
  'open tasks': 'Tasks still to do: pending, in progress or in review.',
  'accuracy': 'Of the claims AI made about the business that the fact sheet can confirm or contradict, the share that were correct.',
  'wrong facts': 'Different things AI assistants state about the business that contradict the fact sheet.',
  'unverified claims': 'Claims AI made that the fact sheet doesn’t cover, so they can’t be checked. Add the fact to the fact sheet to check them next time.',
  'unverified': 'Claims the fact sheet doesn’t cover, so they can’t be checked either way.',
  'not recognised': 'Answers where the AI assistant didn’t know the business at all, a sign it has too little information about it.',
  'correct': 'Claims the fact sheet confirms.',
  'wrong': 'Claims that contradict the fact sheet.',

  // AI answers
  'share of voice': 'How often each brand is named in the AI answers of this test, compared with the others. The number in brackets is the share of all answers. A bigger share of voice means AI recommends that brand more often.',
  'named in answers': 'How many answers mention the brand by name, with the share of all answers in brackets.',
  'cited as a source': 'How many answers link to the brand’s website as one of their sources, with the share of all answers in brackets. Being cited sends visitors and builds trust.',
  'answer audit': 'A summary of the test in the style of a client audit: on how many questions the client is named, how often they reach a top 3 place, and who AI names instead.',
  'who ai names instead': 'Other firms the AI answers name, ranked by the number of questions they appear on. These are the competitors AI actually recommends, which may differ from the ones you listed.',
  'engine by engine': 'For each AI engine, how many of its answers name the client. Engines often disagree, so this shows where the client is strong or weak.',
  'by funnel stage': 'Results grouped by how close the person asking is to buying: top of funnel (exploring), middle (comparing) and bottom (ready to choose). Bottom-of-funnel questions matter most for leads.',
  'visibility rate by prompt': 'How often each question named the client across several recent tests, for each engine. AI answers change from run to run, so a rate over several tests is more reliable than one result.',
  'any engine': 'The share of tests in which at least one engine named the client for that question.',
  'competitor research': 'Compares the client with one competitor at a time: the questions that competitor wins, the pages of theirs AI uses as sources, and how both do on each engine and over time.',
  "questions they win and you don't": 'Questions where at least one engine names this competitor and no engine names the client. Each one is a candidate for a page that answers it directly.',
  'their pages ai cites': 'Pages on the competitor’s website that AI answers used as sources, so you can see what content earns them citations.',
  'your pages ai cites': 'Pages on the client’s website that AI answers used as sources.',
  'over time': 'How many questions the client and this competitor were named on in each recent test.',
  'you named': 'Answers on this engine that name the client.',
  'your average position': 'The client’s average place among the firms each answer names (1 = named first). Lower is better.',
  'their average position': 'The competitor’s average place among the firms each answer names (1 = named first). Lower is better.',
  'best position': 'The highest place the client reached in any answer to this question (1 = named first).',
  'market view': 'How often each brand is mentioned across DataForSEO’s large database of real Google AI Overview and ChatGPT answers, beyond your own test questions. A wider view of who AI talks about in the market.',
  'ai search volume': 'DataForSEO’s estimate of how often people ask AI assistants questions where this brand is mentioned, per month.',
  'results by question and model': 'Every question against every engine. #N is the client’s place among the firms named, “cited” means the client’s site was a source, and a dash means the answer didn’t name them.',
  'sources ai cited': 'Websites the AI answers used as sources. Often-cited third-party sites (directories, review sites, media) are where being listed or mentioned helps most.',
  'whose site': 'Whether a cited website belongs to the client, a competitor you listed, or a third party.',
  'cited in': 'How many answers used this website as a source, out of all answers in the test.',
  'citation opportunities': 'Third-party pages that AI cited in answers where the client’s site wasn’t cited. Getting listed, reviewed or mentioned on them can help AI recommend the client.',
  'question ideas': 'Questions real customers might ask AI assistants, suggested by AI from the client’s website. Pick the ones that match what the client sells.',
  'prompt': 'A question asked to the AI engines exactly as a customer might type it.',

  // site and page checks
  'pages ai crawlers read': 'Pages AI crawlers requested in the uploaded log, and how often.',
  'errors crawlers got': 'Requests from AI crawlers that got an error instead of the page. Each one is a page AI couldn’t read.',
  'fake bots': 'Visitors that called themselves an AI crawler but came from an address the AI company doesn’t use. Usually scrapers in disguise.',
  'claimed to be': 'The crawler name the visitor gave in its user agent.',
  'identity': 'Whether the visitor’s IP address belongs to the AI company it claims to be.',
  'what ai reads first': 'The opening of the page as an AI crawler receives it. AI tools lean heavily on the first lines, so a direct answer here matters.',
  'page outline': 'The page’s headings in order, as AI tools see the structure.',
  'ai rewrite suggestions': 'AI-drafted changes that would make the page easier to understand and quote, such as a clearer opening or question-style headings.',
  'text only visible after javascript': 'Text that appears only once the page’s JavaScript runs. Many AI crawlers don’t run JavaScript, so they never see it.',
  'numbers only visible after javascript': 'Figures (such as animated counters) that appear only after JavaScript runs. AI crawlers that don’t run JavaScript see 0 or nothing.',
  'headings added by javascript': 'Headings that exist only after JavaScript runs, so most AI crawlers miss them.',
  'links added by javascript': 'Links that exist only after JavaScript runs, so most AI crawlers can’t follow them.',
  'animated counters': 'Numbers that count up on screen. In the raw page they often read 0, so AI quotes the wrong figure.',
  'where competitors are ahead': 'Checks where at least one competitor scores better than the client.',
  'missing required': 'Properties schema.org requires for this type that the page leaves out. Search engines may ignore the block until they are added.',
  'key properties present': 'The important properties this structured data block does include.',
  'what ai tools can read from your structured data': 'Facts stated in the page’s structured data (JSON-LD), which AI tools and search engines read reliably.',
  'robots.txt builder': 'Choose which AI crawlers may read the site; it writes the robots.txt rules to paste in.',
  'details per bot': 'What each crawler received when it asked for the page: status, size and the text it could read.',
  'issues': 'Problems found on the scanned pages, grouped by type, with how many pages have each.',

  // agency, tasks, monitoring, costs
  'portfolio': 'All clients with their latest results. “Needs attention” sorting puts new problems and high-priority tasks first.',
  'next tasks': 'The most important open tasks for this client, highest priority first.',
  'ai visibility over time': 'The visibility score of each recent AI answer test, oldest to newest.',
  'schedule': 'How often monitoring re-checks this client.',
  'checks': 'What each scheduled run includes for this client.',
  'last result': 'What the latest monitoring run found compared with the run before.',
  'by client': 'What OpenRouter and DataForSEO charged for each client this month.',
  'by feature': 'What each part of the tool cost this month.',
  'balances': 'Credit left on your OpenRouter and DataForSEO accounts.',
  'client portal': 'A sign-in page where a client sees their own results, reports and work in progress, but nothing else.',
  'web mentions': 'Mentions of the brand across news, blogs, forums and other sites from DataForSEO’s index, sorted into positive, neutral and negative.',
  'what customers say': 'What customers praise and complain about most, summarized by AI from the collected reviews.',
  'fact sheet': 'The verified facts AI answers are checked against, one per line. Only include facts you are sure of.',
  'what ai gets wrong': 'Wrong claims AI assistants made about the business, with the correct fact and where to fix it so AI learns the right answer.',
  'question-style searches': 'Google searches phrased as questions (who, what, how, best…). People ask AI assistants the same kind of questions, so they make good page topics.',
  'impressions': 'How often the site appeared in Google results, whether or not someone clicked.',

  // settings
  'mcp connection': 'A private address that lets Claude or ChatGPT read this tool’s data, so you can ask things like “which tasks are open for this client?” in a chat.',
  'real ai apps and google (dataforseo)': 'DataForSEO captures answers from the real ChatGPT and Gemini apps and from Google AI Overviews and AI Mode, instead of the model APIs. It also powers reviews and the market view.',
  'models': 'The AI models (through OpenRouter) you can test with.',

  'visibility over time': 'The visibility score of each recent test of this client, oldest to newest, so you can see whether the work is paying off.',
  'by ai assistant': 'AI visits split by the assistant that sent them, with the change against the period before. “New” means none came in the period before.',
  'daily ai visits': 'Visits from AI assistants on each day of the period.',
  'pages ai sends visitors to': 'The pages visitors from AI assistants land on first. These are the pages AI recommends most.',
  'search console': 'Google Search data for the site: how often it appears (impressions), how often people click, and for which searches. It shows the questions people have, which overlap with what they ask AI.',
  'top searches': 'The Google searches that brought the most clicks to the site.',
  'data sources for this client': 'The client’s Google Analytics property (for AI visits) and Search Console site (for Google searches), from the Google account connected in Settings.',
  'questions to ask': 'Questions about the business itself (where it is, who owns it, what it costs), asked to each AI engine to see what they state as fact.',
  'create content': 'Start a piece of content: answer a question competitors win, improve an existing page, or write a better page than one AI cites today.',
  'content pieces': 'Briefs and drafts for this client. Each moves from Brief to Draft, Approved and Published.',
  'new audit': 'A quick AI visibility check of a potential client’s website, delivered as a one-page snapshot you can send them.',
  'audits': 'Prospect audits you have run. “Make client” turns a prospect into a client with everything filled in.',
  'recent reviews': 'The newest reviews collected. “No reply” marks negative Google reviews the business hasn’t answered.',
  'sources': 'Where reviews and mentions are collected from for this client.',
  'add a task': 'Add your own to-do, such as asking customers for reviews. Your tasks stay until you delete them.',

  // page-specific meanings
  'traffic:position': 'The site’s average place in Google results for this search (1 = top). Lower is better.',
  'traffic:engaged': 'The share of visits from this assistant that Google Analytics counts as engaged: 10 seconds or more, 2 or more pages, or a key event.',
  'cite:position': 'Where the answer placed the client among the firms it names (1 = named first).',
};
const HELP_SEL = '.page h2, .page h3, .page .subhead, .page .sl, .page th, .page .fld, .portsum .ps span, .wizstep .wizh';
function ownText(el){
  let t = '';
  for (const n of el.childNodes){ if (n.nodeType === 3) t += n.textContent; else if (n.nodeType === 1 && /^(STRONG|B|EM)$/.test(n.tagName)) t += n.textContent; else if (t.trim()) break; }
  return t.replace(/\s+/g, ' ').trim().replace(/[:?]$/, '').toLowerCase();
}
function helpFor(el){
  const page = currentPage(), key = ownText(el);
  if (!key || key.length > 60) return '';
  return GLOSS[page + ':' + key] || GLOSS[key] || '';
}
function decorateHelp(){
  document.querySelectorAll(HELP_SEL).forEach(el => {
    if (el.querySelector(':scope > button.help') || el.closest('.nav')) return;
    const text = helpFor(el); if (!text) return;
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'help'; b.textContent = '?'; b.dataset.help = text;
    b.setAttribute('aria-label', 'What is ' + el.textContent.trim().split('\n')[0].slice(0, 50) + '?');
    b.setAttribute('aria-expanded', 'false');
    let last = null;
    for (const n of el.childNodes){ if (n.nodeType === 1 && !/^(STRONG|B|EM)$/.test(n.tagName)) break; last = n; }
    last ? last.after(b) : el.prepend(b);
  });
}
let helpOpen = null;
function showHelp(b){
  const tip = $('#helptip');
  tip.innerHTML = esc(b.dataset.help); tip.classList.remove('hidden');
  if (helpOpen && helpOpen !== b) helpOpen.setAttribute('aria-expanded', 'false');
  helpOpen = b; b.setAttribute('aria-expanded', 'true'); b.setAttribute('aria-describedby', 'helptip');
  const r = b.getBoundingClientRect(), w = tip.offsetWidth, h = tip.offsetHeight;
  let x = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), window.innerWidth - w - 8);
  let y = r.bottom + 8; if (y + h > window.innerHeight - 8) y = r.top - h - 8;
  tip.style.left = x + 'px'; tip.style.top = Math.max(8, y) + 'px';
}
function hideHelp(){
  $('#helptip').classList.add('hidden');
  if (helpOpen){ helpOpen.setAttribute('aria-expanded', 'false'); helpOpen.removeAttribute('aria-describedby'); helpOpen = null; }
}
(function setupHelp(){
  const tip = document.createElement('div'); tip.id = 'helptip'; tip.setAttribute('role', 'tooltip'); tip.className = 'hidden';
  document.body.appendChild(tip);
  document.addEventListener('mouseover', e => { const b = e.target.closest && e.target.closest('button.help'); if (b) showHelp(b); });
  document.addEventListener('mouseout', e => { const b = e.target.closest && e.target.closest('button.help'); if (b && b === helpOpen && !b.dataset.pinned) hideHelp(); });
  document.addEventListener('focusin', e => { if (e.target.matches && e.target.matches('button.help')) showHelp(e.target); });
  document.addEventListener('focusout', e => { if (e.target.matches && e.target.matches('button.help')) { delete e.target.dataset.pinned; hideHelp(); } });
  document.addEventListener('click', e => {
    const b = e.target.closest && e.target.closest('button.help');
    if (b){ e.preventDefault(); e.stopPropagation(); if (helpOpen === b && b.dataset.pinned){ delete b.dataset.pinned; hideHelp(); } else { b.dataset.pinned = '1'; showHelp(b); } return; }
    if (helpOpen) hideHelp();
  }, true);
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && helpOpen) hideHelp(); });
  window.addEventListener('scroll', () => { if (helpOpen) hideHelp(); }, true);
  let t = null;
  new MutationObserver(() => { clearTimeout(t); t = setTimeout(decorateHelp, 120); }).observe(document.querySelector('.main'), {childList: true, subtree: true});
  window.addEventListener('hashchange', () => setTimeout(decorateHelp, 50));
  decorateHelp();
})();

// one-line descriptions on the sidebar links (shown on hover)
const NAV_HINTS = {
  projects: 'All clients at a glance: visibility, AI visits, reviews, open work and monitoring',
  prospects: 'One-step AI visibility audit and PDF snapshot for a potential client',
  monitor: 'Scheduled re-checks for every client, with email alerts',
  costs: 'What OpenRouter and DataForSEO charged, by client and feature',
  dashboard: 'This client’s scores, next tasks and visibility trend',
  tasks: 'Everything the checks found, as a to-do list ranked by impact',
  traffic: 'Visits from AI assistants (Google Analytics) and Google searches (Search Console)',
  reviews: 'Google and Trustpilot ratings, web mentions and what customers say',
  accuracy: 'Catch wrong facts AI assistants state about the client',
  content: 'Briefs and drafts for the questions competitors win, sent to WordPress',
  reports: 'Branded client reports (link and PDF) and the client portal',
  scan: 'Check many pages from the sitemap as an AI crawler sees them',
  access: 'Which AI crawlers robots.txt and the server let in, and a robots.txt builder',
  logs: 'Upload a server log to see which AI crawlers really visited',
  llms: 'Check or draft an llms.txt guide for AI tools',
  compare: 'Technical side-by-side of the client’s website and competitors’ websites',
  bots: 'The exact page each AI crawler receives',
  jsgap: 'Text, numbers and links only visible after JavaScript, which most AI crawlers miss',
  ready: 'How easy one page is for AI to understand and quote, with fixes',
  schema: 'The structured data (JSON-LD) on a page: what AI can read, what is broken',
  cite: 'Ask AI engines the questions customers ask and see who they name and cite',
  ai: 'Ask a model what it understands from one page',
  settings: 'API keys, models, connections, email and branding',
};
document.querySelectorAll('.nav a[data-page]').forEach(a => { if (NAV_HINTS[a.dataset.page]) a.title = NAV_HINTS[a.dataset.page]; });

/* ---------------------------------------------------------------- start */
async function init(){
  route();
  $('#url').value = load('abvc_url') || '';
  const savedMode = load('abvc_aimode');
  if (savedMode) $$('input[name=aimode]').forEach(r => r.checked = r.value === savedMode);
  if (load('abvc_engine')) $('#engine').value = load('abvc_engine');
  applyMode();
  try{
    const saved = sessionStorage.getItem('abvc_last');
    if (saved){ LAST = JSON.parse(saved); renderAll(); }
  }catch(e){ LAST = null; }
  const [bots, s] = await Promise.all([api('/api/bots'), api('/api/settings')]);
  $('#bots').innerHTML = bots.filter(b => b.id !== 'browser').map(b =>
    `<label><input type="checkbox" class="bot-cb" value="${b.id}" ${b.default ? 'checked' : ''}>
     <span>${esc(b.label)}<small>${esc(b.note)}</small></span></label>`).join('');
  $$('.bot-cb').forEach(c => c.onchange = updateBotSummary);
  updateBotSummary();
  $('#scanBot').innerHTML = bots.map(b => `<option value="${b.id}">${esc(b.label)}</option>`).join('');
  $('#scanBot').value = load('abvc_scan_bot') || 'gptbot';
  $('#scanUrl').value = load('abvc_scan_url') || '';
  loadScanHistory();
  const lastUrl = load('abvc_url') || load('abvc_scan_url') || '';
  $('#accessUrl').value = load('abvc_access_url') || lastUrl;
  $('#llmsUrl').value = load('abvc_llms_url') || lastUrl;
  $('#readyUrl').value = load('abvc_ready_url') || lastUrl;
  $('#jsgapUrl').value = load('abvc_jsgap_url') || lastUrl;
  if (load('abvc_scan_limit')) $('#scanLimit').value = load('abvc_scan_limit');
  $('#cmpSite').value = load('abvc_cmp_site') || lastUrl;
  $('#cmpComps').value = load('abvc_cmp_comps') || '';
  try{
    const form = JSON.parse(load('abvc_cite_form') || '{}');
    CITE_FIELDS.forEach(f => { if (form[f] !== undefined) $('#' + f).value = form[f]; });
  }catch(e){}
  citeEstimate();
  loadCiteHistory();
  loadProjects();
  $('#signout').classList.toggle('hidden', !s.auth);
  applySettings(s);
}
init();
