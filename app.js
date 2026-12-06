(() => {
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const PORTS = [47321, 47322, 47323, 47324, 47325];
const ICONS = {
  download: '<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M5 21h14"/>',
  queue: '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
  convert: '<path d="M17 2l4 4-4 4"/><path d="M3 11V9a3 3 0 0 1 3-3h15"/><path d="M7 22l-4-4 4-4"/><path d="M21 13v2a3 3 0 0 1-3 3H3"/>',
  history: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  settings: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
  paste: '<rect x="8" y="3" width="8" height="4" rx="1"/><path d="M16 5h2a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h2"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  music: '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
  video: '<rect x="3" y="5" width="13" height="14" rx="3"/><path d="m16 10 5-3v10l-5-3"/>',
  retry: '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/>',
  trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
  upload: '<path d="M12 16V4"/><path d="m7 9 5-5 5 5"/><path d="M5 20h14"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  check: '<path d="m5 12 5 5 9-10"/>'
};
const ico = n => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ''}</svg>`;
const icon = n => `<span class="i">${ico(n)}</span>`;
$$('[data-i]').forEach(e => { e.innerHTML = ico(e.dataset.i); });

const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmtBytes = n => { if (!n && n !== 0) return ''; const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)} ${u[i]}`; };
const fmtDur = s => { if (!s) return ''; s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), x = s % 60; return (h ? h + ':' + String(m).padStart(2, '0') : m) + ':' + String(x).padStart(2, '0'); };
const fmtEta = s => (s || s === 0) ? fmtDur(s) || '0:00' : '';
const fmtDate = t => new Date(t * 1000).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
const hostOf = u => { try { return new URL(u).hostname.replace(/^www\./, ''); } catch { return u; } };
const cssUrl = u => /^https?:/i.test(u || '') ? `url("${u.replace(/["'()\\\s]/g, c => '%' + c.charCodeAt(0).toString(16))}")` : '';
const resLabel = h => h >= 2160 ? '4K' : h + 'p';

const S = {
  port: null, token: localStorage.getItem('av_token') || '', connected: false, view: 'download',
  jobs: [], prev: {}, settings: {}, st: {}, sel: null, hist: [],
  mode: 'video', vq: 'best', vf: 'mp4', af: 'mp3', aq: 'best', o: { thumbnail: true, metadata: true, subtitles: false },
  cf: [], cfmt: 'mp3', cq: 'balanced', ch: 0, cs: '', ce: '', lastClip: '', booted: false
};

/* ---------- pairing from helper link: #pair=TOKEN ---------- */
(() => {
  const p = new URLSearchParams(location.hash.slice(1)).get('pair');
  if (p) { S.token = p; localStorage.setItem('av_token', p); history.replaceState(null, '', location.pathname + location.search); }
})();

/* ---------- helper API ---------- */
async function api(path, { method = 'GET', body } = {}) {
  const r = await fetch(`http://127.0.0.1:${S.port}${path}`, {
    method, cache: 'no-store',
    headers: { 'X-AV-Token': S.token, ...(body ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? JSON.stringify(body) : undefined
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(j.error || 'Request failed'); e.status = r.status; throw e; }
  return j;
}
async function probe() {
  for (const p of PORTS) {
    try {
      const c = new AbortController(); const t = setTimeout(() => c.abort(), 1300);
      const r = await fetch(`http://127.0.0.1:${p}/api/health`, { signal: c.signal, cache: 'no-store', headers: { 'X-AV-Token': S.token } });
      clearTimeout(t);
      const j = await r.json();
      if (j.app === 'avtools-helper') return { port: p, paired: !!j.paired };
    } catch { /* try next */ }
  }
  return null;
}

/* ---------- toasts ---------- */
function toast(msg, { err = false, action = null, ms = 4200 } = {}) {
  const t = document.createElement('div');
  t.className = 'toast' + (err ? ' err' : '');
  t.innerHTML = `<span>${esc(msg)}</span>`;
  if (action) { const b = document.createElement('button'); b.textContent = action.label; b.onclick = () => { action.fn(); t.remove(); }; t.append(b); }
  $('#toasts').append(t);
  setTimeout(() => t.remove(), ms);
}

/* ---------- gate (install / pair) ---------- */
function repoSlug() {
  const m = ($('meta[name=av-repo]').content || '').trim();
  if (m) return m;
  if (location.hostname.endsWith('.github.io')) {
    const o = location.hostname.split('.')[0], r = location.pathname.split('/')[1];
    if (r) return `${o}/${r}`;
  }
  return '';
}
function osName() {
  const p = (navigator.userAgentData?.platform || navigator.platform || navigator.userAgent || '').toLowerCase();
  if (/android|iphone|ipad|ios/.test(navigator.userAgent.toLowerCase())) return 'mobile';
  if (p.includes('win')) return 'windows';
  if (p.includes('mac')) return 'macos';
  return 'linux';
}
const LOGO_BIG = $('.logo').outerHTML;
let gateKey = '';
function showGate(kind) {
  if (gateKey === kind) { $('#gate').hidden = false; $('#app').hidden = true; return; }
  gateKey = kind;
  $('#gate').hidden = false; $('#app').hidden = true;
  const card = $('#gate-card');
  if (kind === 'search') {
    card.innerHTML = `${LOGO_BIG}<h2>AV Tools</h2><p>Looking for the helper on this device</p><div class="spin"></div>`;
  } else if (kind === 'pair') {
    card.innerHTML = `${LOGO_BIG}<h2>Connect the helper</h2><p>The helper is running, but this page is not paired with it yet. Open the helper page once and press Open AV Tools.</p>
      <div class="dl-grid"><a class="dl rec" href="http://127.0.0.1:${S.port || 47321}/"><span><b>Open helper page</b><small>Pairs this browser with the helper</small></span>${icon('check')}</a></div>
      <p class="fine">If your browser asks to allow access to devices on your network, choose Allow.</p>`;
  } else {
    const slug = repoSlug(), os = osName();
    const base = slug ? `https://github.com/${slug}/releases/latest/download/` : '#';
    const rows = [['windows', 'Windows', 'AVTools-Helper-windows.exe', '.exe, 64-bit'], ['macos', 'macOS', 'AVTools-Helper-macos.zip', 'Apple silicon'], ['linux', 'Linux', 'AVTools-Helper-linux.zip', '64-bit']];
    card.innerHTML = `${LOGO_BIG}<h2>Install AV Tools Helper</h2>
      <p>This page is only the interface. A small helper runs on your device and does the downloading and converting, so your links and files never leave it.</p>
      ${os === 'mobile' ? '<p class="fine">AV Tools needs a computer. Open this page on Windows, macOS or Linux.</p>' : ''}
      <div class="dl-grid">${rows.map(([k, n, f, d]) => `<a class="dl ${k === os ? 'rec' : ''}" href="${base}${f}"><span><b>${n}</b><small>${d}</small></span>${icon('download')}</a>`).join('')}</div>
      <p class="fine">Start the helper after downloading. This page connects on its own within a few seconds.${slug ? '' : ' Set your repository in the av-repo meta tag to enable the download links.'}</p>`;
  }
  FX.appear([card]);
}
function hideGate() { gateKey = ''; $('#gate').hidden = true; $('#app').hidden = false; autosize(); }

/* ---------- connection loop ---------- */
let failures = 0;
async function loop() {
  let delay = 2000;
  if (S.connected) {
    try { applyState(await api('/api/state')); failures = 0; delay = document.hidden ? 3000 : 900; }
    catch (e) {
      if (e.status === 401) { S.connected = false; showGate('pair'); }
      else if (++failures >= 3) { S.connected = false; S.port = null; showGate('install'); }
      else delay = 900;
    }
  } else {
    const h = await probe();
    if (!h) showGate('install');
    else {
      S.port = h.port;
      if (!h.paired) showGate('pair');
      else { try { const st = await api('/api/state'); S.connected = true; failures = 0; hideGate(); applyState(st); onConnected(); delay = 900; } catch { showGate('pair'); } }
    }
  }
  setTimeout(loop, delay);
}

function applyState(st) {
  S.st = st; S.settings = st.settings;
  const finals = ['done', 'error', 'cancelled'];
  for (const j of st.jobs) {
    const p = S.prev[j.id];
    if (p && !finals.includes(p) && j.status === 'done') { toast(`Saved: ${j.title || 'file'}`); S.histDirty = true; }
    if (p && !finals.includes(p) && j.status === 'error') toast(`${j.title || 'Download'} failed: ${j.error}`, { err: true, ms: 7000 });
    S.prev[j.id] = j.status;
  }
  S.jobs = st.jobs;
  const active = S.jobs.filter(j => !finals.includes(j.status)).length;
  const b = $('#badge'); const was = b.textContent; b.hidden = !active; b.textContent = active;
  if (String(active) !== was && active) { b.classList.remove('bump'); void b.offsetWidth; b.classList.add('bump'); }
  FX.energy(active);
  document.body.classList.toggle('busy', active > 0);
  const c = $('#conn'); c.classList.add('ok'); c.lastElementChild.textContent = `Helper connected${st.ytdlp ? ' - yt-dlp ' + st.ytdlp : ''}`;
  if (S.view === 'queue') renderJobs();
  if (S.view === 'history' && S.histDirty) { S.histDirty = false; loadHistory(); }
}

function onConnected() {
  if (S.booted) return;
  S.booted = true;
  const s = S.settings;
  S.vq = s.video_quality; S.vf = s.video_format; S.af = s.audio_format; S.aq = s.audio_quality;
  S.o = { thumbnail: s.embed_thumbnail, metadata: s.embed_metadata, subtitles: s.subtitles };
  renderSettings(); go(S.view);
}

/* ---------- navigation ---------- */
function go(v) {
  S.view = v;
  $$('.view').forEach(e => { e.hidden = e.id !== 'v-' + v; });
  $$('#nav button').forEach(b => { if (b.dataset.view === v) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current'); });
  if (v === 'queue') renderJobs();
  if (v === 'history') loadHistory(true);
  if (v === 'settings') renderSettings();
  scrollTo(0, 0); FX.puck(); FX.view(v);
}
$('#nav').addEventListener('click', e => { const b = e.target.closest('button[data-view]'); if (b) go(b.dataset.view); });

/* ---------- download view ---------- */
const urlEl = $('#url');
const autosize = () => { urlEl.style.height = 'auto'; urlEl.style.height = Math.min(urlEl.scrollHeight, 150) + 'px'; };
const stage = $('#stage');
const setCompact = v => stage.classList.toggle('compact', v);
urlEl.addEventListener('focus', () => FX.live(true));
urlEl.addEventListener('blur', () => FX.live(false));
const hint = (t, err) => { const h = $('#fetch-state'); h.textContent = t || ''; h.classList.toggle('err', !!err); };
const parseUrls = t => [...new Set((t.match(/https?:\/\/[^\s<>"']+/gi) || []).map(u => u.replace(/[),.;]+$/, '')))];
urlEl.addEventListener('input', autosize);
urlEl.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); doFetch(); } });
$('#fetch').addEventListener('click', doFetch);
$('#paste').addEventListener('click', async () => {
  try { const t = await navigator.clipboard.readText(); if (t) { urlEl.value = t; autosize(); doFetch(); } }
  catch { toast('Clipboard is blocked. Press Ctrl+V in the box instead.', { err: true }); urlEl.focus(); }
});

async function doFetch() {
  const urls = parseUrls(urlEl.value);
  if (!urls.length) { hint('Enter a link that starts with http:// or https://', true); return; }
  $('#result').innerHTML = '';
  if (urls.length > 1) {
    hint('');
    S.sel = { kind: 'batch', title: `${urls.length} links`, heights: null, items: urls.map(u => ({ url: u, title: u, thumbnail: '', site: hostOf(u), sel: true })) };
    return renderResult();
  }
  const btn = $('#fetch'); btn.disabled = true; hint('Reading the link...');
  try {
    const info = await api('/api/info', { method: 'POST', body: { url: urls[0] } });
    hint('');
    if (info.type === 'playlist') {
      if (!info.items.length) throw new Error('This playlist is empty or private');
      S.sel = { kind: 'playlist', title: info.title, site: info.site, heights: null, items: info.items.map(i => ({ ...i, site: info.site, sel: true })) };
    } else {
      S.sel = { kind: 'video', title: info.title, site: info.site, heights: info.heights, alsoList: info.also_playlist ? urls[0] : '',
        items: [{ url: info.url || urls[0], title: info.title, thumbnail: info.thumbnail, site: info.site, duration: info.duration, uploader: info.uploader, sel: true }] };
    }
    renderResult();
  } catch (e) { hint(e.message, true); setCompact(false); tryAnyway(urls[0]); }
  finally { btn.disabled = false; }
}

const chip = (act, val, label, on) => `<button class="chip" data-act="${act}" data-val="${val}" aria-pressed="${on}">${label}</button>`;
function renderResult() {
  const sel = S.sel, root = $('#result');
  if (!sel) { root.innerHTML = ''; setCompact(false); return; }
  const first = !sel._shown; sel._shown = true;
  const multi = sel.items.length > 1;
  const chosen = sel.items.filter(i => i.sel).length;
  let hs = sel.heights && sel.heights.length ? sel.heights.slice(0, 7) : [2160, 1440, 1080, 720, 480, 360];
  let vq = S.vq;
  if (vq !== 'best' && !hs.includes(+vq)) vq = String(hs.find(h => h <= +vq) || hs[hs.length - 1]);
  const lossless = ['flac', 'wav'].includes(S.af);
  const top = multi
    ? `<div class="phead"><div><b>${esc(sel.title)}</b><div class="meta"><span>${esc(sel.site || '')}</span><span>${chosen} of ${sel.items.length} selected</span></div></div>
         <label class="switch" style="padding:0;gap:10px"><span>All</span><input type="checkbox" class="check" data-all ${chosen === sel.items.length ? 'checked' : ''}></label></div>
       <div class="plist">${sel.items.map((it, i) => `<label class="prow"><input type="checkbox" class="check" data-idx="${i}" ${it.sel ? 'checked' : ''}>
         <div class="thumb" style="${it.thumbnail ? `background-image:${esc(cssUrl(it.thumbnail))}` : ''}"></div>
         <span class="t" title="${esc(it.title)}">${esc(it.title)}</span><span class="d">${fmtDur(it.duration)}</span></label>`).join('')}</div>`
    : (() => { const it = sel.items[0]; return `<div class="hero"><div class="thumb" style="${it.thumbnail ? `background-image:${esc(cssUrl(it.thumbnail))}` : ''}"></div>
        <div><h2>${esc(it.title)}</h2><div class="meta">${it.site ? `<span class="tag">${esc(it.site)}</span>` : ''}${it.uploader ? `<span>${esc(it.uploader)}</span>` : ''}${it.duration ? `<span>${fmtDur(it.duration)}</span>` : ''}</div>
        ${sel.alsoList ? `<div class="meta"><button class="btn ghost sm" data-act="playlist">This link is in a playlist. Load the whole playlist</button></div>` : ''}</div></div>`; })();
  root.innerHTML = `<div class="glass panel ${multi ? 'flush' : ''}">${top}</div>
  <div class="glass panel">
    <div class="seg" role="group" aria-label="Type">
      <button data-act="mode" data-val="video" aria-pressed="${S.mode === 'video'}">${icon('video')}Video</button>
      <button data-act="mode" data-val="audio" aria-pressed="${S.mode === 'audio'}">${icon('music')}Audio</button>
    </div>
    ${S.mode === 'video' ? `
      <div class="group" style="margin-top:22px"><span class="label">Quality${sel.heights && sel.heights.length ? '' : ' (up to)'}</span><div class="chips">${chip('vq', 'best', 'Best', vq === 'best')}${hs.map(h => chip('vq', h, resLabel(h), String(h) === vq)).join('')}</div></div>
      <div class="group"><span class="label">Format</span><div class="chips">${['mp4', 'mkv', 'webm'].map(f => chip('vf', f, f.toUpperCase(), S.vf === f)).join('')}</div></div>`
    : `
      <div class="group" style="margin-top:22px"><span class="label">Format</span><div class="chips">${['mp3', 'm4a', 'opus', 'aac', 'flac', 'wav'].map(f => chip('af', f, f.toUpperCase(), S.af === f)).join('')}</div></div>
      ${lossless ? '' : `<div class="group"><span class="label">Quality</span><div class="chips">${[['best', 'Best'], [320, '320 kbps'], [256, '256 kbps'], [192, '192 kbps'], [128, '128 kbps']].map(([v, l]) => chip('aq', v, l, String(v) === String(S.aq))).join('')}</div></div>`}`}
    <div class="group" style="margin-top:14px">
      <label class="switch"><span>Cover art<small>Embed the thumbnail in the file</small></span><input type="checkbox" data-opt="thumbnail" ${S.o.thumbnail ? 'checked' : ''}></label>
      <label class="switch"><span>Tags<small>Title, artist and chapters</small></span><input type="checkbox" data-opt="metadata" ${S.o.metadata ? 'checked' : ''}></label>
      ${S.mode === 'video' ? `<label class="switch"><span>Subtitles<small>Embed available subtitles (${esc(S.settings.sub_langs || 'en')})</small></span><input type="checkbox" data-opt="subtitles" ${S.o.subtitles ? 'checked' : ''}></label>` : ''}
    </div>
    <div class="actions"><span class="note">${chosen ? `Saved with the original title${chosen > 1 ? 's' : ''}` : 'Select at least one item'}</span>
      <button class="btn primary" data-act="go" ${chosen ? '' : 'disabled'}>${icon('download')}Download ${S.mode}${chosen > 1 ? ` (${chosen})` : ''}</button></div>
  </div>`;
  if (first) { setCompact(true); FX.appear(root, '.panel'); }
}
$('#result').addEventListener('click', async e => {
  const b = e.target.closest('[data-act]'); if (!b) return;
  const a = b.dataset.act, v = b.dataset.val;
  if (a === 'mode') { S.mode = v; renderResult(); }
  else if (a === 'vq') { S.vq = v; renderResult(); }
  else if (a === 'vf') { S.vf = v; renderResult(); }
  else if (a === 'af') { S.af = v; renderResult(); }
  else if (a === 'aq') { S.aq = v; renderResult(); }
  else if (a === 'playlist') {
    try { const u = new URL(S.sel.alsoList); const id = u.searchParams.get('list'); urlEl.value = `${u.origin}/playlist?list=${id}`; autosize(); doFetch(); } catch { /* ignore */ }
  } else if (a === 'go') await startDownload(b);
});
$('#result').addEventListener('change', e => {
  const t = e.target;
  if (t.dataset.opt) { S.o[t.dataset.opt] = t.checked; }
  else if (t.hasAttribute('data-all')) { S.sel.items.forEach(i => { i.sel = t.checked; }); renderResult(); }
  else if (t.dataset.idx) { S.sel.items[+t.dataset.idx].sel = t.checked; renderResult(); }
});
function tryAnyway(url) {
  const h = $('#fetch-state');
  const b = document.createElement('button'); b.className = 'btn ghost sm'; b.style.marginLeft = '10px'; b.textContent = 'Try anyway';
  b.onclick = async () => {
    try {
      const video = S.mode === 'video';
      await api('/api/download', { method: 'POST', body: { kind: S.mode, format: video ? S.vf : S.af, quality: 'best', options: S.o, items: [{ url }] } });
      FX.flyTo(b, $('#nav [data-view=queue]')); hint(''); toast('Added to the queue', { action: { label: 'View queue', fn: () => go('queue') } });
    } catch (e) { toast(e.message, { err: true }); }
  };
  h.append(b);
}
async function startDownload(btn) {
  const items = S.sel.items.filter(i => i.sel).map(i => ({ url: i.url, title: i.title === i.url ? '' : i.title, thumbnail: i.thumbnail, site: i.site }));
  if (!items.length) return;
  const video = S.mode === 'video';
  let q = video ? S.vq : S.aq;
  if (video && q !== 'best' && S.sel.heights?.length && !S.sel.heights.includes(+q)) q = String(S.sel.heights.find(h => h <= +q) || S.sel.heights[S.sel.heights.length - 1]);
  btn.disabled = true;
  try {
    await api('/api/download', { method: 'POST', body: { kind: S.mode, format: video ? S.vf : S.af, quality: q, options: S.o, items } });
    FX.flyTo(btn, $('#nav [data-view=queue]'));
    toast(`Added ${items.length} to the queue`, { action: { label: 'View queue', fn: () => go('queue') } });
    api('/api/jobs').then(r => { S.jobs = r.jobs; });
  } catch (e) { toast(e.message, { err: true, ms: 6000 }); }
  btn.disabled = false;
}

/* clipboard watch (only when the browser already granted permission) */
async function clipCheck() {
  if (S.view !== 'download' || !S.connected || localStorage.getItem('av_clip') === '0' || urlEl.value.trim()) return;
  try {
    const p = await navigator.permissions.query({ name: 'clipboard-read' });
    if (p.state !== 'granted') return;
    const t = (await navigator.clipboard.readText()).trim();
    if (t && t !== S.lastClip && parseUrls(t).length) { S.lastClip = t; urlEl.value = t; autosize(); doFetch(); }
  } catch { /* unsupported */ }
}
window.addEventListener('focus', clipCheck);

/* ---------- queue ---------- */
const FINAL = ['done', 'error', 'cancelled'];
function jobEl(j) {
  const el = document.createElement('article');
  el.className = 'glass soft job'; el.dataset.id = j.id;
  el.innerHTML = '<div class="thumb"></div><div class="mid"><div class="ttl"></div><div class="sub"></div><div class="bar"><i></i></div></div><div class="acts"></div>';
  return el;
}
function updateJob(el, j) {
  el.dataset.s = j.status;
  const th = $('.thumb', el);
  if (th.dataset.src !== (j.thumbnail || '')) { th.dataset.src = j.thumbnail || ''; th.style.backgroundImage = cssUrl(j.thumbnail); th.innerHTML = j.thumbnail ? '' : icon(j.kind === 'audio' ? 'music' : 'video'); }
  $('.ttl', el).textContent = j.title || j.url || 'Untitled'; $('.ttl', el).title = j.title || '';
  const names = { queued: 'Waiting', running: 'Downloading', processing: 'Processing', done: 'Done', error: 'Failed', cancelled: 'Cancelled' };
  const kind = `${j.kind === 'audio' ? 'Audio' : 'Video'} ${String(j.format || '').toUpperCase()}`;
  let sub = `<span class="chip-s">${j.status === 'running' && j.type === 'convert' ? 'Converting' : names[j.status]}</span>`;
  if (j.status === 'running') sub += `<span>${esc(j.stage || '')}</span><span>${Math.round(j.percent)}%</span>${j.speed ? `<span>${fmtBytes(j.speed)}/s</span>` : ''}${j.eta || j.eta === 0 ? `<span>${fmtEta(j.eta)} left</span>` : ''}`;
  else if (j.status === 'processing') sub += `<span>${esc(j.stage || '')}</span>`;
  else if (j.status === 'done') sub += `<span>${kind}</span>${j.size ? `<span>${fmtBytes(j.size)}</span>` : ''}${j.site ? `<span>${esc(j.site)}</span>` : ''}`;
  else if (j.status === 'error') sub += `<span class="e">${esc(j.error || 'Something went wrong')}</span>`;
  else sub += `<span>${kind}</span>`;
  const subEl = $('.sub', el); if (subEl.dataset.h !== sub) { subEl.dataset.h = sub; subEl.innerHTML = sub; }
  $('.bar i', el).style.width = Math.min(100, j.percent || 0) + '%';
  th.classList.toggle('ring2', j.status === 'running'); th.style.setProperty('--p', j.percent || 0);
  const key = j.status + (j.file ? 1 : 0) + j.type;
  const acts = $('.acts', el);
  if (acts.dataset.k !== key) {
    acts.dataset.k = key;
    const btn = (a, i, t, c = '') => `<button class="ib ${c}" data-act="${a}" title="${t}" aria-label="${t}">${icon(i)}</button>`;
    acts.innerHTML = !FINAL.includes(j.status) ? btn('cancel', 'x', 'Cancel', 'danger')
      : (j.status === 'done' ? btn('reveal', 'folder', 'Show in folder') : (j.type === 'download' ? btn('retry', 'retry', 'Try again') : '')) + btn('remove', 'trash', 'Remove', 'danger');
  }
}
function renderJobs() {
  const list = $('#jobs'), ids = new Set(S.jobs.map(j => j.id));
  [...list.children].forEach(c => { if (!ids.has(c.dataset.id)) c.remove(); });
  S.jobs.forEach((j, idx) => {
    let el = list.querySelector(`[data-id="${j.id}"]`);
    let fresh = false;
    if (!el) { el = jobEl(j); fresh = true; }
    updateJob(el, j);
    const at = list.children[idx];
    if (at !== el) list.insertBefore(el, at || null);
    if (fresh && S.booted) FX.appear([el]);
  });
  $('#jobs-empty').hidden = S.jobs.length > 0;
  const n = S.jobs.filter(j => !FINAL.includes(j.status)).length;
  $('#queue-sub').textContent = n ? `${n} in progress` : 'Active and finished downloads.';
}
$('#jobs').addEventListener('click', async e => {
  const b = e.target.closest('[data-act]'); if (!b) return;
  const id = b.closest('.job').dataset.id;
  try {
    if (b.dataset.act === 'cancel') await api(`/api/jobs/${id}/cancel`, { method: 'POST' });
    else if (b.dataset.act === 'remove') { await api(`/api/jobs/${id}`, { method: 'DELETE' }); b.closest('.job').remove(); S.jobs = S.jobs.filter(j => j.id !== id); renderJobs(); }
    else if (b.dataset.act === 'retry') { await api(`/api/jobs/${id}/retry`, { method: 'POST' }); await api(`/api/jobs/${id}`, { method: 'DELETE' }).catch(() => {}); toast('Added again'); }
    else if (b.dataset.act === 'reveal') await api('/api/open', { method: 'POST', body: { id } });
  } catch (err) { toast(err.message, { err: true }); }
});
$('#clear-done').addEventListener('click', async () => { try { await api('/api/jobs/clear', { method: 'POST' }); } catch (e) { toast(e.message, { err: true }); } });

/* ---------- convert ---------- */
const drop = $('#drop'), fileIn = $('#file');
drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileIn.click(); } });
fileIn.addEventListener('change', () => { addFiles([...fileIn.files]); fileIn.value = ''; });
['dragover', 'dragenter'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.add('over'); }));
['dragleave', 'drop'].forEach(t => drop.addEventListener(t, e => { e.preventDefault(); drop.classList.remove('over'); }));
drop.addEventListener('drop', e => addFiles([...e.dataTransfer.files]));
window.addEventListener('dragover', e => e.preventDefault());
window.addEventListener('drop', e => e.preventDefault());
function addFiles(fs) {
  fs = fs.filter(f => f.type.startsWith('audio/') || f.type.startsWith('video/') || /\.(mkv|flac|opus|m4a|webm|mp3|wav|aac|mp4|mov|avi|ogg)$/i.test(f.name));
  if (!fs.length) return toast('Choose audio or video files', { err: true });
  S.cf.push(...fs); renderConvert();
}
const AUD = ['mp3', 'm4a', 'opus', 'flac', 'wav'], VID = ['mp4', 'mkv', 'webm', 'gif'];
function renderConvert() {
  const p = $('#convert-panel');
  if (!S.cf.length) { p.innerHTML = ''; return; }
  const isVid = ['mp4', 'mkv', 'webm'].includes(S.cfmt), noQ = ['flac', 'wav', 'gif'].includes(S.cfmt);
  p.innerHTML = `<div class="glass panel">
    <div class="stack" style="gap:8px">${S.cf.map((f, i) => `<div class="frow"><span class="i" style="color:var(--violet-3)">${ico(f.type.startsWith('audio') ? 'music' : 'video')}</span><span class="n" title="${esc(f.name)}">${esc(f.name)}</span><span class="s">${fmtBytes(f.size)}</span><button class="ib" data-rm="${i}" aria-label="Remove">${icon('x')}</button></div>`).join('')}</div>
    <div class="group" style="margin-top:22px"><span class="label">Audio</span><div class="chips">${AUD.map(f => chip('cfmt', f, f.toUpperCase(), S.cfmt === f)).join('')}</div></div>
    <div class="group"><span class="label">Video</span><div class="chips">${VID.map(f => chip('cfmt', f, f.toUpperCase(), S.cfmt === f)).join('')}</div></div>
    ${noQ ? '' : `<div class="group"><span class="label">Quality</span><div class="chips">${[['small', 'Small file'], ['balanced', 'Balanced'], ['high', 'High']].map(([v, l]) => chip('cq', v, l, S.cq === v)).join('')}</div></div>`}
    ${isVid ? `<div class="group"><span class="label">Largest size</span><div class="chips">${[[0, 'Original'], [1080, '1080p'], [720, '720p'], [480, '480p']].map(([v, l]) => chip('ch', v, l, +S.ch === v)).join('')}</div></div>` : ''}
    <div class="group"><span class="label">Trim (optional, like 0:30 or 90)</span><div class="two"><input class="field" id="c-start" placeholder="Start" value="${esc(S.cs)}"><input class="field" id="c-end" placeholder="End" value="${esc(S.ce)}"></div></div>
    <div class="actions"><span class="note" id="c-note">Converted files go to the Converted folder</span><button class="btn primary" id="c-go">Convert ${S.cf.length > 1 ? S.cf.length + ' files' : 'file'}</button></div></div>`;
}
$('#convert-panel').addEventListener('click', async e => {
  const rm = e.target.closest('[data-rm]'); if (rm) { S.cf.splice(+rm.dataset.rm, 1); return renderConvert(); }
  const b = e.target.closest('[data-act]');
  if (b) { const k = { cfmt: 'cfmt', cq: 'cq', ch: 'ch' }[b.dataset.act]; if (k) { S[k] = b.dataset.val; renderConvert(); } return; }
  if (e.target.closest('#c-go')) await runConvert(e.target.closest('#c-go'));
});
$('#convert-panel').addEventListener('input', e => { if (e.target.id === 'c-start') S.cs = e.target.value; if (e.target.id === 'c-end') S.ce = e.target.value; });
function upload(file, onp) {
  return new Promise((res, rej) => {
    const x = new XMLHttpRequest();
    x.open('PUT', `http://127.0.0.1:${S.port}/api/upload?name=${encodeURIComponent(file.name)}`);
    x.setRequestHeader('X-AV-Token', S.token);
    x.upload.onprogress = e => { if (e.lengthComputable) onp(e.loaded / e.total); };
    x.onload = () => { let j = {}; try { j = JSON.parse(x.responseText); } catch { /* ignore */ } x.status < 300 ? res(j) : rej(new Error(j.error || 'Upload failed')); };
    x.onerror = () => rej(new Error('The helper is not reachable'));
    x.send(file);
  });
}
async function runConvert(btn) {
  btn.disabled = true;
  const files = [...S.cf];
  try {
    for (let i = 0; i < files.length; i++) {
      const up = await upload(files[i], p => { btn.textContent = `Uploading ${i + 1}/${files.length} - ${Math.round(p * 100)}%`; });
      await api('/api/convert', { method: 'POST', body: { upload_id: up.upload_id, format: S.cfmt, quality: S.cq, max_height: +S.ch, start: S.cs, end: S.ce } });
    }
    S.cf = []; S.cs = ''; S.ce = ''; renderConvert();
    toast(`Converting ${files.length} ${files.length > 1 ? 'files' : 'file'}`, { action: { label: 'View queue', fn: () => go('queue') } });
    go('queue');
  } catch (e) { toast(e.message, { err: true, ms: 6000 }); btn.disabled = false; btn.textContent = 'Convert'; }
}

/* ---------- history ---------- */
async function loadHistory(anim) {
  try { S.hist = (await api('/api/history')).history; } catch { return; }
  renderHistory();
  if (anim) FX.appear($('#hist'), '.hrow');
}
function renderHistory() {
  const q = $('#hist-q').value.trim().toLowerCase();
  const rows = S.hist.filter(h => !q || (h.title || '').toLowerCase().includes(q) || (h.site || '').toLowerCase().includes(q));
  $('#hist').innerHTML = rows.map(h => `<article class="glass soft hrow" data-id="${h.id}"><div class="hico">${icon(h.kind === 'audio' ? 'music' : 'video')}</div>
    <div style="min-width:0"><div class="ttl" style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(h.title)}">${esc(h.title || 'Untitled')}</div>
    <div class="sub" style="color:var(--mute);font-size:12.5px;display:flex;gap:4px 12px;flex-wrap:wrap"><span>${String(h.format || '').toUpperCase()}</span>${h.size ? `<span>${fmtBytes(h.size)}</span>` : ''}${h.site ? `<span>${esc(h.site)}</span>` : ''}<span>${fmtDate(h.ts)}</span>${h.exists ? '' : '<span>File moved or deleted</span>'}</div></div>
    <div class="acts" style="display:flex;gap:6px">${h.exists ? `<button class="ib" data-act="reveal" title="Show in folder" aria-label="Show in folder">${icon('folder')}</button>` : ''}${h.type === 'download' && h.url ? `<button class="ib" data-act="again" title="Download again" aria-label="Download again">${icon('retry')}</button>` : ''}<button class="ib danger" data-act="del" title="Delete from history" aria-label="Delete from history">${icon('trash')}</button></div></article>`).join('');
  $('#hist-empty').hidden = rows.length > 0;
  $('#hist-sub').textContent = S.hist.length ? `${S.hist.length} saved` : 'Everything you saved.';
}
$('#hist-q').addEventListener('input', renderHistory);
$('#hist').addEventListener('click', async e => {
  const b = e.target.closest('[data-act]'); if (!b) return;
  const id = b.closest('.hrow').dataset.id, h = S.hist.find(x => x.id === id);
  try {
    if (b.dataset.act === 'reveal') await api('/api/open', { method: 'POST', body: { id } });
    else if (b.dataset.act === 'del') { await api(`/api/history/${id}`, { method: 'DELETE' }); S.hist = S.hist.filter(x => x.id !== id); renderHistory(); }
    else if (b.dataset.act === 'again') { go('download'); urlEl.value = h.url; autosize(); doFetch(); }
  } catch (err) { toast(err.message, { err: true }); }
});
$('#clear-hist').addEventListener('click', async () => {
  if (!S.hist.length || !confirm('Clear the history list? Your files are not deleted.')) return;
  try { await api('/api/history', { method: 'DELETE' }); S.hist = []; renderHistory(); } catch (e) { toast(e.message, { err: true }); }
});

/* ---------- settings ---------- */
async function save(patch) {
  try { const r = await api('/api/settings', { method: 'PUT', body: patch }); S.settings = r.settings; return true; }
  catch (e) { toast(e.message, { err: true }); return false; }
}
function renderSettings() {
  const s = S.settings; if (!s || !s.download_dir) return;
  const sc = (key, val, label) => `<button class="chip" data-set="${key}" data-val="${val}" aria-pressed="${String(s[key]) === String(val)}">${label}</button>`;
  const tog = (key, t, d) => `<label class="switch"><span>${t}<small>${d}</small></span><input type="checkbox" data-tog="${key}" ${s[key] ? 'checked' : ''}></label>`;
  const st = S.st || {};
  $('#settings-body').innerHTML = `
  <div class="glass panel sec"><h3>Save location</h3><p class="desc">Video, Audio and Converted folders are created inside it.</p>
    <div class="inline"><input class="field" data-field="download_dir" value="${esc(s.download_dir)}" spellcheck="false"><button class="btn ghost" data-act="open-dir">${icon('folder')}Open</button></div></div>
  <div class="glass panel sec"><h3>Speed</h3><p class="desc">More parallel downloads finish a playlist sooner. A speed limit keeps your connection free.</p>
    <div class="two"><div><span class="label">Downloads at once</span><div class="step"><button class="ib" data-step="-1" aria-label="Fewer">-</button><output>${s.concurrent}</output><button class="ib" data-step="1" aria-label="More">+</button></div></div>
    <div><span class="label">Speed limit per download (empty is unlimited)</span><input class="field" data-field="rate_limit" value="${esc(s.rate_limit)}" placeholder="for example 5M or 800K"></div></div></div>
  <div class="glass panel sec"><h3>Defaults</h3><p class="desc">What the Download tab starts with.</p>
    <div class="group"><span class="label">Video quality</span><div class="chips">${sc('video_quality', 'best', 'Best')}${[2160, 1440, 1080, 720, 480, 360].map(h => sc('video_quality', h, resLabel(h))).join('')}</div></div>
    <div class="group"><span class="label">Video format</span><div class="chips">${['mp4', 'mkv', 'webm'].map(f => sc('video_format', f, f.toUpperCase())).join('')}</div></div>
    <div class="group"><span class="label">Audio format</span><div class="chips">${['mp3', 'm4a', 'opus', 'aac', 'flac', 'wav'].map(f => sc('audio_format', f, f.toUpperCase())).join('')}</div></div>
    <div class="group"><span class="label">Audio quality</span><div class="chips">${sc('audio_quality', 'best', 'Best')}${[320, 256, 192, 128].map(v => sc('audio_quality', v, v + ' kbps')).join('')}</div></div>
    <div class="group" style="margin-top:14px">${tog('embed_thumbnail', 'Cover art', 'Embed the thumbnail in files')}${tog('embed_metadata', 'Tags', 'Write title, artist and chapters')}${tog('subtitles', 'Subtitles', 'Embed subtitles in video')}
    <div style="padding-top:12px"><span class="label">Subtitle languages</span><input class="field" data-field="sub_langs" value="${esc(s.sub_langs)}" placeholder="en,bn"></div></div></div>
  <div class="glass panel sec"><h3>Sign-in and age checks</h3><p class="desc">Some sites ask you to sign in or prove you are not a bot. Choose the browser you are signed in with and the helper reads its cookies on this device only.</p>
    <select class="field" data-field="cookies_browser">${[['', 'None'], ['chrome', 'Chrome'], ['edge', 'Edge'], ['firefox', 'Firefox'], ['brave', 'Brave'], ['opera', 'Opera'], ['vivaldi', 'Vivaldi'], ['chromium', 'Chromium'], ['safari', 'Safari']].map(([v, l]) => `<option value="${v}" ${s.cookies_browser === v ? 'selected' : ''}>${l}</option>`).join('')}</select></div>
  <div class="glass panel sec"><h3>This page</h3>
    <label class="switch"><span>Watch the clipboard<small>When you come back to this tab, load a copied link automatically</small></span><input type="checkbox" data-local="av_clip" ${localStorage.getItem('av_clip') === '0' ? '' : 'checked'}></label></div>
  <div class="glass panel sec"><h3>Helper</h3>
    <dl class="kv"><dt>Version</dt><dd>${esc(st.version || '')}</dd><dt>yt-dlp</dt><dd>${esc(st.ytdlp || 'not found')}</dd><dt>ffmpeg</dt><dd>${st.ffmpeg ? 'ready' : 'missing'}</dd><dt>YouTube runtime</dt><dd>${st.deno ? 'ready' : 'not bundled'}</dd><dt>System</dt><dd>${esc(st.platform || '')}</dd></dl>
    <div class="inline" style="margin-top:18px"><button class="btn ghost" data-act="update">Check for updates</button><button class="btn ghost" data-act="forget">Forget pairing</button><button class="btn ghost danger" data-act="quit">Quit helper</button></div></div>`;
}
const sb = $('#settings-body');
sb.addEventListener('click', async e => {
  const c = e.target.closest('[data-set]');
  if (c) { if (await save({ [c.dataset.set]: c.dataset.val })) { S.vq = S.settings.video_quality; S.vf = S.settings.video_format; S.af = S.settings.audio_format; S.aq = S.settings.audio_quality; renderSettings(); } return; }
  const st = e.target.closest('[data-step]');
  if (st) { if (await save({ concurrent: (S.settings.concurrent || 3) + +st.dataset.step })) renderSettings(); return; }
  const a = e.target.closest('[data-act]'); if (!a) return;
  if (a.dataset.act === 'open-dir') api('/api/open', { method: 'POST', body: { id: '' } }).catch(err => toast(err.message, { err: true }));
  if (a.dataset.act === 'update') {
    try { const r = await api('/api/update-check'); toast(r.error ? r.error : r.outdated ? `yt-dlp ${r.latest} is out. Download the newest helper from Releases.` : 'yt-dlp is up to date', { err: !!r.error, ms: 6500 }); }
    catch (err) { toast(err.message, { err: true }); }
  }
  if (a.dataset.act === 'forget') { localStorage.removeItem('av_token'); S.token = ''; S.connected = false; S.booted = false; showGate('pair'); }
  if (a.dataset.act === 'quit' && confirm('Quit the helper? You can start it again any time.')) { try { await api('/api/quit', { method: 'POST' }); } catch { /* gone */ } S.connected = false; S.port = null; S.booted = false; }
});
sb.addEventListener('change', async e => {
  const t = e.target;
  if (t.dataset.tog) { if (await save({ [t.dataset.tog]: t.checked })) { S.o = { thumbnail: S.settings.embed_thumbnail, metadata: S.settings.embed_metadata, subtitles: S.settings.subtitles }; } }
  else if (t.dataset.field) { if (await save({ [t.dataset.field]: t.value })) { toast('Saved'); renderSettings(); } else renderSettings(); }
  else if (t.dataset.local) localStorage.setItem(t.dataset.local, t.checked ? '1' : '0');
});

/* ---------- start ---------- */
showGate('search');
autosize();
document.addEventListener('visibilitychange', () => { if (!document.hidden) clipCheck(); });
loop();
})();
