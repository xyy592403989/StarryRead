function addShelf(book) {
  const l = getShelf().filter(b => Number(b.id) !== Number(book.id));
  l.unshift({ id: book.id, title: book.title, author: book.author || '佚名',
    cover: book.cover || '', chapter_count: book.chapter_count || 0,
    status: book.status || '连载', ts: Date.now() });
  saveShelf(l.slice(0, 200));
  track('shelf', book.id);
}
function removeShelf(id) { saveShelf(getShelf().filter(b => Number(b.id) !== Number(id))); }

const getHistory = () => readJSON(HIST_KEY);
function pushHistory(book, chapterTitle, chapterId) {
  const l = getHistory().filter(b => Number(b.id) !== Number(book.id));
  l.unshift({ id: book.id, title: book.title, author: book.author || '佚名', cover: book.cover || '',
    chapter: chapterTitle || '', chapter_id: chapterId || 0, ts: Date.now() });
  writeJSON(HIST_KEY, l.slice(0, 100));
}
const getProgress = id => localStorage.getItem('novel:progress:' + id) || '';
const getProgressAt = id => Number(localStorage.getItem('novel:progressAt:' + id) || 0);
const comicProgress = id => Number(localStorage.getItem('novel:comic:' + id) || 0);
const setProgress = (id, cid) => {
  localStorage.setItem('novel:progress:' + id, String(cid));
  localStorage.setItem('novel:progressAt:' + id, String(Date.now()));
};
const readCount = () => Object.keys(localStorage).filter(k => k.startsWith('novel:progress:')).length;

const getFont = () => Number(localStorage.getItem('novel:font') || 17);
const getLH = () => { const v = Number(localStorage.getItem('novel:lh') || 0); return v > 0 ? v : 1.85; };
const getPM = () => { const v = Number(localStorage.getItem('novel:pm') || 0); return v > 0 ? v : 0.78; };
const clampNum = (v, lo, hi) => Math.min(hi, Math.max(lo, Number(v) || 0));
function rdFlag(key, def) {
  const v = localStorage.getItem(key);
  return v == null ? !!def : v === '1';
}
function setRdFlag(key, on) {
  localStorage.setItem(key, on ? '1' : '0');
  persistReaderPrefs();
}
const getBright = () => clampNum(localStorage.getItem('novel:rdBright') || 100, 20, 100);
const getRdBg = () => localStorage.getItem('novel:rdBg') || '';
const getRdFg = () => localStorage.getItem('novel:rdFg') || '';
const rdWarmOn = () => localStorage.getItem('novel:rdWarm') === '1';
const RD_BGS = [
  ['', '默认'], ['#F6EEDB', '羊皮纸'], ['#FAF8F2', '米白'], ['#F2F2F2', '浅灰'],
  ['#E8F1E7', '浅绿'], ['#E6EDF5', '浅蓝'], ['#161616', '深色']
];
const RD_COLORS = [
  ['#2B2B2B', '墨黑'], ['#FFFFFF', '白色'], ['#4F6B52', '松绿'], ['#3E5C78', '雾蓝'],
  ['#000000', '纯黑'], ['#6B6B6B', '深灰']
];
const READER_PREF_KEYS = {
  font: 'novel:font', lh: 'novel:lh', pm: 'novel:pm', fontfam: 'novel:fontfam',
  anim: 'novel:rdAnim', theme: 'novel:theme', hant: 'novel:hant',
  nightAuto: 'novel:nightAuto', ttsEngine: 'novel:ttsEngine', ttsEdgeVoice: 'novel:ttsEdgeVoice',
  ttsModel: 'novel:ttsModel', ttsDialogVoice: 'novel:ttsDialogVoice', ttsLoop: 'novel:ttsLoop',
  rdBg: 'novel:rdBg', rdFg: 'novel:rdFg', rdBright: 'novel:rdBright', rdWarm: 'novel:rdWarm',
  rdAuto: 'novel:rdAutoSec', rdSkinDay: 'novel:rdSkinDay', showStatus: 'novel:showStatus',
  ttsSync: 'novel:ttsSync', singleHand: 'novel:singleHand', showStats: 'novel:showStats',
  pullBm: 'novel:pullBm', volTurn: 'novel:volTurn', sideExit: 'novel:sideExit',
  rdImgs: 'novel:rdImgs', keepOn: 'novel:keepOn', progMode: 'novel:rdProg', walkGuide: 'novel:walkGuide',
  nightStart: 'novel:nightStart', dayStart: 'novel:dayStart',
};
function restoreReaderPrefs() {
  try {
    if (!window.UiNative || !UiNative.readerPrefs) return;
    const n = JSON.parse(UiNative.readerPrefs() || '{}');
    Object.keys(READER_PREF_KEYS).forEach(k => {
      const lk = READER_PREF_KEYS[k];
      if (!localStorage.getItem(lk) && n[k] != null) localStorage.setItem(lk, String(n[k]));
    });
  } catch (e) { }
}
function persistReaderPrefs() {
  try {
    if (!window.UiNative || !UiNative.saveReaderPrefs) return;
    const o = {};
    Object.keys(READER_PREF_KEYS).forEach(k => {
      const v = localStorage.getItem(READER_PREF_KEYS[k]);
      if (v != null) o[k] = v;
    });
    UiNative.saveReaderPrefs(JSON.stringify(o));
  } catch (e) { }
}
function applyLook() {
  try {
    document.documentElement.style.setProperty('--rd-lh', String(getLH()));
    document.documentElement.style.setProperty('--rd-pm', getPM() + 'em');
  } catch (e) { }
}
function applyReaderLook() {
  const bg = getRdBg(), fg = getRdFg();
  const body = document.body;
  body.classList.toggle('rd-skin', !!bg);
  body.classList.toggle('rd-hide-stats', !rdFlag('novel:showStats', true));
  if (bg) {
    body.style.setProperty('--rd-bg', bg);
    body.style.setProperty('--rd-fg', fg || (isDarkHex(bg) ? '#D8D8D8' : '#2B2B2B'));
    body.style.setProperty('--rd-fg-2', fg || (isDarkHex(bg) ? '#A8A8A8' : '#77777F'));
  } else {
    body.style.removeProperty('--rd-bg');
    body.style.removeProperty('--rd-fg');
    body.style.removeProperty('--rd-fg-2');
  }
  let dim = document.getElementById('rdDim');
  let warm = document.getElementById('rdWarm');
  if (!dim) {
    dim = document.createElement('div');
    dim.id = 'rdDim';
    dim.className = 'rd-dim';
    document.body.appendChild(dim);
  }
  if (!warm) {
    warm = document.createElement('div');
    warm.id = 'rdWarm';
    warm.className = 'rd-warm';
    document.body.appendChild(warm);
  }
  dim.style.opacity = String((100 - getBright()) / 100 * 0.62);
  warm.style.opacity = rdWarmOn() ? '0.14' : '0';
}
function isDarkHex(hex) {
  const h = String(hex || '').replace('#', '');
  if (h.length !== 6) return false;
  const r = parseInt(h.slice(0, 2), 16), g = parseInt(h.slice(2, 4), 16), b = parseInt(h.slice(4, 6), 16);
  return (r * 0.299 + g * 0.587 + b * 0.114) < 130;
}
function setRdBg(v) {
  if (v) localStorage.setItem('novel:rdBg', v); else localStorage.removeItem('novel:rdBg');
  persistReaderPrefs();
  applyReaderLook();
}
function setRdFg(v) {
  if (v) localStorage.setItem('novel:rdFg', v); else localStorage.removeItem('novel:rdFg');
  persistReaderPrefs();
  applyReaderLook();
}
function setBright(v) {
  localStorage.setItem('novel:rdBright', String(clampNum(v, 20, 100)));
  persistReaderPrefs();
  applyReaderLook();
}
function setRdWarm(on) {
  localStorage.setItem('novel:rdWarm', on ? '1' : '0');
  persistReaderPrefs();
  applyReaderLook();
}

let rdWake = null, rdWakeTimer = 0;
async function applyReaderWake() {
  clearTimeout(rdWakeTimer);
  const reading = document.body.classList.contains('reading');
  const keep = localStorage.getItem('novel:keepOn') || 'system';
  try { if (rdWake) { await rdWake.release(); rdWake = null; } } catch (e) { rdWake = null; }
  if (!reading || keep === 'system' || !navigator.wakeLock) return;
  try {
    rdWake = await navigator.wakeLock.request('screen');
    if (/^\d+$/.test(keep)) {
      rdWakeTimer = setTimeout(() => { try { if (rdWake) rdWake.release(); rdWake = null; } catch (e) { } }, Number(keep) * 60000);
    }
  } catch (e) { }
}
function applyReaderChrome() {
  const reading = document.body.classList.contains('reading');
  const showStatus = rdFlag('novel:showStatus', false);
  try { if (window.UiNative && UiNative.immersive) UiNative.immersive(reading && !showStatus); } catch (e) { }
  try { if (window.UiNative && UiNative.setReaderActive) UiNative.setReaderActive(reading); } catch (e) { }
  try { if (window.UiNative && UiNative.setVolumeTurn) UiNative.setVolumeTurn(rdFlag('novel:volTurn', true)); } catch (e) { }
  applyReaderWake();
}
function setLH(v) { localStorage.setItem('novel:lh', String(v)); persistReaderPrefs(); applyLook(); refreshReader(); }
function setPM(v) { localStorage.setItem('novel:pm', String(v)); persistReaderPrefs(); applyLook(); refreshReader(); }
function refreshReader() {
  const b = document.getElementById('rdBody');
  if (b && typeof rdLayout === 'function') rdLayout(true);
}
function setFont(v) {
  v = Math.min(30, Math.max(12, Number(v) || 17));
  localStorage.setItem('novel:font', String(v));
  persistReaderPrefs();
  const el = document.querySelector('.reader .content');
  if (el) el.style.fontSize = v + 'px';
  const rdBody = document.getElementById('rdBody');
  if (rdBody) { rdBody.style.fontSize = v + 'px'; if (typeof rdLayout === 'function') rdLayout(true); }
  if (!el && !rdBody) route();
}
// ---------- 阅读增强：简繁、字体、翻页动画 ----------
let S2T = null;
fetch('static/s2t.json').then(r => r.json()).then(m => { S2T = m; }).catch(() => { });
function hantOn() { return localStorage.getItem('novel:hant') === '1'; }
function toHant(t) {
  if (!S2T || !t) return t;
  return String(t).replace(/[\u4e00-\u9fa5]/g, ch => S2T[ch] || ch);
}
function setHant(on) {
  localStorage.setItem('novel:hant', on ? '1' : '0');
  persistReaderPrefs();
  toast(on ? '已切换为繁体' : '已切换为简体');
  if (typeof rd !== 'undefined' && rd && rd.cid) { const cid = rd.cid; const pg = rd.page; renderRead(cid).then(() => { if (typeof rdJumpPos === 'function') rdJumpPos(pg, 1); }); }
  else route();
}
const FONTFAMS = [['sans', '系统黑体'], ['yh', '方正悠黑'], ['serif', '宋体'], ['kai', '楷体']];
const getFontFam = () => localStorage.getItem('novel:fontfam') || 'sans';
function applyFontFam() {
  const f = getFontFam();
  document.body.classList.toggle('rdf-serif', f === 'serif');
  document.body.classList.toggle('rdf-kai', f === 'kai');
  document.body.classList.toggle('rdf-yh', f === 'yh');
}
function setFontFam(f) {
  localStorage.setItem('novel:fontfam', f);
  persistReaderPrefs();
  applyFontFam(); refreshReader();
  toast('字体已切换为' + (FONTFAMS.find(x => x[0] === f) || FONTFAMS[0])[1]);
}
const ANIMS = [['flip', '仿真'], ['cover', '覆盖'], ['slide', '平移'], ['updown', '上下'], ['none', '无动画']];
const getAnim = () => {
  const a = localStorage.getItem('novel:rdAnim') || 'none';
  return ANIMS.some(x => x[0] === a) ? a : 'none';
};
function setAnim(a) { localStorage.setItem('novel:rdAnim', a); persistReaderPrefs(); toast('翻页动画：' + (ANIMS.find(x => x[0] === a) || ANIMS[0])[1]); }

// ---------- 外观：跟随系统 / 浅色 / 深色 / 水墨屏 ----------
const THEMES = [['auto', '跟随系统'], ['light', '浅色模式'], ['dark', '深色模式'], ['paper', '水墨屏模式']];
const themeName = t => (THEMES.find(x => x[0] === t) || THEMES[0])[1];
const sysDark = () => { try { return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches); } catch (e) { return false; } };
function getTheme() {
  let t = localStorage.getItem('novel:theme');
  if (!t) t = localStorage.getItem('novel:night') === '1' ? 'dark' : 'auto';
  return THEMES.some(x => x[0] === t) ? t : 'auto';
}
function nightScheduleOn() {
  if (localStorage.getItem('novel:nightAuto') !== '1') return false;
  const toMin = (v, def) => {
    const m = /^(\d{1,2}):(\d{2})$/.exec(String(v || ''));
    if (!m) return def;
    return Math.min(1439, Math.max(0, Number(m[1]) * 60 + Number(m[2])));
  };
  const start = toMin(localStorage.getItem('novel:nightStart'), 22 * 60);
  const day = toMin(localStorage.getItem('novel:dayStart'), 7 * 60);
  if (start === day) return false;
  const now = new Date();
  const cur = now.getHours() * 60 + now.getMinutes();
  return start > day ? (cur >= start || cur < day) : (cur >= start && cur < day);
}
function themeDark() {
  const t = getTheme();
  if (nightScheduleOn()) return true;
  return t === 'dark' || (t === 'auto' && sysDark());
}
const isNight = () => themeDark();
function applyTheme() {
  const t = getTheme();
  const dark = t === 'dark' || (t === 'auto' && sysDark()) || nightScheduleOn();
  document.body.classList.toggle('night', dark);
  document.body.classList.toggle('paper', t === 'paper');
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', dark ? '#141416' : '#ffffff');
}
const applyNight = applyTheme;
function setTheme(t) {
  localStorage.setItem('novel:theme', t);
  persistReaderPrefs();
  localStorage.removeItem('novel:night');
  applyTheme();
  route();
}
function rdDarkNow() { const bg = getRdBg(); return bg ? isDarkHex(bg) : themeDark(); }
function toggleNight() {
  const dark = themeDark();
  if (!dark) {
    // 进夜间前把白天的自定义皮肤收起来，切回白天时恢复
    const bg = getRdBg(), fg = getRdFg();
    if (bg || fg) localStorage.setItem('novel:rdSkinDay', JSON.stringify({ bg: bg, fg: fg }));
    localStorage.removeItem('novel:rdBg');
    localStorage.removeItem('novel:rdFg');
    setTheme('dark');
  } else {
    try {
      const saved = JSON.parse(localStorage.getItem('novel:rdSkinDay') || 'null');
      if (saved && saved.bg) localStorage.setItem('novel:rdBg', saved.bg);
      if (saved && saved.fg) localStorage.setItem('novel:rdFg', saved.fg);
    } catch (e) { }
    setTheme('light');
  }
  applyReaderLook();
}

const getCoins = () => Number(localStorage.getItem('novel:coins') || 0);
const signedToday = () => localStorage.getItem('novel:sign') === new Date().toDateString();
function signIn() {
  if (signedToday()) { toast('今天已经签过啦，明天再来'); return; }
  localStorage.setItem('novel:sign', new Date().toDateString());
  localStorage.setItem('novel:coins', String(getCoins() + 10));
  toast('签到成功，金币 +10');
  route();
}

// ---------- 图标 ----------
const SV = {
  search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M16.5 16.5L21 21"/></svg>',
  grid: '<svg viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/></svg>',
  moon: '<svg viewBox="0 0 24 24"><path d="M20 14.5A8 8 0 0 1 9.5 4 8.5 8.5 0 1 0 20 14.5Z"/></svg>',
  scan: '<svg viewBox="0 0 24 24"><path d="M4 8V5h3M20 8V5h-3M4 16v3h3M20 16v3h-3"/><path d="M4 12h16"/></svg>',
  more: '<svg viewBox="0 0 24 24"><circle cx="6" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="18" cy="12" r="1.6"/></svg>',
  menu: '<svg viewBox="0 0 24 24"><path d="M4 7h16M4 12h16M4 17h16"/></svg>',
  filter: '<svg viewBox="0 0 24 24"><path d="M4 7h16M7 12h10M10 17h4"/></svg>',
  order: '<svg viewBox="0 0 24 24"><rect x="5" y="4" width="14" height="17" rx="2.5"/><path d="M9 9h6M9 13h6M9 17h3"/></svg>',
  clock: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 1.8"/></svg>',
  bell: '<svg viewBox="0 0 24 24"><path d="M18 9a6 6 0 0 0-12 0c0 5-2.5 6.5-2.5 8h17c0-1.5-2.5-3-2.5-8Z"/><path d="M9.8 20.5h4.4"/></svg>',
  update: '<svg viewBox="0 0 24 24"><path d="M12 4 21 8.5 12 13 3 8.5z"/><path d="M3 12.5l9 4.5 9-4.5"/><path d="M3 16.5l9 4.5 9-4.5"/></svg>',
  save: '<svg viewBox="0 0 24 24"><path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7M8 20v-6h8v6"/></svg>',
  msg: '<svg viewBox="0 0 24 24"><path d="M4 12a8 8 0 0 1 8-8h4a4 4 0 0 1 0 8H9l-5 4v-4Z"/><circle cx="15" cy="16.5" r="3.5"/></svg>',
  pen: '<svg viewBox="0 0 24 24"><path d="M14 4.5 19 9.5 9.5 19H4.5v-5z"/><path d="M13 6 18 11"/></svg>',
  cal: '<svg viewBox="0 0 24 24"><rect x="4" y="5.5" width="16" height="15" rx="2.5"/><path d="M4 10h16M9 3v4M15 3v4"/></svg>'
};

const searchPill = () => `<a class="search-pill" href="#/search">${SV.search}<span>${esc(hotText)}</span></a>`;
const catBtn = () => `<a class="cat-btn" href="#/category">${SV.grid}分类</a>`;

// ---------- 头部 ----------
const CHANNELS = ['推荐', '小说', '榜单', '书单'];

function headerHome(ch) {
  header.style.display = "";
  header.innerHTML = `
    <div class="hd-row">${searchPill()}${catBtn()}</div>
    <nav class="channels">
      ${CHANNELS.map(c => `<span class="${c === ch ? 'on' : ''}" onclick="switchChannel('${c}')">${c}</span>`).join('')}
    </nav>`;
}

function headerShelf(tab) {
  header.style.display = "";
  header.innerHTML = `
    <div class="sh-top">
      <div class="sh-tabs">
        ${tab === 'history'
          ? `<b onclick="go('#/history')">历史</b><span onclick="go('#/shelf')">书架</span>`
          : `<b onclick="go('#/shelf')">书架</b><span onclick="go('#/history')">历史</span>`}
        <span onclick="toast('收藏夹暂未开放')">收藏</span>
        <span onclick="toast('圈子暂未开放')">圈子</span>
      </div>
      <div class="sh-acts">
        <button onclick="go('#/search')">${SV.search}</button>
        <button onclick="toast('书架设置暂未开放')">${SV.more}</button>
      </div>
    </div>`;
}

function headerMine() {
  header.style.display = "";
  header.innerHTML = `
    <div class="me-top">
      ${searchPill()}
      <button class="hd-icon" onclick="toggleNight()">${SV.moon}</button>
      <button class="hd-icon" onclick="openSettings('menu')">${SV.menu}</button>
    </div>`;
}

function headerBack(title) {
  header.style.display = "";
  header.innerHTML = `<div class="hd-row">
      <button class="hd-back" onclick="history.back()">‹</button>
      <div class="hd-title">${esc(title)}</div>
    </div>`;
}

// ---------- 书城 ----------
let feedGen = 0;
let feed = { gen: 0, seed: rnd(), page: 0, size: 24, loading: false, done: false, total: 0, shown: [] };
function rnd() { return Math.floor(Math.random() * 1000000); }
function resetFeed() {
  feedGen += 1;
  feed = { gen: feedGen, seed: rnd(), page: 0, size: 24, loading: false, done: false, total: 0, shown: [] };
}

const likedIds = () => {
  const ids = [];
  getShelf().forEach(b => ids.push(b.id));
  getHistory().forEach(b => ids.push(b.id));
  return [...new Set(ids)].slice(0, 30).join(',');
};

const coverBlock = (b, cls) => b.cover
  ? `<img src="${esc(b.cover)}" alt="" loading="lazy" decoding="async">`
  : `<span class="${cls || 'ph'}">${esc((b.title || '').slice(0, 6))}</span>`;

const feedCard = b => `
  <a class="fc" href="#/book/${b.id}" data-bid="${b.id}" data-bt="${esc(b.title)}" data-ba="${esc(b.author || '')}" data-bc="${esc(b.cover || '')}" data-bcc="${b.chapter_count || 0}" data-bs="${esc(b.status || '')}">
    <div class="fc-cover">${coverBlock(b)}<span class="fc-score">${score(b)}分</span></div>
    <div class="fc-body">
      <div class="fc-title">${esc(b.title)}</div>
      <div class="fc-desc">${esc(b.intro || '暂无简介，点开看看这本书讲什么。')}</div>
      <span class="fc-pill">${esc(b.reason || (heat(b.views) + '人在读'))}</span>
    </div>
  </a>`;

const bookAttrs = b => `data-bid="${b.id}" data-bt="${esc(b.title)}" data-ba="${esc(b.author || '')}" data-bc="${esc(b.cover || '')}" data-bcc="${b.chapter_count || 0}" data-bs="${esc(b.status || '')}"`;

const rankMini = (b, i) => `
  <a class="rank-mini" href="#/book/${b.id}" ${bookAttrs(b)}>
    <span class="no">${String(i + 1).padStart(2, '0')}</span>
    <span class="cov">${b.cover ? `<img src="${esc(coverThumb(b.cover))}" alt="" loading="lazy" decoding="async">` : `<span class="ph">${esc((b.title || '').slice(0, 3))}</span>`}</span>
    <span class="meta"><span class="tt">${esc(b.title)}</span><span class="mm">${esc(b.reason || (heat(b.views) + '人在读'))} · ${esc(b.author || '佚名')}</span></span>
  </a>`;

const heroBig = b => `
  <a class="hero-big" href="#/book/${b.id}" ${bookAttrs(b)}>
    ${b.cover ? `<img src="${esc(b.cover)}" alt="" loading="lazy" decoding="async">` : `<span class="ph">${esc((b.title || '').slice(0, 5))}</span>`}
    <span class="veil"><b>${esc(b.title)}</b><i>${score(b)}分 · ${esc(b.reason || (heat(b.views) + '人在读'))}</i></span>
  </a>`;

function renderRankList(list) {
  const all = (list || []).slice(0, 24);
  const pages = [];
  for (let i = 0; i < all.length; i += 8) pages.push(all.slice(i, i + 8));
  const hero = all.slice(-2);
  const rb = document.getElementById('rankBoard');
  const sw = document.getElementById('rankSwipe');
  if (sw) {
    sw.innerHTML = pages.length ? pages.map((page, pi) => `<div class="rank-page"><div class="rank-mini-grid">${page.map((b, j) => rankMini(b, pi * 8 + j)).join('')}</div></div>`).join('') : '<div class="empty">这个榜单还没有书</div>';
    const dots = document.getElementById('rankDots');
    if (dots) dots.innerHTML = pages.map((_, i) => `<i class="${i === 0 ? 'on' : ''}" data-p="${i}"></i>`).join('');
    bindRankPager(sw);
    bindLongPress(rb);
  }
  const hp = document.getElementById('heroPair');
  if (hp) { hp.innerHTML = hero.map(heroBig).join(''); bindLongPress(hp); }
}

function bindRankPager(sw) {
  const dots = document.getElementById('rankDots');
  if (!sw || !dots) return;
  const sync = () => {
    const w = sw.clientWidth || 1;
    const idx = Math.round(sw.scrollLeft / w);
    dots.querySelectorAll('i').forEach((d, i) => d.classList.toggle('on', i === idx));
  };
  sw.onscroll = sync;
  dots.querySelectorAll('i').forEach(d => {
    d.onclick = () => sw.scrollTo({ left: Number(d.dataset.p) * (sw.clientWidth || 0), behavior: 'smooth' });
  });
}

async function switchHomeRank(type, tab) {
  const tabs = document.querySelectorAll('#rankTabs [data-rt]');
  tabs.forEach(x => x.classList.toggle('on', x === tab));
  if (type === 'rec') { renderRankList(window.__homeRec || []); return; }
  const swipe = document.getElementById('rankSwipe');
  if (swipe) swipe.style.opacity = '.45';
  try {
    const d = await api('/api/rank?type=' + encodeURIComponent(type) + '&limit=20');
    renderRankList(d.items || []);
  } catch (e) { toast('榜单加载失败，稍后再试'); }
  finally { if (swipe) swipe.style.opacity = ''; }
}

function bindHomeRankTabs() {
  const tabs = document.getElementById('rankTabs');
  if (!tabs || tabs.__bound) return;
  tabs.__bound = true;
  tabs.querySelectorAll('[data-rt]').forEach(tab => {
    tab.onclick = () => switchHomeRank(tab.getAttribute('data-rt'), tab);
  });
}

function renderHomeBoard(list) {
  window.__homeRec = (list || []).slice();
  const rb = document.getElementById('rankBoard');
  if (!rb) return;
  rb.innerHTML = `<div class="rank-tabs" id="rankTabs">
      <span class="on" data-rt="rec">推荐榜</span>
      <span data-rt="hot">人气榜</span>
      <span data-rt="new">新书榜</span>
      <span data-rt="done">完结榜</span>
      <span data-rt="top">评分榜</span>
      <span data-rt="rising">飙升榜</span>
      <a href="#/rank" class="all">完整榜单 ›</a>
    </div><div class="rank-swipe" id="rankSwipe"></div><div class="rank-dots" id="rankDots"></div>`;
  bindHomeRankTabs();
  renderRankList(list);
}

async function renderHome(ch) {
  ch = ch || '推荐';
  headerHome(ch);
  window.scrollTo(0, 0);
  if (ch === '榜单') { renderRank(); return; }
  if (ch === '书单') { renderCollections(); return; }
  if (ch !== '推荐' && ch !== '小说') {
    view.innerHTML = `<div class="empty"><b>「${esc(ch)}」频道还没上内容</b>后台添加书籍后，这里会按分类自动聚合</div>`;
    return;
  }
  if (ch === '小说') {
    const d = await api('/api/books?size=40' + disParam());
    view.innerHTML = `<div class="feed">${(d.items || []).map(feedCard).join('') ||
      '<div class="empty"><b>书城还没上新</b>先在后台加几本书</div>'}</div>`;
    bindLongPress(view);
    return;
  }
  resetFeed();
  view.innerHTML = `
    <div class="ptr" id="ptr"><span>下拉刷新换一批</span></div>
    <div id="tagOps"></div>
    <div id="rankBoard"><div class="rank-mini-grid">${'<div class="rank-mini sk-mini"></div>'.repeat(8)}</div></div>
    <div class="hero-pair" id="heroPair"></div>
    <div class="feed" id="feed"></div>
    <div class="feed-more" id="feedMore">上滑加载更多</div>`;
  bindPull();
  const fm = document.getElementById('feedMore');
  if (fm) fm.onclick = () => loadFeed();
  fillTagOps();
  await loadFeed();
}

async function fillTagOps() {
  const box = document.getElementById('tagOps');
  if (!box) return;
  try {
    const d = await api('/api/tag-ops');
    if (!d.items || !d.items.length) { box.innerHTML = ''; return; }
    box.innerHTML = d.items.map(g => `<div class="card" style="margin:10px 0;padding:12px 12px 4px">
        <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px">
          <b style="font-size:15px">${esc(g.title)}</b>
          <span style="font-size:12px;color:#ff5a24;cursor:pointer" onclick="go('#/tag/${encodeURIComponent(g.tags.join('+'))}')">全部 ›</span>
        </div>
        <div style="display:flex;gap:10px;overflow-x:auto;padding-bottom:8px">
          ${g.books.map(b => `<div style="flex:none;width:76px;cursor:pointer" onclick="go('#/book/${b.id}')">
            <div style="width:76px;height:102px;border-radius:6px;overflow:hidden;background:#eee">
              ${b.cover ? `<img src="${esc(coverThumb(b.cover))}" style="width:100%;height:100%;object-fit:cover">` : ''}</div>
            <div style="font-size:12px;color:#333;margin-top:5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(b.title)}</div>
          </div>`).join('')}
        </div>
      </div>`).join('');
  } catch (e) { box.innerHTML = ''; }
}

async function loadFeed() {
  if (feed.loading || feed.done) return;
  const gen = feed.gen;
  feed.loading = true;
  const more = document.getElementById('feedMore');
  if (more) more.textContent = '加载中…';
  try {
    feed.page += 1;
    const d = await api(`/api/recommend?page=${feed.page}&size=${feed.size}&seed=${feed.seed}`
      + `&liked=${encodeURIComponent(likedIds())}&seen=${encodeURIComponent(feed.shown.join(','))}`
      + disParam());
    // 期间发生过下拉刷新/切页 → 这一批结果作废，避免同一屏出现两批内容
    if (gen !== feedGen) return;
    feed.total = d.total || 0;
    const list = (d.items || []);
    if (!list.length) {
      feed.done = true;
      if (more) more.textContent = '';
      if (feed.page === 1) {
        const box = document.getElementById('feed');
        if (box) box.innerHTML = '<div class="empty"><b>书城还没上新</b>先到后台添几本书吧</div>';
      }
      return;
    }
    if (feed.page === 1 && document.getElementById('rankBoard')) {
      renderHomeBoard(list);
    } else {
      const box = document.getElementById('feed');
      if (box && box.isConnected) {
        box.insertAdjacentHTML('beforeend', list.map(feedCard).join('')); bindLongPress(box);
      }
    }
    feed.shown = feed.shown.concat(list.map(b => b.id));
    if (hotText === '搜书名、作者或关键词') {
      hotText = '搜《' + String(list[0].title || '').slice(0, 12) + '》';
      const pill = header.querySelector('.search-pill span');
      if (pill) pill.textContent = hotText;
    }
    if (feed.page * feed.size >= feed.total) { feed.done = true; if (more) more.textContent = '— 到底了 —'; }
    else if (more) more.textContent = '上滑加载更多';
  } catch (e) {
    if (gen === feedGen) {
      const box = document.getElementById('feed');
      if (more) more.textContent = '加载失败，点此重试';
    }
  } finally {
    if (gen === feedGen) feed.loading = false;
  }
}

function bindHomeTabRefresh() {
  const homeTab = document.querySelector('.tabbar a[data-tab="home"]');
  if (!homeTab || homeTab.__tapRefresh) return;
  homeTab.__tapRefresh = true;
  let busy = false;
  homeTab.addEventListener('click', e => {
    const h = location.hash || '#/';
    if (h !== '#/' && h !== '#/home') return;          // 不在首页就正常跳回首页
    if (!document.getElementById('feed')) return;       // 榜单/分类等页面不拦
    e.preventDefault();
    if (busy) return;
    busy = true;
    window.scrollTo({ top: 0, behavior: 'smooth' });
    refreshFeed().then(() => toast('已为你换一批推荐')).catch(() => toast('刷新失败，稍后再试'))
      .finally(() => { busy = false; });
  });
}

async function refreshFeed() {
  resetFeed();
  const box = document.getElementById('feed');
  if (box) box.innerHTML = '';
  const rb = document.getElementById('rankBoard'); if (rb) rb.innerHTML = '<div class="rank-mini-grid">' + '<div class="rank-mini sk-mini"></div>'.repeat(8) + '</div>';
  const hp = document.getElementById('heroPair'); if (hp) hp.innerHTML = '';
  const more = document.getElementById('feedMore');
  if (more) more.textContent = '加载中…';
  await loadFeed();
}

function pullAllowed() {          // 只有书城首页才允许下拉刷新
  const h = location.hash || '#/';
  if (!(h === '#/' || h === '#/home')) return false;
  if (document.querySelector('.reader2')) return false;
  const ptr = document.getElementById('ptr');
  return !!ptr && ptr.parentElement === document.getElementById('view');
}
function bindPull() {
  const ptr = document.getElementById('ptr');
  if (!ptr) return;
  if (window.__pullBound) return;
  window.__pullBound = true;
  const TH = 60;
  let sy = 0, pulling = false, dy = 0;
  window.addEventListener('touchstart', e => {
    if (!pullAllowed()) { pulling = false; return; }
    if (window.scrollY > 0) return;
    sy = e.touches[0].clientY; pulling = true; dy = 0;
  }, { passive: true });
  window.addEventListener('touchmove', e => {
    if (!pulling || !pullAllowed()) { pulling = false; return; }
    const p = document.getElementById('ptr'); if (!p) { pulling = false; return; }
    dy = Math.max(0, e.touches[0].clientY - sy);
    p.style.height = Math.min(52, dy / 2) + 'px';
    p.querySelector('span').textContent = dy >= TH ? '松开刷新' : '下拉刷新换一批';
  }, { passive: true });
  const end = async () => {
    if (!pulling) return;
    pulling = false;
    const p = document.getElementById('ptr');
    if (p) p.style.height = '0px';
    if (dy >= TH && pullAllowed()) { toast('正在刷新推荐…'); await refreshFeed(); }
    dy = 0;
  };
  window.addEventListener('touchend', end);
  window.addEventListener('touchcancel', end);
  let wheel = 0;
  window.addEventListener('wheel', e => {
    if (!pullAllowed() || window.scrollY > 0) { wheel = 0; return; }
    if (e.deltaY < 0) wheel += -e.deltaY; else wheel = 0;
    if (wheel > 420) { wheel = 0; refreshFeed(); toast('推荐已更新'); }
  }, { passive: true });
}

// ---------- 书架 ----------
window.shelfEdit = false;
window.shelfAll = false;

let shelfSel = new Set();

function shItem(b) {
  const done = String(b.status || '') === '完结';
  const cid = getProgress(b.id);
  const cnt = Number(b.chapter_count || 0);
  const dm = dlMeta(b.id);
  const meta = (cid ? `在读 · ${cnt}章` : `${cnt}章`) + (dm && dm.n ? ` · ⤓${dm.n}章` : '');
  const sel = shelfSel.has(Number(b.id));
  return `<a class="sh-item${window.shelfEdit ? ' editing' : ''}${sel ? ' sel' : ''}" href="#/book/${b.id}" data-bid="${b.id}" data-bt="${esc(b.title || '')}" onclick="shelfTap(${b.id},event)">
    <div class="sh-cover">${b.cover ? `<img src="${esc(b.cover)}" alt="" loading="lazy" decoding="async">` : `<span class="ph">${esc((b.title || '').slice(0, 4))}</span>`}
      <span class="sh-badge ${done ? 'done' : ''}">${done ? '完结' : '更新'}</span>
      ${window.shelfEdit ? `<span class="sh-check">${sel ? '✓' : ''}</span>` : ''}
    </div>
    <div class="t">${esc(b.title)}</div>
    <div class="m"><span>${meta}</span><span class="dots">⋮</span></div>
  </a>`;
}

function syncShelfMeta(list) {
  if (!shelfMetaSync || !navigator.onLine) return;
  const ids = list.map(b => Number(b.id)).filter(Boolean).slice(0, 300);
  const sig = ids.join(',');
  if (localStorage.getItem('novel:shelfSig') === sig && Date.now() - Number(localStorage.getItem('novel:shelfAt') || 0) < 600000) return;
  api('/api/shelf/meta?ids=' + encodeURIComponent(sig)).then(d => {
    const m = {};
    (d.items || []).forEach(b => { m[Number(b.id)] = b; });
    let changed = false;
    const cur = getShelf().map(b => {
      const nb = m[Number(b.id)];
      if (!nb) return b;
      const st = nb.status || b.status || '连载';
      const cnt = Number(nb.chapter_count || 0) || b.chapter_count || 0;
      if (st !== b.status || cnt !== b.chapter_count) { changed = true; return Object.assign({}, b, { status: st, chapter_count: cnt }); }
      return b;
    });
    localStorage.setItem('novel:shelfSig', sig);
    localStorage.setItem('novel:shelfAt', String(Date.now()));
    if (changed) { saveShelf(cur); renderShelf('shelf'); }
    // 登录用户顺带上报「已看到第几章」，服务端据此算追更更新
    if (uTok()) {
      cur.forEach(b => {
        if (b.chapter_count) {
          api('/api/follow', { method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ book: b.id, last_ch: b.chapter_count }) }).catch(() => { });
        }
      });
    }
  }).catch(() => { });
}

function openShelfGroups() {
  const gs = ['全部', '追更', '养肥', '弃文', '未分组'];
  const m = openSheet('按分组筛选',
    '<div class="set-list">' + gs.map(g => '<button class="set-row" data-g2="' + g + '"><span>' + g + '</span><i class="val">' + ((window.shelfGroupFilter || '全部') === g ? '✓' : '') + '</i></button>').join('') + '</div>');
  m.querySelectorAll('[data-g2]').forEach(b => b.onclick = () => {
    const g = b.getAttribute('data-g2');
    window.shelfGroupFilter = g === '全部' ? '' : g;
    closeSheet(); renderShelf('shelf');
  });
}

function setShelfFilter(f, rerender) {
  window.shelfFilter = f;
  if (rerender) renderShelf('shelf');
}
function openShelfSort() {
  const m = openSheet('书架排序',
    '<div class="set-list">'
    + '<button class="set-row" data-s="recent"><span>最近添加</span><i class="val">' + (window.shelfSort === 'recent' || !window.shelfSort ? '✓' : '') + '</i></button>'
    + '<button class="set-row" data-s="title"><span>按书名排序</span><i class="val">' + (window.shelfSort === 'title' ? '✓' : '') + '</i></button>'
    + '<button class="set-row" data-s="reading"><span>在读优先</span><i class="val">' + (window.shelfSort === 'reading' ? '✓' : '') + '</i></button>'
    + '</div>');
  m.querySelectorAll('[data-s]').forEach(b => b.onclick = () => {
    window.shelfSort = b.getAttribute('data-s');
    closeSheet(); renderShelf('shelf');
  });
}

function shelfTap(id, ev) {
  if (!window.shelfEdit) return;
  if (ev) { ev.preventDefault(); ev.stopPropagation(); }
  id = Number(id);
  if (shelfSel.has(id)) shelfSel.delete(id); else shelfSel.add(id);
  renderShelf('shelf');
}

function shelfSelectAll() {
  const list = getShelf().map(b => Number(b.id));
  if (shelfSel.size >= list.length) shelfSel.clear();
  else list.forEach(id => shelfSel.add(id));
  renderShelf('shelf');
}

let shelfMetaSync = false;

async function renderShelf(tab) {
  tab = tab || 'shelf';
  if (tab !== 'history') await shelfCloudPull();
  shelfMetaSync = true;
  headerShelf(tab);
  window.scrollTo(0, 0);
  let list = tab === 'history' ? getHistory() : getShelf();
  if (tab !== 'history' && list.length) syncShelfMeta(list);
  const filter = window.shelfFilter || 'all';
  if (filter === 'reading') list = list.filter(b => !!getProgress(b.id));
  if (filter === 'done') list = list.filter(b => String(b.status || '') === '完结');
  if (window.shelfGroupFilter) list = list.filter(b => (shelfGroup(b.id) || '未分组') === window.shelfGroupFilter);
  const sort = window.shelfSort || 'recent';
  if (sort === 'title') list = list.slice().sort((a, b) => String(a.title).localeCompare(String(b.title), 'zh'));
  if (sort === 'reading') list = list.slice().sort((a, b) => (getProgress(b.id) ? 1 : 0) - (getProgress(a.id) ? 1 : 0));
  const showBanner = localStorage.getItem('novel:bannerOff') !== '1' && list.length > 0;
  const mins = Math.min(240, list.length * 3);

  view.innerHTML = `
    <div class="read-bar">
      <span class="sp"></span>
      <button class="edit" onclick="toggleEdit()">${window.shelfEdit ? '完成' : '编辑'}</button>
    </div>
    ${showBanner ? `<div class="banner">
      <div class="thumb">${list[0].cover ? `<img src="${esc(list[0].cover)}" alt="">` : ''}</div>
      <div class="txt">
        <div class="t">你看过的小说上架改编剧了</div>
        <div class="d">改编自《${esc(list[0].title)}》 · 泰剧原著粉推荐</div>
      </div>
      <button class="go" onclick="go('#/book/${list[0].id}')">去观看</button>
      <button class="x" onclick="hideBanner()">×</button>
    </div>` : ''}
    <div class="filters">
      <span class="chip${(window.shelfFilter || 'all') === 'all' ? ' on' : ''}" onclick="setShelfFilter('all',1)">全部</span>
      <span class="chip${window.shelfFilter === 'reading' ? ' on' : ''}" onclick="setShelfFilter('reading',1)">在读</span>
      <span class="chip${window.shelfFilter === 'done' ? ' on' : ''}" onclick="setShelfFilter('done',1)">完结</span>
      <span class="sp"></span>
      <button class="sort" onclick="openShelfGroups()" style="margin-right:6px">${'分组' + (window.shelfGroupFilter ? '·' + window.shelfGroupFilter : '')}⌄</button>
      <button class="sort" onclick="openShelfSort()">${window.shelfSort === 'title' ? '书名排序' : (window.shelfSort === 'reading' ? '在读优先' : '最近添加')}⌄</button>
    </div>
    ${list.length ? `<div class="sh-grid">${(window.shelfAll ? list : list.slice(0, 6)).map(shItem).join('')}</div>` : ''}
    ${list.length > 6 && !window.shelfAll ? `<div class="expand"><span class="ln"></span><b onclick="shelfAllOn()">展开全部⌄</b><span class="ln"></span></div>` : ''}
    <div id="bigCards"></div>
    ${window.shelfEdit && list.length ? `<div class="shelf-bar">
      <button class="sb-all" onclick="shelfSelectAll()">${shelfSel.size >= list.length ? '取消全选' : '全选'}</button>
      <button class="sb-del" onclick="shelfDelSel()" ${shelfSel.size ? '' : 'disabled'}>删除${shelfSel.size ? '（' + shelfSel.size + '）' : ''}</button>
      <button class="sb-done" onclick="toggleEdit()">完成</button>
    </div>` : ''}`;

  if (!list.length) {
    view.insertAdjacentHTML('afterbegin', `<div class="empty"><b>${tab === 'history' ? '还没有阅读记录' : '书架还是空的'}</b>${tab === 'history' ? '去书城读几章，这里就有记录了' : '去书城挑几本，点「加入书架」就到这了'}</div>`);
  }
  bindShelfLongPress(view);
  loadBigCards();
}

function shelfAllOn() { window.shelfAll = true; renderShelf('shelf'); }
function hideBanner() { localStorage.setItem('novel:bannerOff', '1'); route(); }
function toggleEdit() {
  window.shelfEdit = !window.shelfEdit;
  shelfSel = new Set();
  renderShelf('shelf');
}

let lastDel = { ids: [], books: [], t: 0 };

function undoToast(text) {
  const d = document.createElement('div');
  d.className = 'toast undo';
  const sp = document.createElement('span');
  sp.textContent = text;
  const b = document.createElement('b');
  b.textContent = '撤销';
  d.appendChild(sp); d.appendChild(b);
  document.body.appendChild(d);
  b.onclick = () => { undoDel(); d.remove(); };
  setTimeout(() => d.remove(), 6000);
}

function removeShelfSoft(ids) {
  ids = ids.map(Number).filter(Boolean);
  if (!ids.length) return;
  const all = getShelf();
  const gone = all.filter(b => ids.includes(Number(b.id)));
  saveShelf(all.filter(b => !ids.includes(Number(b.id))));
  lastDel = { ids: ids, books: gone, t: Date.now() };
  if (window.shelfEdit) { shelfSel = new Set(); window.shelfEdit = false; }
  undoToast('已从书架移除 ' + ids.length + ' 本');
  renderShelf('shelf');
}

function undoDel() {
  if (!lastDel.ids.length || Date.now() - lastDel.t > 8000) return;
  const all = getShelf();
  const back = lastDel.books.filter(b => !all.some(x => Number(x.id) === Number(b.id)));
  saveShelf(back.concat(all));
  lastDel = { ids: [], books: [], t: 0 };
  toast('已恢复');
  renderShelf('shelf');
}

function shelfDelSel() {
  if (!shelfSel.size) return toast('先勾选要删的书');
  removeShelfSoft(Array.from(shelfSel));
}

function delShelf(id) { removeShelfSoft([id]); }

// 书架里长按书籍 → 弹出删除
function shelfGroups() {
  try { return JSON.parse(localStorage.getItem('novel:groups') || '{}'); } catch (e) { return {}; }
}
function shelfGroup(id) { return shelfGroups()[Number(id)] || ''; }
function setShelfGroup(id, g) {
  const m = shelfGroups();
  if (!g || g === '未分组') delete m[Number(id)]; else m[Number(id)] = g;
  localStorage.setItem('novel:groups', JSON.stringify(m));
  toast('已移动到「' + (g || '未分组') + '」');
}

function longPressShelfDel(el) {
  if (window.shelfEdit) return;
  const d = el.dataset || {};
  const id = Number(d.bid || 0);
  if (!id) return;
  lpUntil = Date.now() + 900;
  try { if (navigator.vibrate) navigator.vibrate(35); } catch (e) { }
  const cur = shelfGroup(id) || '未分组';
  const m = openSheet('书架操作',
    '<div class="set-note">《' + esc(d.bt || '这本书') + '》当前分组：' + esc(cur) + '</div>'
    + '<div class="rates" style="margin-bottom:10px">' + ['追更', '养肥', '弃文', '未分组'].map(g =>
      '<button class="r' + (cur === g ? ' on' : '') + '" data-g="' + g + '">' + g + '</button>').join('') + '</div>'
    + '<button class="set-btn" id="shDelOk" style="background:#e64c3c">从书架删除</button>');
  m.querySelectorAll('[data-g]').forEach(b => b.onclick = () => {
    setShelfGroup(id, b.getAttribute('data-g'));
    closeSheet(); renderShelf('shelf');
  });
  const ok = m.querySelector('#shDelOk');
  if (ok) ok.onclick = () => { closeSheet(); removeShelfSoft([id]); };
}

function bindShelfLongPress(root) {
  const scope = root || view;
  if (!scope || !scope.querySelectorAll) return;
  scope.querySelectorAll('.sh-item').forEach(el => {
    if (el.dataset.slp) return;
    el.dataset.slp = '1';
    let tm = 0;
    const on = () => { tm = setTimeout(() => { tm = 0; longPressShelfDel(el); }, 480); };
    const off = () => { if (tm) { clearTimeout(tm); tm = 0; } };
    el.addEventListener('touchstart', on, { passive: true });
    el.addEventListener('touchmove', off, { passive: true });
    el.addEventListener('touchend', off);
    el.addEventListener('touchcancel', off);
    el.addEventListener('mousedown', on);
    el.addEventListener('mouseup', off);
    el.addEventListener('mouseleave', off);
    el.addEventListener('contextmenu', e => {
      e.preventDefault();
      if (Date.now() > lpUntil) longPressShelfDel(el);
    });
  });
}

async function loadBigCards() {
  const box = document.getElementById('bigCards');
  if (!box) return;
  try {
    const d = await api('/api/recommend?size=8&seed=' + rnd() + '&liked=' + encodeURIComponent(likedIds()) + disParam());
    const items = d.items || [];
    if (!items.length) return;
    box.innerHTML = `<div class="expand"><span class="ln"></span><b>为你推荐</b><span class="ln"></span></div>
      <div class="big-grid">${items.map(b => `<a class="big-card" href="#/book/${b.id}" data-bid="${b.id}" data-bt="${esc(b.title)}" data-ba="${esc(b.author || '')}" data-bc="${esc(b.cover || '')}" data-bcc="${b.chapter_count || 0}" data-bs="${esc(b.status || '')}">
        <div class="cv">${b.cover ? `<img src="${esc(b.cover)}" alt="">` : `<span class="ph">${esc((b.title || '').slice(0, 6))}</span>`}<span class="hot">爆款</span></div>
        <div class="t">${esc(b.title)}</div>
        <div class="d">${esc(b.intro || '暂无简介')}</div>
      </a>`).join('')}</div>`;
    bindLongPress(box);
  } catch (e) { }
}

// 长按书籍卡片 → 加入书架
let lpUntil = 0;
function longPressAdd(el) {
  const d = el.dataset || {};
  if (!d.bid) return;
  addShelf({ id: Number(d.bid), title: d.bt || '', author: d.ba || '佚名', cover: d.bc || '',
    chapter_count: Number(d.bcc || 0), status: d.bs || '连载' });
  lpUntil = Date.now() + 900;
  try { if (navigator.vibrate) navigator.vibrate(35); } catch (e) { }
  toast('已加入书架');
}
function bindLongPress(root) {
  const scope = root || document;
  if (!scope.querySelectorAll) return;
  scope.querySelectorAll('.big-card, .fc, .rank-mini, .hero-big').forEach(el => {
    if (el.dataset.lpBound) return;
    el.dataset.lpBound = '1';
    let tm = 0;
    const on = () => { tm = setTimeout(() => { tm = 0; longPressAdd(el); }, 480); };
    const off = () => { if (tm) { clearTimeout(tm); tm = 0; } };
    el.addEventListener('touchstart', on, { passive: true });
    el.addEventListener('touchmove', off, { passive: true });
    el.addEventListener('touchend', off);
    el.addEventListener('touchcancel', off);
    el.addEventListener('mousedown', on);
    el.addEventListener('mouseup', off);
    el.addEventListener('mouseleave', off);
    el.addEventListener('contextmenu', e => {
      e.preventDefault();
      if (Date.now() > lpUntil) longPressAdd(el);
    });
  });
}
document.addEventListener('click', e => {
  if (Date.now() < lpUntil) {
    const hit = e.target && e.target.closest ? e.target.closest('.big-card, .fc, .rank-mini, .hero-big, .sh-item') : null;
    if (hit) { e.preventDefault(); e.stopPropagation(); }
  }
}, true);

// ---------- 设置面板：外观 / 语音配置 / 关于应用 ----------
const isAndroid = () => { try { return !!window.AndroidTTS; } catch (e) { return false; } };
const engineLabel = k => ({ auto: '自动（本地优先）', local: '本地离线引擎', edge: 'Edge 在线语音', baidu: '在线合成' }[k] || '自动（本地优先）');
let ttsOptsCache = null;
function ttsModelLabel(n) { return String(n || '').replace(/^models\//, '').replace(/\.onnx$/i, '').replace(/\//g, ' · '); }

let ttsSpkCache = {};
async function mountTtsSpeakerBox(host, model) {
  if (!host) return;
  host.innerHTML = '<div class="set-note">正在读取这个模型的音色数…</div>';
  const key = String(model || '');
  let count = ttsSpkCache[key];
  if (!count) {
    count = await ttsSpeakerCount(model);
    if (count) ttsSpkCache[key] = count;
  }
  if (!host.isConnected) return;
  if (!count) { host.innerHTML = '<div class="set-note">音色数读取失败，仍会使用默认音色。</div>'; return; }
  if (count <= 1) { host.innerHTML = '<div class="set-note">这个模型只有 1 个音色。</div>'; return; }
  const cur = ttsSidClamp(ttsCfg().sid, count);
  setTtsSid(cur);
  host.innerHTML = '<div class="set-hd-sub">音色编号<small>共 ' + count + ' 个，编号 0～' + (count - 1) + '</small></div>'
    + '<div class="set-row" style="display:flex;align-items:center;gap:10px;cursor:default">'
    + '<span id="ttsSidLabel" style="flex:1">第 ' + (cur + 1) + ' 个音色</span>'
    + '<input id="ttsSidInput" type="number" min="0" max="' + (count - 1) + '" value="' + cur + '" style="width:86px;padding:8px 6px;border:1px solid #d9d9df;border-radius:8px;text-align:center;font-size:15px">'
    + '<button class="set-btn" id="ttsSidTest" style="flex:none;width:auto;height:36px;margin:0;padding:0 14px;border-radius:18px">试听</button></div>'
    + '<div class="set-note">编号从 0 开始；改完直接生效。多说话人模型可以逐个试听挑一个。</div>';
  const input = document.getElementById('ttsSidInput');
  const test = document.getElementById('ttsSidTest');
  if (input) input.onchange = () => {
    const n = ttsSidClamp(input.value, count);
    input.value = n;
    setTtsSid(n);
    const label = document.getElementById('ttsSidLabel');
    if (label) label.textContent = '第 ' + (n + 1) + ' 个音色';
    toast('已选择第 ' + (n + 1) + ' 个音色');
  };
  if (test) test.onclick = () => {
    try {
      const a = new Audio(ttsUrl('这是当前音色的试听。'));
      a.play().catch(() => toast('试听失败，请稍后再试'));
    } catch (e) { toast('试听失败'); }
  };
}
async function ttsOptions() {
  if (ttsOptsCache) return ttsOptsCache;
  try {
    ttsOptsCache = await api('/api/tts/options');
  } catch (e) {
    ttsOptsCache = { edge: { available: false, voices: [] }, local: { installed: false, models: [], runner: '' }, current: {} };
  }
  return ttsOptsCache;
}
function closeSheet() { const m = document.getElementById('setMask'); if (m) m.remove(); document.body.classList.remove('rd-panel'); }
function openSheet(title, body) {
  closeSheet();
  const m = document.createElement('div');
  m.id = 'setMask';
  m.className = 'set-mask';
  m.innerHTML = '<div class="set-box"><div class="set-hd"><b>' + esc(title) + '</b><button class="set-x">✕</button></div><div class="set-bd">' + body + '</div></div>';
  document.body.appendChild(m);
  m.addEventListener('click', e => { if (e.target === m || e.target.classList.contains('set-x')) closeSheet(); });
  return m;
}
function setStore(k, v) { localStorage.setItem(k, v); persistReaderPrefs(); if (k === 'novel:ttsEngine') ttsOptsCache = null; }

function voiceLabel() {
  const c = ttsCfg();
  if (c.engine === 'edge' && c.voice) {
    const n = String(c.voice).split('-').pop().replace('Neural', '');
    return n || c.voice;
  }
  if (c.engine === 'local' && c.model) return '本地音色';
  return '默认（跟随系统）';
}
function srvHost() {
  try { if (window.AndroidTTS && AndroidTTS.getServer) return String(AndroidTTS.getServer() || '').replace(/^https?:\/\//, ''); } catch (e) { }
  return '';
}
function clientVer() {
  try { if (window.AndroidTTS && window.AndroidTTS.appVersion) return String(window.AndroidTTS.appVersion() || '') || ''; } catch (e) { }
  return '';
}

// ---------- 2.1.5 阅读页半浮设置面板 ----------
let rdAutoOn = false, rdAutoTimer = 0;
function getAutoSec() { return clampNum(localStorage.getItem('novel:rdAutoSec') || 8, 3, 60); }
function setAutoSec(v) {
  localStorage.setItem('novel:rdAutoSec', String(clampNum(v, 3, 60)));
  persistReaderPrefs();
  if (rdAutoOn) scheduleAutoRead();
  toast('自动阅读：每 ' + getAutoSec() + ' 秒翻一页');
}
function stopAutoRead() {
  rdAutoOn = false;
  clearTimeout(rdAutoTimer);
  rdAutoTimer = 0;
}
function setAutoRead(on) {
  if (on) {
    rdAutoOn = true;
    scheduleAutoRead();
    toast('已开启自动阅读，每 ' + getAutoSec() + ' 秒翻一页');
  } else {
    stopAutoRead();
    toast('已关闭自动阅读');
  }
  const b = document.getElementById('rdAutoBtn');
  if (b) {
    b.classList.toggle('on', rdAutoOn);
    b.innerHTML = rdAutoOn ? '自动阅读中 · ' + getAutoSec() + 's' : '开启自动阅读 ▶';
  }
}
function scheduleAutoRead() {
  clearTimeout(rdAutoTimer);
  if (!rdAutoOn) return;
  rdAutoTimer = setTimeout(() => {
    if (!rdAutoOn) return;
    const reading = document.body.classList.contains('reading');
    const panelOpen = !!document.getElementById('setMask');
    if (reading && !panelOpen && !tts.playing) {
      if (rd.page >= rd.pages - 1 && !rd.next) { setAutoRead(false); toast('已到最后一章'); return; }
      rdTurn(1);
    }
    scheduleAutoRead();
  }, getAutoSec() * 1000);
}
function readerFontName() { return (FONTFAMS.find(x => x[0] === getFontFam()) || FONTFAMS[0])[1]; }
function readerFgNow() {
  const bg = getRdBg();
  return getRdFg() || (bg && isDarkHex(bg) ? '#FFFFFF' : '#2B2B2B');
}
function openReadPanel() {
  closeSheet();
  const pg = document.querySelector('.reader2');
  if (pg) pg.classList.remove('imm');
  const float = document.getElementById('rdFloat');
  if (float) float.style.display = 'none';
  document.body.classList.add('rd-panel');
  try { window.scrollTo(0, 0); } catch (e) { }
  requestAnimationFrame(() => { try { rdLayout(true); } catch (e) { } });
  const bg = getRdBg(), fg = readerFgNow();
  const m = document.createElement('div');
  m.id = 'setMask';
  m.className = 'set-mask rdset-mask';
  m.innerHTML = '<div class="rdset-box">'
    + '<div class="rdset-grab"></div>'
    + '<div class="rdset-line">'
    + '<span class="rdset-lab">亮度</span>'
    + '<input class="rdset-range" id="rdBright" type="range" min="20" max="100" step="1" value="' + getBright() + '">'
    + '<button class="rdset-warm' + (rdWarmOn() ? ' on' : '') + '" id="rdWarmBtn">护眼模式 <i>☾</i></button>'
    + '</div>'
    + '<div class="rdset-line">'
    + '<span class="rdset-lab">字号</span>'
    + '<button class="rdset-fs" data-fs2="-1">A−</button>'
    + '<span class="rdset-fsval" id="rdFsVal">' + getFont() + '</span>'
    + '<button class="rdset-fs" data-fs2="1">A＋</button>'
    + '<button class="rdset-font" id="rdFontBtn">' + esc(readerFontName()) + ' ›</button>'
    + '</div>'
    + '<div class="rdset-line"><span class="rdset-lab">颜色</span><div class="rdset-dots">'
    + RD_COLORS.map(c => '<button class="rdset-dot' + (fg === c[0] ? ' on' : '') + '" style="--dot:' + c[0] + '" data-fg="' + c[0] + '" title="' + c[1] + '"></button>').join('')
    + '</div></div>'
    + '<div class="rdset-line"><span class="rdset-lab">背景</span><div class="rdset-bgs">'
    + RD_BGS.map((b, i) => '<button class="rdset-bg' + (bg === b[0] ? ' on' : '') + '" data-bg="' + b[0] + '" style="' + (b[0] ? '--bg:' + b[0] : '') + '" title="' + b[1] + '">' + (b[0] ? '' : '<em>默认</em>') + '</button>').join('')
    + '<button class="rdset-bg rdset-bg-add" id="rdBgAdd" title="自定义背景">＋</button>'
    + '<input id="rdBgPick" type="color" value="' + (bg || '#F6EEDB') + '" style="display:none">'
    + '</div></div>'
    + '<div class="rdset-line"><span class="rdset-lab">翻页</span><div class="rdset-seg">'
    + ANIMS.map(a => '<button class="rdset-segbtn' + (getAnim() === a[0] ? ' on' : '') + '" data-anim2="' + a[0] + '">' + a[1] + '</button>').join('')
    + '</div></div>'
    + '<div class="rdset-other">'
    + '<button id="rdAutoBtn" class="' + (rdAutoOn ? 'on' : '') + '">' + (rdAutoOn ? '自动阅读中 · ' + getAutoSec() + 's' : '开启自动阅读 ▶') + '</button>'
    + '<button id="rdSpaceBtn">间距设置</button>'
    + '<button id="rdMoreBtn2">更多设置</button>'
    + '</div>'
    + '</div>';
  document.body.appendChild(m);
  m.addEventListener('click', e => { if (e.target === m) closeSheet(); });
  const bright = m.querySelector('#rdBright');
  bright.oninput = () => setBright(bright.value);
  const warm = m.querySelector('#rdWarmBtn');
  warm.onclick = () => {
    const on = !rdWarmOn();
    setRdWarm(on);
    warm.classList.toggle('on', on);
    toast(on ? '护眼模式已开启' : '护眼模式已关闭');
  };
  m.querySelectorAll('[data-fs2]').forEach(b => b.onclick = () => {
    setFont(getFont() + Number(b.getAttribute('data-fs2')));
    m.querySelector('#rdFsVal').textContent = getFont();
  });
  m.querySelector('#rdFontBtn').onclick = () => openFontPick();
  m.querySelectorAll('[data-fg]').forEach(b => b.onclick = () => {
    setRdFg(b.getAttribute('data-fg'));
    m.querySelectorAll('.rdset-dot').forEach(x => x.classList.toggle('on', x === b));
  });
  m.querySelectorAll('[data-bg]').forEach(b => b.onclick = () => {
    const v = b.getAttribute('data-bg');
    setRdBg(v);
    if (v && isDarkHex(v)) setRdFg('#E8E8E8');
    else if (v) setRdFg('#2B2B2B');
    else setRdFg('');
    openReadPanel();
  });
  const add = m.querySelector('#rdBgAdd'), pick = m.querySelector('#rdBgPick');
  add.onclick = () => { try { pick.click(); } catch (e) { toast('当前设备不支持自定义取色'); } };
  pick.oninput = () => { setRdBg(pick.value); openReadPanel(); };
  m.querySelectorAll('[data-anim2]').forEach(b => b.onclick = () => {
    setAnim(b.getAttribute('data-anim2'));
    m.querySelectorAll('.rdset-segbtn').forEach(x => x.classList.toggle('on', x === b));
  });
  m.querySelector('#rdAutoBtn').onclick = () => setAutoRead(!rdAutoOn);
  m.querySelector('#rdSpaceBtn').onclick = () => openSpacingSheet();
  m.querySelector('#rdMoreBtn2').onclick = () => openReaderMore();
}
function openFontPick() {
  const m = openSheet('选择字体',
    '<div class="set-note">没有安装的字体自动回退到系统字体，排版不会乱。</div>'
    + '<div class="rdset-fontlist">' + FONTFAMS.map(f => '<button class="rdset-fontrow' + (getFontFam() === f[0] ? ' on' : '') + '" data-fam2="' + f[0] + '"><span>' + f[1] + '</span><i>' + (getFontFam() === f[0] ? '✓' : '') + '</i></button>').join('') + '</div>');
  m.querySelectorAll('[data-fam2]').forEach(b => b.onclick = () => {
    setFontFam(b.getAttribute('data-fam2'));
    closeSheet();
    setTimeout(openReadPanel, 30);
  });
}
function openSpacingSheet() {
  const m = openSheet('间距设置',
    '<div class="set-hd-sub">行距</div><div class="rdset-seg" id="rdLhSeg">'
    + [[1.5, '紧凑'], [1.7, '较紧'], [1.85, '标准'], [2.05, '宽松'], [2.25, '超宽']].map(x => '<button class="rdset-segbtn' + (Math.abs(getLH() - x[0]) < .01 ? ' on' : '') + '" data-lh2="' + x[0] + '">' + x[1] + '</button>').join('')
    + '</div><div class="set-hd-sub" style="margin-top:14px">段间距</div><div class="rdset-seg" id="rdPmSeg">'
    + [[0.45, '紧凑'], [0.62, '较紧'], [0.78, '标准'], [1.0, '宽松'], [1.25, '超宽']].map(x => '<button class="rdset-segbtn' + (Math.abs(getPM() - x[0]) < .01 ? ' on' : '') + '" data-pm2="' + x[0] + '">' + x[1] + '</button>').join('')
    + '</div><div class="set-note">改完立即重排，当前页码尽量保持。</div>');
  m.querySelectorAll('[data-lh2]').forEach(b => b.onclick = () => { setLH(b.getAttribute('data-lh2')); m.querySelectorAll('#rdLhSeg .rdset-segbtn').forEach(x => x.classList.toggle('on', x === b)); });
  m.querySelectorAll('[data-pm2]').forEach(b => b.onclick = () => { setPM(b.getAttribute('data-pm2')); m.querySelectorAll('#rdPmSeg .rdset-segbtn').forEach(x => x.classList.toggle('on', x === b)); });
}
function dnSwitchHTML(on, id) {
  return '<button class="rdset-switch' + (on ? ' on' : '') + '" id="' + id + '"><i></i></button>';
}
function openDayNightSheet() {
  const follow = getTheme() === 'auto';
  const auto = localStorage.getItem('novel:nightAuto') === '1';
  const ns = localStorage.getItem('novel:nightStart') || '22:00';
  const ds = localStorage.getItem('novel:dayStart') || '07:00';
  const m = openSheet('日夜间设置',
    '<div class="rdset-card">'
    + '<div class="rdset-setrow"><div><b>夜间模式跟随系统</b></div>' + dnSwitchHTML(follow, 'dnFollow') + '</div>'
    + '</div>'
    + '<div class="rdset-card">'
    + '<div class="rdset-setrow"><div><b>定时切换日夜间</b></div>' + dnSwitchHTML(auto, 'dnAuto') + '</div>'
    + '<div class="rdset-setrow rdset-time"><span>日间模式</span><input type="time" id="dnDay" value="' + ds + '"' + (auto ? '' : ' disabled') + '></div>'
    + '<div class="rdset-setrow rdset-time"><span>夜间模式</span><input type="time" id="dnNight" value="' + ns + '"' + (auto ? '' : ' disabled') + '></div>'
    + '</div>'
    + '<div class="set-note">开启定时切换后，阅读器会在设定时间自动切到对应外观；夜间模式跟随系统时使用手机的深色模式状态。</div>');
  const followBtn = m.querySelector('#dnFollow');
  followBtn.onclick = () => {
    const on = getTheme() !== 'auto';
    localStorage.setItem('novel:theme', on ? 'auto' : (themeDark() ? 'dark' : 'light'));
    localStorage.removeItem('novel:night');
    persistReaderPrefs(); applyTheme(); applyReaderLook(); followBtn.classList.toggle('on', on);
    toast(on ? '夜间模式跟随系统' : '已改为手动日夜间');
  };
  const autoBtn = m.querySelector('#dnAuto');
  autoBtn.onclick = () => {
    const on = localStorage.getItem('novel:nightAuto') !== '1';
    localStorage.setItem('novel:nightAuto', on ? '1' : '0');
    persistReaderPrefs();
    autoBtn.classList.toggle('on', on);
    m.querySelector('#dnDay').disabled = !on;
    m.querySelector('#dnNight').disabled = !on;
    applyTheme(); applyReaderLook();
    toast(on ? '已开启定时切换日夜间' : '已关闭定时切换');
  };
  m.querySelector('#dnDay').onchange = e => {
    localStorage.setItem('novel:dayStart', e.target.value || '07:00');
    persistReaderPrefs(); applyTheme(); applyReaderLook();
  };
  m.querySelector('#dnNight').onchange = e => {
    localStorage.setItem('novel:nightStart', e.target.value || '22:00');
    persistReaderPrefs(); applyTheme(); applyReaderLook();
  };
}
function openReaderMore() {
  const m = openSheet('更多设置',
    '<div class="set-hd-sub">自动阅读速度</div><div class="rdset-seg" id="rdAutoSeg">'
    + [5, 8, 12, 20].map(v => '<button class="rdset-segbtn' + (getAutoSec() === v ? ' on' : '') + '" data-auto2="' + v + '">' + v + ' 秒</button>').join('')
    + '</div>'
    + '<div class="rdset-card">'
    + rdSetRow('rdmStatus', '手机状态栏常驻显示', '显示后台程序、通知、信号等', 'novel:showStatus', false)
    + rdSetRow('rdmTtsSync', '点击听书自动进入听读同步', '听书时自动跟随朗读位置翻页', 'novel:ttsSync', true)
    + rdSetRow('rdmWalk', '步行场景听读模式引导', '首次听书时提示锁屏与音量键用法', 'novel:walkGuide', true)
    + rdSetRow('rdmSide', '侧滑退出阅读器', '从左边缘向右滑退出阅读', 'novel:sideExit', true)
    + rdSetRow('rdmImgs', '阅读器正文插图显示', rdImgsSubtitle(), 'novel:rdImgs', true)
    + rdSetRow('rdmVol', '音量键翻页', '音量下键下一页，上键上一页', 'novel:volTurn', true)
    + '</div>'
    + '<div class="rdset-card">'
    + rdSetRow('rdmSingle', '单手模式', '点正文左右两侧都翻下一页', 'novel:singleHand', true)
    + rdSetRow('rdmStats', '展示进度、时间和电量', '正文底部显示阅读状态', 'novel:showStats', true)
    + rdSetRow('rdmPull', '下拉页面快捷添加书签', '仅左右翻页模式', 'novel:pullBm', true)
    + '</div>'
    + '<div class="rdset-card">'
    + '<button class="set-row" id="rdmProg"><span>阅读进度设置</span><i class="val">' + progModeName() + ' ›</i></button>'
    + '<button class="set-row" id="rdmLock"><span>锁屏时间</span><i class="val">' + lockTimeName() + ' ›</i></button>'
    + '<button class="set-row" id="rdmDayNight"><span>日夜间设置</span><i class="val">' + (getTheme() === 'auto' ? '跟随系统' : '手动') + ' ›</i></button>'
    + '</div>'
    + '<div class="rdset-card">'
    + '<button class="set-row" id="rdmHant"><span>繁体阅读</span><i class="val">' + (hantOn() ? '已开启' : '关闭') + '</i></button>'
    + '<button class="set-row" id="rdmDual"><span>双音色（旁白/对话分开）</span><i class="val">' + (localStorage.getItem('novel:ttsDialogVoice') ? '已开启' : '关闭') + '</i></button>'
    + '<button class="set-row" id="rdmReset"><span>恢复默认阅读设置</span><i class="val">›</i></button>'
    + '</div>'
    + '<div class="set-note">自动阅读会在没有听书、没有打开设置面板时自动翻页。</div>');
  m.querySelectorAll('[data-auto2]').forEach(b => b.onclick = () => {
    setAutoSec(b.getAttribute('data-auto2'));
    m.querySelectorAll('#rdAutoSeg .rdset-segbtn').forEach(x => x.classList.toggle('on', x === b));
    const main = document.getElementById('rdAutoBtn');
    if (main && rdAutoOn) main.innerHTML = '自动阅读中 · ' + getAutoSec() + 's';
  });
  bindRdSwitch(m, 'rdmStatus', 'novel:showStatus', false, () => { applyReaderChrome(); });
  bindRdSwitch(m, 'rdmTtsSync', 'novel:ttsSync', true);
  bindRdSwitch(m, 'rdmWalk', 'novel:walkGuide', true);
  bindRdSwitch(m, 'rdmSide', 'novel:sideExit', true);
  bindRdSwitch(m, 'rdmImgs', 'novel:rdImgs', true, () => { if (rd.imgs && rd.imgs.length) toast('本章有 ' + rd.imgs.length + ' 张插图'); });
  bindRdSwitch(m, 'rdmVol', 'novel:volTurn', true, () => { applyReaderChrome(); });
  bindRdSwitch(m, 'rdmSingle', 'novel:singleHand', true);
  bindRdSwitch(m, 'rdmStats', 'novel:showStats', true, () => { applyReaderLook(); });
  bindRdSwitch(m, 'rdmPull', 'novel:pullBm', true);
  m.querySelector('#rdmProg').onclick = () => openProgMode();
  m.querySelector('#rdmLock').onclick = () => openLockTime();
  m.querySelector('#rdmDayNight').onclick = () => openDayNightSheet();
  const hb = m.querySelector('#rdmHant');
  hb.onclick = () => { const on = !hantOn(); hb.querySelector('.val').textContent = on ? '已开启' : '关闭'; closeSheet(); setHant(on); };
  const db = m.querySelector('#rdmDual');
  db.onclick = () => {
    if (localStorage.getItem('novel:ttsDialogVoice')) { localStorage.removeItem('novel:ttsDialogVoice'); db.querySelector('.val').textContent = '关闭'; toast('已关闭双音色'); }
    else { localStorage.setItem('novel:ttsDialogVoice', '1'); db.querySelector('.val').textContent = '已开启'; toast('已开启双音色'); }
  };
  m.querySelector('#rdmReset').onclick = () => {
    ['novel:font', 'novel:lh', 'novel:pm', 'novel:fontfam', 'novel:rdAnim', 'novel:rdBg', 'novel:rdFg', 'novel:rdBright', 'novel:rdWarm', 'novel:rdAutoSec',
     'novel:showStatus', 'novel:ttsSync', 'novel:walkGuide', 'novel:sideExit', 'novel:rdImgs', 'novel:volTurn', 'novel:singleHand', 'novel:showStats',
     'novel:pullBm', 'novel:keepOn', 'novel:rdProg', 'novel:nightStart', 'novel:dayStart']
      .forEach(k => localStorage.removeItem(k));
    stopAutoRead(); applyFontFam(); applyLook(); applyReaderLook(); applyReaderChrome(); closeSheet();
    if (typeof rdLayout === 'function') rdLayout(true);
    toast('已恢复默认阅读设置');
  };
}
function rdSetRow(id, title, sub, key, def) {
  return '<div class="rdset-setrow"><div><b>' + esc(title) + '</b>' + (sub ? '<small>' + esc(sub) + '</small>' : '') + '</div>'
    + '<button class="rdset-switch' + (rdFlag(key, def) ? ' on' : '') + '" id="' + id + '"><i></i></button></div>';
}
function bindRdSwitch(m, id, key, def, after) {
  const b = m.querySelector('#' + id);
  if (!b) return;
  b.onclick = () => {
    const on = !rdFlag(key, def);
    setRdFlag(key, on);
    b.classList.toggle('on', on);
    if (after) after(on);
    toast((on ? '已开启：' : '已关闭：') + (b.parentNode.querySelector('b') || {}).textContent);
  };
}
function rdImgsSubtitle() {
  const n = (rd && rd.imgs) ? rd.imgs.length : 0;
  return n ? '本章有 ' + n + ' 张插图可显示' : '本书没有插图时不影响阅读';
}
function progModeName() {
  return ({ page: '显示页码', percent: '显示百分比', none: '不显示进度' }[localStorage.getItem('novel:rdProg') || 'page'] || '显示页码');
}
function openProgMode() {
  const cur = localStorage.getItem('novel:rdProg') || 'page';
  const m = openSheet('阅读进度设置',
    '<div class="set-note">选择正文底部显示哪一种进度。</div>'
    + [['page', '显示页码', '例如 3/12 页'], ['percent', '显示百分比', '例如 25%']].map(x =>
      '<button class="set-row" data-prog="' + x[0] + '"><span>' + x[1] + '<small style="display:block;color:#9b968c;font-size:12px;margin-top:3px">' + x[2] + '</small></span><i class="val">' + (cur === x[0] ? '<b class="tick">✓</b>' : '') + '</i></button>').join(''));
  m.querySelectorAll('[data-prog]').forEach(b => b.onclick = () => {
    localStorage.setItem('novel:rdProg', b.getAttribute('data-prog'));
    persistReaderPrefs(); closeSheet(); if (typeof rdRenderPage === 'function') rdRenderPage();
    toast('阅读进度' + b.querySelector('span').textContent.split('例如')[0]);
  });
}
function lockTimeName() {
  const v = localStorage.getItem('novel:keepOn') || 'system';
  return v === 'system' ? '系统时间' : v === 'always' ? '阅读时常亮' : v + ' 分钟';
}
function openLockTime() {
  const cur = localStorage.getItem('novel:keepOn') || 'system';
  const m = openSheet('锁屏时间',
    '<div class="set-note">选择阅读时是否让屏幕保持常亮；不修改手机系统的自动锁屏时间。</div>'
    + [['system', '跟随系统', '按手机系统设置的自动锁屏时间'], ['always', '阅读时常亮', '阅读页不自动息屏'], ['10', '10 分钟', '阅读 10 分钟后允许息屏'], ['30', '30 分钟', '阅读 30 分钟后允许息屏']].map(x =>
      '<button class="set-row" data-lock="' + x[0] + '"><span>' + x[1] + '<small style="display:block;color:#9b968c;font-size:12px;margin-top:3px">' + x[2] + '</small></span><i class="val">' + (cur === x[0] ? '<b class="tick">✓</b>' : '') + '</i></button>').join(''));
  m.querySelectorAll('[data-lock]').forEach(b => b.onclick = () => {
    localStorage.setItem('novel:keepOn', b.getAttribute('data-lock'));
    persistReaderPrefs(); applyReaderWake(); closeSheet();
    toast('锁屏时间：' + b.querySelector('span').childNodes[0].textContent);
  });
}
function openSettings(kind) {
  kind = kind || 'menu';
  if (kind === 'menu') {
    openSheet('设置',
      '<div class="set-list">'
      + '<button class="set-row" onclick="openSettings(\'look\')"><span>外观</span><i class="val">' + esc(themeName(getTheme())) + ' ›</i></button>'
      + '<button class="set-row" onclick="openSettings(\'taste\')"><span>不感兴趣管理</span><i class="val">' + (getDislike().length ? getDislike().length + ' 本 ›' : '›') + '</i></button>'
      + '<button class="set-row" onclick="openSettings(\'about\')"><span>关于应用</span><i class="val">›</i></button>'
      + (isAndroid() ? '<button class="set-row" onclick="openSettings(\'server\')"><span>服务器地址</span><i class="val">' + esc(srvHost()) + ' ›</i></button>' : '')
      + '</div>');
    return;
  }

  if (kind === 'look') {
    const cur = getTheme();
    const rows = THEMES.map(t => '<button class="set-row" data-t="' + t[0] + '"><span>' + t[1] + '</span><i class="val">' + (t[0] === cur ? '<b class="tick">✓</b>' : '') + '</i></button>').join('');
    const m = openSheet('外观',
      '<div class="set-list">' + rows + '</div>'
      + '<div class="set-hd-sub" style="margin-top:14px">字号 <span id="fsVal" style="color:#ff5a24">' + getFont() + '</span> px</div>'
      + '<div class="fs-slide"><input id="fsRange" type="range" min="12" max="30" step="1" value="' + getFont() + '"></div>'
      + '<div class="fs-row" id="fsRow">'
      + [['小', 14], ['标准', 17], ['大', 20], ['特大', 23]].map(x =>
        `<button data-fs="${x[1]}" class="${getFont() === x[1] ? 'on' : ''}">${x[0]}</button>`).join('')
      + '<button data-fs-d="-1">A−</button><button data-fs-d="1">A＋</button></div>'
      + '<div class="set-hd-sub" style="margin-top:12px">行距</div>'
      + '<div class="fs-row" id="lhRow">'
      + [[1.6, '紧凑'], [1.85, '标准'], [2.1, '宽松']].map(x => `<button data-lh="${x[0]}" class="${Math.abs(getLH() - x[0]) < 0.01 ? 'on' : ''}">${x[1]}</button>`).join('')
      + '</div>'
      + '<div class="set-hd-sub" style="margin-top:12px">段距</div>'
      + '<div class="fs-row" id="pmRow">'
      + [[0.45, '紧凑'], [0.78, '标准'], [1.2, '宽松']].map(x => `<button data-pm="${x[0]}" class="${Math.abs(getPM() - x[0]) < 0.01 ? 'on' : ''}">${x[1]}</button>`).join('')
      + '</div>'
      + '<div class="set-hd-sub" style="margin-top:12px">正文字体</div>'
      + '<div class="fs-row" id="famRow">' + FONTFAMS.map(f => `<button data-fam="${f[0]}" class="${getFontFam() === f[0] ? 'on' : ''}">${f[1]}</button>`).join('') + '</div>'
      + '<div class="set-hd-sub" style="margin-top:12px">翻页动画</div>'
      + '<div class="fs-row" id="animRow">' + ANIMS.map(a => `<button data-anim="${a[0]}" class="${getAnim() === a[0] ? 'on' : ''}">${a[1]}</button>`).join('') + '</div>'
      + '<button class="set-row" id="fsHant" style="margin-top:12px"><span>繁体阅读</span><i class="val">' + (hantOn() ? '已开启' : '关闭') + '</i></button>'
      + '<button class="set-row" id="fsDual"><span>双音色（旁白/对话分开）</span><i class="val">' + (localStorage.getItem('novel:ttsDialogVoice') ? '已开启' : '关闭') + '</i></button>'
      + '<button class="set-row" id="fsNightAuto" style="margin-top:12px"><span>定时夜间（22:00–7:00）</span><i class="val">' + (localStorage.getItem('novel:nightAuto') === '1' ? '已开启' : '关闭') + '</i></button>'
      + '<div class="set-note">字号、行距、段距改完立刻重排；阅读页点正文中间可调出设置。长按段落给这一段写评论，下拉加书签。</div>');
    m.querySelectorAll('.set-row').forEach(b => {
      b.onclick = () => { setTheme(b.getAttribute('data-t')); toast('已切换为' + themeName(b.getAttribute('data-t'))); closeSheet(); };
    });
    const na = document.getElementById('fsNightAuto');
    if (na) na.onclick = () => {
      const on = localStorage.getItem('novel:nightAuto') !== '1';
      localStorage.setItem('novel:nightAuto', on ? '1' : '0');
      persistReaderPrefs();
      na.querySelector('.val').textContent = on ? '已开启' : '关闭';
      applyTheme();
      toast(on ? '22:00–7:00 自动夜间' : '已关闭定时夜间');
    };
    m.querySelectorAll('[data-fam]').forEach(b => b.onclick = () => {
      setFontFam(b.getAttribute('data-fam'));
      m.querySelectorAll('[data-fam]').forEach(x => x.classList.toggle('on', x === b));
    });
    m.querySelectorAll('[data-anim]').forEach(b => b.onclick = () => {
      setAnim(b.getAttribute('data-anim'));
      m.querySelectorAll('[data-anim]').forEach(x => x.classList.toggle('on', x === b));
    });
    const hb = document.getElementById('fsHant');
    if (hb) hb.onclick = () => { const on = !hantOn(); hb.querySelector('.val').textContent = on ? '已开启' : '关闭'; setHant(on); };
    const db2 = document.getElementById('fsDual');
    if (db2) db2.onclick = () => {
      if (localStorage.getItem('novel:ttsDialogVoice')) { localStorage.removeItem('novel:ttsDialogVoice'); db2.querySelector('.val').textContent = '关闭'; toast('已关闭双音色'); }
      else { closeSheet(); openVoiceSheet(); toast('在「对话音色」里选一个音色即开启双音色'); }
    };
    const fsRange = document.getElementById('fsRange');
    if (fsRange) fsRange.oninput = () => { setFont(Number(fsRange.value)); refreshFs(); };
    const refreshFs = () => {
      const v = getFont();
      const val = document.getElementById('fsVal');
      if (val) val.textContent = v;
      const rg = document.getElementById('fsRange');
      if (rg) rg.value = String(v);
      m.querySelectorAll('[data-fs]').forEach(b => b.classList.toggle('on', Number(b.getAttribute('data-fs')) === v));
    };
    m.querySelectorAll('[data-fs]').forEach(b => b.onclick = () => { setFont(Number(b.getAttribute('data-fs'))); refreshFs(); });
    m.querySelectorAll('[data-fs-d]').forEach(b => b.onclick = () => { setFont(getFont() + Number(b.getAttribute('data-fs-d'))); refreshFs(); });
    m.querySelectorAll('[data-lh]').forEach(b => b.onclick = () => {
      setLH(Number(b.getAttribute('data-lh')));
      m.querySelectorAll('[data-lh]').forEach(x => x.classList.toggle('on', x === b));
      toast('行距已调整');
    });
    m.querySelectorAll('[data-pm]').forEach(b => b.onclick = () => {
      setPM(Number(b.getAttribute('data-pm')));
      m.querySelectorAll('[data-pm]').forEach(x => x.classList.toggle('on', x === b));
      toast('段距已调整');
    });
    return;
  }

  if (kind === 'taste') {
    const ids = getDislike();
    const known = {};
    getShelf().concat(getHistory()).forEach(b => { known[Number(b.id)] = b.title || ''; });
    const rows = ids.length
      ? ids.map(id => '<div class="bm-bm"><button class="bm-jump" data-id="' + id + '"><b>《' + esc(known[id] || ('书 #' + id)) + '》</b><span>' + (known[id] ? '恢复推荐' : '恢复') + '</span></button></div>').join('')
        + '<button class="set-btn ghost" id="tasteClear">清空全部</button>'
      : '<div class="set-note">还没有标记过“不感兴趣”，标记过的书只会降权，不会消失。</div>';
    const m = openSheet('不感兴趣管理', rows);
    m.querySelectorAll('.bm-jump').forEach(b => {
      b.onclick = () => { undislike(Number(b.getAttribute('data-id'))); closeSheet(); toast('已恢复推荐'); };
    });
    const cl = m.querySelector('#tasteClear');
    if (cl) cl.onclick = () => { localStorage.removeItem(DIS_KEY); closeSheet(); toast('已全部恢复'); };
    return;
  }

  if (kind === 'about') {
    const m = openSheet('关于应用',
      '<div class="about-box"><div class="about-logo">番</div>'
      + '<div class="about-name">星空书城</div>'
      + '<div class="about-ver" id="aboutVer">版本 --</div></div>'
      + '<div class="about-txt">一个自建的中文小说阅读站：书城、书架、分页阅读、逐句听书、后台管理一应俱全，数据都在自己的 NAS 上。</div>'
      + (clientVer() ? '<div class="set-list"><div class="set-row"><span>手机客户端</span><i class="val">' + clientVer() + '</i></div>'
        + '<div class="set-row" id="ckUpd"><span>检查更新</span><i class="val">›</i></div></div>' : ''));
    const ck = document.getElementById('ckUpd');
    if (ck) ck.onclick = () => {
      if (window.AndroidTTS && window.AndroidTTS.checkUpdateNow) {
        try { window.AndroidTTS.checkUpdateNow(); return; } catch (e) { }
      }
      // 网页端兜底：直接比对服务端版本
      api('/api/app/version').then(v => {
        const cur = clientVer() || v.version;
        const num = x => String(x || '').split('.').map(n => Number(n) || 0);
        const a = num(cur), b = num(v.version);
        let newer = false;
        for (let i = 0; i < 3; i++) { if ((b[i] || 0) > (a[i] || 0)) { newer = true; break; } if ((b[i] || 0) < (a[i] || 0)) break; }
        if (newer) location.href = v.apk_page || '/';
        else toast('当前已是最新版本（' + cur + '）');
      }).catch(() => toast('检查更新失败，请检查网络'));
    };
    api('/api/app/version').then(v => {
      const el = document.getElementById('aboutVer');
      if (el && v && v.version) el.textContent = '服务端 ' + v.version + (clientVer() ? ' · 客户端 ' + clientVer() : '');
    }).catch(() => { });
    return m;
  }

  if (kind === 'server') {
    let cur = '';
    try { cur = (window.AndroidTTS && AndroidTTS.getServer) ? AndroidTTS.getServer() : ''; } catch (e) { }
    openSheet('服务器地址',
      '<input class="set-in" id="srvUrl" placeholder="http://192.168.1.99:8090" value="' + esc(cur) + '">'
      + '<button class="set-btn" id="srvSave">保存并重新连接</button>'
      + '<div class="set-note">内网用局域网地址；在外网可填 Fonu 反代出来的 https 地址（需配置证书）。</div>').querySelector('#srvSave').onclick = () => {
      const u = document.getElementById('srvUrl').value.trim();
      if (!/^https?:\/\//.test(u)) return toast('地址需以 http:// 或 https:// 开头');
      try { AndroidTTS.setServer(u.replace(/\/$/, '')); } catch (e) { toast('保存失败'); }
      closeSheet();
    };
    return;
  }
}

// ---------- 我的 ----------
function openNotices() {
  if (!uTok()) {
    const m = openSheet('消息中心',
      '<div class="set-note">回复提醒、点赞提醒需要登录账号才能跨设备收到；没登录时只在本机记一个红点，不会丢，但也推不到手机上。</div>'
      + '<button class="set-btn" id="ntLogin">去登录 / 注册</button>');
    m.querySelector('#ntLogin').onclick = () => { closeSheet(); openUserCenter(); };
    return;
  }
  const m = openSheet('消息中心', '<div id="ntBox" class="cm-list"><div class="empty">加载中…</div></div>');
  api('/api/notices?limit=40').then(d => {
    const box = m.querySelector('#ntBox');
    const items = d.items || [];
    box.innerHTML = items.length ? items.map(x =>
      '<div class="nt-item' + (x.read_at ? '' : ' unread') + '"><div class="nt-k">' + (x.kind === 'reply' ? '💬 回复' : '♥ 点赞') + '</div>'
      + '<div class="nt-t">' + esc(x.text) + '</div>'
      + '<div class="nt-d">' + esc((x.created_at || '').slice(5, 16)) + '</div></div>').join('')
      : '<div class="empty">还没有新消息</div>';
    if (!items.length) return;
    api('/api/notices/read', { method: 'POST', headers: { 'Content-Type': 'application/json' } }).catch(() => { });
  }).catch(() => { m.querySelector('#ntBox').innerHTML = '<div class="empty">加载失败</div>'; });
}

function openFollowUpdates() {
  if (!uTok()) {
    const m = openSheet('追更提醒', '<div class="set-note">登录后才会记录你每本书看到第几章，有更新时在这里提醒你。</div>'
      + '<button class="set-btn" id="fuLogin">去登录 / 注册</button>');
    m.querySelector('#fuLogin').onclick = () => { closeSheet(); openUserCenter(); };
    return;
  }
  const m = openSheet('追更更新', '<div id="fuBox" class="cm-list"><div class="empty">加载中…</div></div>');
  api('/api/follow/updates').then(d => {
    const box = m.querySelector('#fuBox');
    const items = d.items || [];
    box.innerHTML = items.length ? items.map(x =>
      '<a class="set-row" href="#/book/' + x.book_id + '" onclick="closeSheet()"><span>' + esc(x.title) + '</span>'
      + '<i class="val">新增 ' + Math.max(0, (x.chapter_count || 0) - (x.last_ch || 0)) + ' 章 ›</i></a>').join('')
      : '<div class="empty">书架里的书都追到最新了</div>';
  }).catch(() => { m.querySelector('#fuBox').innerHTML = '<div class="empty">加载失败</div>'; });
}

function humanSize(n) {
  n = Number(n) || 0;
  if (n > 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + ' MB';
  if (n > 1024) return Math.round(n / 1024) + ' KB';
  return n + ' B';
}

function openStorage() { go('#/downloads'); }

async function downloadStoreInfo() {
  try {
    if (window.UiNative && window.UiNative.storageInfo) {
      const d = JSON.parse(window.UiNative.storageInfo() || '{}');
      if (d && d.total) return d;
    }
  } catch (e) { }
  try {
    if (navigator.storage && navigator.storage.estimate) {
      const e = await navigator.storage.estimate();
      if (e && e.quota) return { total: e.quota, free: Math.max(0, e.quota - (e.usage || 0)), used: e.usage || 0, app: e.usage || 0, quotaOnly: 1 };
    }
  } catch (e) { }
  return {};
}

async function downloadedItems() {
  const map = new Map();
  if (offStore.ok()) {
    offAll().forEach(b => map.set(Number(b.bookId), {
      bookId: Number(b.bookId), title: b.title || '', author: b.author || '', cover: b.cover || '',
      n: (b.chapters || []).length, size: (b.chapters || []).reduce((a, c) => a + (c.content || '').length, 0), src: 'app'
    }));
  }
  try {
    const ks = (await idbKeys()).filter(k => String(k).indexOf('book:') === 0);
    for (const k of ks) {
      const m = await idbGet(k);
      if (!m || !m.bookId) continue;
      const id = Number(m.bookId);
      if (map.has(id)) { if (!map.get(id).size) map.get(id).size = Number(m.size || 0); continue; }
      map.set(id, { bookId: id, title: m.title || '', author: m.author || '', cover: m.cover || '',
        n: Number(m.n || (m.ids || []).length || 0), size: Number(m.size || 0), src: 'idb' });
    }
  } catch (e) { }
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (!k || k.indexOf('novel:dl:') !== 0) continue;
    try {
      const d = JSON.parse(localStorage.getItem(k) || '{}');
      const id = Number(d.bookId); if (!id || map.has(id)) continue;
      map.set(id, { bookId: id, title: d.title || '', author: d.author || '', cover: d.cover || '',
        n: (d.chapters || []).length, size: (localStorage.getItem(k) || '').length, src: 'local' });
    } catch (e) { }
  }
  return [...map.values()].sort((a, b) => b.bookId - a.bookId);
}

async function deleteDownloaded(id) {
  id = Number(id);
  try { if (offStore.ok()) offStore.del(id); } catch (e) { }
  try {
    const m = await idbGet('book:' + id);
    const ids = (m && (m.ids || (m.chapters || []).map(c => c.id))) || [];
    for (const cid of ids) await idbDel('ch:' + Number(cid));
    await idbDel('book:' + id);
  } catch (e) { }
  try { localStorage.removeItem('novel:dl:' + id); localStorage.removeItem('novel:dlmeta:' + id); } catch (e) { }
  __offBooks = null;
  delete dlTasks[id];
  toast('已删除下载');
  renderDownloads();
}

async function openDownloaded(id) {
  id = Number(id);
  let first = 0;
  try {
    const b = offStore.ok() ? offStore.book(id) : null;
    if (b && b.chapters && b.chapters.length) first = b.chapters[0].id;
  } catch (e) { }
  if (!first) {
    try { const m = await idbGet('book:' + id); first = (m && (m.ids || [])[0]) || 0; } catch (e) { }
  }
  if (!first) {
    try {
      const b = JSON.parse(localStorage.getItem('novel:dl:' + id) || 'null');
      first = (b && b.chapters && b.chapters[0].id) || 0;
    } catch (e) { }
  }
  if (first) location.hash = '#/read/' + first;
  else toast('这本书的离线内容不完整，重新下载一下');
}

async function renderDownloads() {
  headerBack('我的下载');
  window.scrollTo(0, 0);
  view.innerHTML = '<div class="empty">正在读取下载…</div>';
  const [items, st] = await Promise.all([downloadedItems(), downloadStoreInfo()]);
  const active = Object.values(dlTasks).filter(t => t.status === 'downloading').sort((a, b) => b.ts - a.ts);
  const used = Number(st.used || 0);
  const total = Number(st.total || 0);
  const free = Number(st.free || 0);
  const pct = total ? Math.max(0, Math.min(100, (total - free) / total * 100)) : 0;
  const appUsed = Number(st.app || 0) || items.reduce((a, x) => a + (x.size || 0), 0);
  const rom = x => x ? (x > 1073741824 ? (x / 1073741824).toFixed(1) + ' GB' : (x > 1048576 ? (x / 1048576).toFixed(1) + ' MB' : Math.round(x / 1024) + ' KB')) : '—';
  view.innerHTML = '<div class="dl-page">'
    + '<div class="dl-head"><button id="dlEdit">' + (dlEditing ? '完成' : '编辑') + '</button></div>'
    + '<div class="dl-tabs"><span class="on">已下载 <i>' + items.length + '</i></span><span>下载中 <i>' + active.length + '</i></span></div>'
    + (active.length ? '<div class="dl-sec">下载中</div><div class="dl-list">' + active.map(t => {
      const p = Math.max(1, Math.min(99, t.pct || 1));
      return '<div class="dl-item" id="dlp-' + t.bookId + '">'
        + '<span class="dl-ring dl-busy"><svg viewBox="0 0 36 36"><circle class="dl-bg" cx="18" cy="18" r="16"></circle>'
        + '<circle class="dl-fg" cx="18" cy="18" r="16" style="stroke-dasharray:' + DL_CIRC + ';stroke-dashoffset:' + (DL_CIRC * (1 - p / 100)) + '"></circle></svg><b class="dl-arrow">' + Math.round(p) + '</b></span>'
        + '<div class="dl-meta"><b>' + esc(t.title || ('书#' + t.bookId)) + '</b><span><em class="dlp-n">' + (t.done || 1) + ' / ' + (t.total || 0) + ' 章</em> · <em class="dlp-pct">' + p + '%</em></span></div>'
        + '<div class="dl-wait">下载中</div></div>';
    }).join('') + '</div>' : '')
    + '<div class="dl-sec">已下载</div>'
    + (items.length ? '<div class="dl-list">' + items.map(x => '<div class="dl-item" data-open="' + x.bookId + '">'
      + '<div class="dl-cover">' + (x.cover ? '<img src="' + esc(coverThumb(x.cover)) + '" alt="">' : esc((x.title || '书').slice(0, 1))) + '</div>'
      + '<div class="dl-meta"><b>' + esc(x.title || ('书#' + x.bookId)) + '</b><span>' + (x.n || 0) + ' 章 · ' + rom(x.size) + '</span></div>'
      + (dlEditing ? '<button class="dl-del" data-del="' + x.bookId + '">删除</button>' : '<span class="dl-more">›</span>')
      + '</div>').join('') + '</div>' : '<div class="empty" style="padding:36px 20px">还没有下载整本书<br><br>打开一本书，点顶部的 ⤓ 下载，成功后会自动加入书架</div>')
    + '<div class="dl-store"><div class="dl-store-hd"><span>' + (st.quotaOnly ? '应用存储配额' : '手机存储') + '</span><b>' + rom(free) + ' 可用 / 共 ' + rom(total) + '</b></div>'
    + '<div class="dl-bar"><i style="width:' + pct.toFixed(1) + '%"></i></div>'
    + '<div class="dl-store-ft"><span>星空书城占用 <b>' + rom(appUsed) + '</b></span><span>已用 ' + rom(used) + '</span></div></div>'
    + '</div>';
  const edit = document.getElementById('dlEdit');
  if (edit) edit.onclick = () => { dlEditing = !dlEditing; renderDownloads(); };
  view.querySelectorAll('[data-open]').forEach(row => row.onclick = (ev) => {
    if (ev.target.closest('[data-del]')) return;
    openDownloaded(row.getAttribute('data-open'));
  });
  view.querySelectorAll('[data-del]').forEach(b => b.onclick = async (ev) => {
    ev.stopPropagation();
    await deleteDownloaded(b.getAttribute('data-del'));
  });
}

function openStorage_legacy() {
  const list = offStore.ok() ? offStore.list() : [];
  const local = [];
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    if (k && k.indexOf('novel:dl:') === 0) {
      try { const d = JSON.parse(localStorage.getItem(k)); local.push({ bookId: d.bookId, title: d.title, n: (d.chapters || []).length, size: (localStorage.getItem(k) || '').length }); } catch (e) { }
    }
  }
  const m = openSheet('离线存储',
    '<div class="set-note">已下载整本的书可以直接离线读，不占网络。</div>'
    + '<div id="stBox">' + ((list.length || local.length) ? '' : '<div class="empty">还没有下载整本书</div>') + '</div>');
  const box = m.querySelector('#stBox');
  box.innerHTML = list.map(x =>
    '<div class="set-row"><span>' + esc(x.title || ('书#' + x.bookId)) + '<small style="color:#9aa0aa"> · ' + ((x.chapters || []).length) + ' 章</small></span>'
    + '<i class="val"><button class="mini" data-offs="' + x.bookId + '">删除</button></i></div>').join('')
    + local.map(x =>
    '<div class="set-row"><span>' + esc(x.title || ('书#' + x.bookId)) + '<small style="color:#9aa0aa"> · ' + x.n + ' 章 · ' + humanSize(x.size) + '</small></span>'
    + '<i class="val"><button class="mini" data-offl="' + x.bookId + '">删除</button></i></div>').join('');
  box.querySelectorAll('[data-offs]').forEach(b => b.onclick = () => { offStore.del(b.dataset.offs); __offBooks = null; toast('已删除'); closeSheet(); openStorage(); });
  box.querySelectorAll('[data-offl]').forEach(b => b.onclick = () => { localStorage.removeItem('novel:dl:' + b.dataset.offl); toast('已删除'); closeSheet(); openStorage(); });
}

async function renderMine() {
  headerMine();
  window.scrollTo(0, 0);
  await loadUser();
  const hist = getHistory();
  const last = hist[0];
  let noticeBadge = 0, followBadge = 0;
  if (uTok()) {
    try { const n = await api('/api/notices?limit=5'); noticeBadge = n.unread || 0; } catch (e) { }
    try { const f = await api('/api/follow/updates'); followBadge = f.count || 0; } catch (e) { }
  }
  const coins = getCoins();

  view.innerHTML = `
    <div class="me-head" onclick="openUserCenter()">
      <div class="me-avatar">${esc(avatarChar())}</div>
      <div class="nm">${esc(nickText())}<small>${uTok() ? (isAuthor() ? ' · 作者 · 我的书库 ' + (window.myBookCount || 0) + ' 本' : ' · 读者') : ' · 点这里登录 / 注册'}</small></div>
      <span class="arrow">›</span>
    </div>
    <div class="me-icons">
      <a class="me-ic" href="#/history">${SV.clock}<span>浏览历史</span></a>
      <button class="me-ic" id="meNotice">${SV.bell}<span>消息中心${noticeBadge ? '<b class="dot">' + noticeBadge + '</b>' : ''}</span></button>
      <button class="me-ic" id="meFollow">${SV.update}<span>追更${followBadge ? '<b class="dot">' + followBadge + '</b>' : ''}</span></button>
      <button class="me-ic" id="meStore">${SV.save}<span>我的下载</span></button>
    </div>
    <div class="set-list">
      ${uTok() && isAuthor() ? '<button class="set-row" onclick="go(\'#/mybooks\')"><span>我的书库</span><i class="val">上传 / 管理我的书 ›</i></button>' : ''}
      <button class="set-row" onclick="openSettings('look')"><span>外观</span><i class="val">${esc(themeName(getTheme()))} ›</i></button>
      <button class="set-row" onclick="showReaderTips()"><span>阅读手势说明</span><i class="val">›</i></button>
      <button class="set-row" onclick="openSettings('taste')"><span>不感兴趣管理</span><i class="val">${getDislike().length ? getDislike().length + ' 本 ›' : '›'}</i></button>
      <button class="set-row" onclick="openSettings('about')"><span>关于应用</span><i class="val">›</i></button>
    </div>
    ${last ? `<a class="cont-card" href="#/read-book/${last.id}">
      <div class="cover">${last.cover ? `<img src="${esc(last.cover)}" alt="">` : ''}</div>
      <div class="txt">
        <div class="t">${esc(last.title)}</div>
        <div class="d">${esc(last.chapter || '继续阅读')}</div>
      </div>
      <span class="go">继续阅读 <b>›</b></span>
    </a>` : `<a class="cont-card" href="#/shelf">
      <div class="cover"></div>
      <div class="txt"><div class="t">还没有在读的书</div><div class="d">去书城挑一本开始看</div></div>
      <span class="go">去书城 <b>›</b></span>
    </a>`}
    <div class="dots-row"><i class="on"></i><i></i><i></i></div>
    <div class="feed" id="mineFeed"></div>`;

  const mn = document.getElementById('meNotice'); if (mn) mn.onclick = openNotices;
  const mf = document.getElementById('meFollow'); if (mf) mf.onclick = openFollowUpdates;
  const ms = document.getElementById('meStore'); if (ms) ms.onclick = openStorage;
  try {
    const d = await api('/api/recommend?size=8&seed=' + rnd() + disParam());
    const box = document.getElementById('mineFeed');
    if (box) { box.innerHTML = (d.items || []).map(feedCard).join(''); bindLongPress(box); }
  } catch (e) { }
}

// ---------- 详情 / 阅读 ----------
async function renderBook(id) {
  sessionStorage.removeItem('novel:fromReader');
  header.style.display = '';
  header.innerHTML = `<div class="hd-row"><button class="hd-back" onclick="goHome()">‹</button><div class="hd-title">书籍详情</div></div>`;
  window.scrollTo(0, 0);
  const d = await api('/api/books/' + id);
  const b = d.book, chs = d.chapters || [];
  track('detail', b.id);
  const done = String(b.status || '') === '完结';
  const isComic = String(b.kind || 'text') === 'comic';
  const firstCid = chs[0] ? chs[0].id : 0;
  let pcid = getProgress(b.id) || firstCid;
  let remoteCh = 0, remotePara = 0;
  if (uTok() && !isComic) {
    try {
      const pg = await api('/api/progress?book=' + b.id);
      if (pg && pg.login && pg.last_ch) {
        remoteCh = Number(pg.last_ch);
        remotePara = Math.max(0, Number(pg.last_para) || 0);
      }
      const rat = Date.parse(String((pg && pg.at) || '').replace(' ', 'T')) || 0;
      const localCh = Number(getProgress(b.id) || 0);
      const lat = getProgressAt(b.id);
      if (remoteCh && (!localCh || rat > lat + 60000)) {
        setProgress(b.id, remoteCh);
        try { localStorage.setItem('novel:pos:' + b.id, JSON.stringify({ cid: remoteCh, para: remotePara, at: rat || Date.now() })); } catch (e) { }
        pcid = remoteCh;
        if (localCh && localCh !== remoteCh) toast('已同步你在别的设备上的阅读进度');
      } else if (localCh) {
        pcid = localCh;
      }
    } catch (e) { }
  }
  view.innerHTML = `
    <div class="detail-hero">
      <div class="cover">${b.cover ? `<img src="${esc(coverThumb(b.cover))}" alt="">` : ''}</div>
      <div class="info">
        <h1>${esc(b.title)}</h1>
        <div class="au"><button class="author-link" onclick="go('#/author/${encodeURIComponent(b.author || '佚名')}')">${esc(b.author || '佚名')} ›</button> · ${done ? '已完结' : '连载中'}</div>
        <div class="tags">
          <span class="tag orange">${b.rating ? b.rating + '分' : '暂无评分'}${b.rating_count ? ' · ' + b.rating_count + '人评' : ''}</span>
          <span class="tag">${heat(b.views)}人在读</span>
          <span class="tag">${isComic ? ((b.page_count || 0) + '页漫画') : (chs.length + '章')}</span>
        </div>
      </div>
    </div>
    <div class="card detail-action-card">
      <div class="detail-actions">
        ${isComic ? `<a class="btn detail-read" href="#/comic/${b.id}">${comicProgress(b.id) ? '继续看' : '开始看'}</a>`
          : (pcid ? `<a class="btn detail-read" href="#/read/${pcid}">${getProgress(b.id) ? '继续阅读' : '开始阅读'}</a>`
          : '<span class="btn detail-read disabled">暂无章节</span>')}
        <div class="detail-mini">
          <button class="btn ghost" id="favBtn">${inShelf(b.id) ? '已在书架' : '加入书架'}</button>
          <button class="btn ghost" id="shareBtn">分享</button>
          ${isComic ? '' : `<button class="btn ghost dl-btn" id="dlBookBtn" data-dl-book="${b.id}">${dlRingHTML('small')}<span class="dl-label">下载全本</span></button>`}
        </div>
      </div>
    </div>
    <div class="card">
      <div style="font-size:14px;color:#8f8f99;margin-bottom:10px">内容简介</div>
      <div style="font-size:14px;line-height:1.8;color:#3a3a42">${esc(b.intro || '暂无简介')}</div>
      ${(b.tags && b.tags.length) ? `<div class="bk-tags">${b.tags.map(t => `<span onclick="go('#/tag/${encodeURIComponent(t)}')">${esc(t)}</span>`).join('')}</div>` : ''}
    </div>
    <div class="card" id="likeCard" style="display:none">
      <div class="cm-top"><b>猜你喜欢</b><span>同类好书</span></div>
      <div class="like-row" id="likeRow"></div>
    </div>
    <div class="card" id="cmCard">
      <div class="cm-top"><b>书友评论</b><span id="cmCount">${b.comment_count || 0} 条</span></div>
      <div id="cmList" class="cm-list"></div>
      <div class="cm-write">
        <input id="cmInput" class="cm-in" placeholder="${uTok() ? '说点什么…' : '说点什么…（未登录也能评论）'}" maxlength="300">
        <button class="cm-send" id="cmSend">发送</button>
      </div>
      <div class="cm-more" id="cmMore">查看全部评论 ›</div>
    </div>
    ${isComic ? `<div class="card" style="padding:16px 14px"><div style="font-size:14px;color:#8f8f99;margin-bottom:8px">漫画</div>
      <div style="font-size:14px;line-height:1.8;color:#3a3a42">共 ${b.page_count || 0} 页，点击上方按钮开始看。</div></div>` : `
    <div class="card" style="padding:14px 14px 4px">
      <div style="display:flex;justify-content:space-between;margin-bottom:6px">
        <span style="font-size:14px;color:#8f8f99">目录</span>
        <span style="font-size:12.5px;color:#b0b0b9">共 ${chs.length} 章</span>
      </div>
      <div id="chList">${chs.length ? chs.slice(0, 60).map(c => `<a class="chapter-item" href="#/read/${c.id}">
        <span>${esc(c.title)}</span><span class="n">${c.idx}</span></a>`).join('')
        : '<div class="empty" style="padding:24px">这本还没有章节</div>'}</div>
      ${chs.length > 60 ? `<button class="btn ghost" id="chMore" style="width:100%;margin:8px 0 12px">显示全部 ${chs.length} 章</button>` : ''}
    </div>`}`;
  loadComments(document.getElementById('cmList'), b.id, 0, 3);
  const cmSendBtn = document.getElementById('cmSend');
  if (cmSendBtn) cmSendBtn.onclick = () => sendComment(b.id, 0, document.getElementById('cmInput'));
  const cmMoreEl = document.getElementById('cmMore');
  if (cmMoreEl) cmMoreEl.onclick = () => openBookComments(b.id, 0);
  const chMore = document.getElementById('chMore');
  if (chMore) chMore.onclick = () => {
    document.getElementById('chList').innerHTML = chs.map(c => `<a class="chapter-item" href="#/read/${c.id}">
      <span>${esc(c.title)}</span><span class="n">${c.idx}</span></a>`).join('');
    chMore.style.display = 'none';
  };
  const shareBtn = document.getElementById('shareBtn');
  if (shareBtn) shareBtn.onclick = () => openShareSheet(b);
  const dlBookBtn = document.getElementById('dlBookBtn');
  if (dlBookBtn) dlBookBtn.onclick = () => downloadBook(b.id, 'dlBookBtn');
  syncDlBtn(b.id);
  loadLikeRow(b);
  const fav = document.getElementById('favBtn');
  if (fav) fav.onclick = () => {
    if (inShelf(b.id)) { removeShelf(b.id); toast('已移出书架'); }
    else { addShelf(b); toast('已加入书架'); }
    fav.textContent = inShelf(b.id) ? '已在书架' : '加入书架';
  };
}

// ---------- 阅读：左右翻页 + 听书 ----------
let rd = { page: 0, pages: 1, sent: [], prev: 0, next: 0, paras: [], bookId: 0 };
var rdNavLock = false, rdRenderSeq = 0;
let rdBackLock = false;
function goRead(cid, push, page) {
  cid = Number(cid);
  if (!cid) return;
  if (Number(page) >= 0) {
    try { sessionStorage.setItem('novel:ttsJumpPage', JSON.stringify({ cid: cid, page: Number(page) })); } catch (e) { }
  }
  const h = '#/read/' + cid;
  const inReader = /^#\/read\//.test(location.hash || '');
  if (inReader && !push) {
    if (location.hash === h) return;
    try { history.replaceState(null, '', h); } catch (e) { location.hash = h; return; }
    route();
    return;
  }
  location.hash = h;
}

function rdBack() {
  if (rdBackLock) return;
  stopAutoRead();
  rdBackLock = true;
  setTimeout(() => { rdBackLock = false; }, 700);
  // 听书不随离开阅读页停止：回首页后继续播，底部迷你条可回听书处/停止
  // 阅读页返回直接回书城首页，不再逐章倒退，也不停在详情页
  sessionStorage.removeItem('novel:fromReader');
  try { history.replaceState(null, '', '#/'); route(); }
  catch (e) { location.hash = '#/'; }
}
let rdNotes = {};
let rdClock = null, rdNowTimer = 0;
let rdPendingLast = false;
let rdAutoPlayNext = false;
function renderSleepRow() {
  const box = document.getElementById('rdSleep');
  if (!box) return;
  const cur = Number(localStorage.getItem('novel:ttsSleep') || 0);
  box.innerHTML = [0, 15, 30, 60].map(m =>
    '<button class="r' + (cur === m ? ' on' : '') + '" data-sleep="' + m + '">' + (m ? m + ' 分钟' : '关闭') + '</button>').join('');
  box.querySelectorAll('[data-sleep]').forEach(b => b.onclick = () => {
    const m = Number(b.getAttribute('data-sleep'));
    localStorage.setItem('novel:ttsSleep', String(m));
    if (m > 0) tts.sleepAt = Date.now() + m * 60000; else tts.sleepAt = 0;
    renderSleepRow();
    toast(m > 0 ? m + ' 分钟后自动停止' : '已关闭定时');
  });
}

async function openVoiceSheet() {
  let sheet = document.getElementById('rdSheet');
  if (!sheet) {
    sheet = document.createElement('div');
    sheet.id = 'rdSheet';
    sheet.className = 'rd-sheet';
    sheet.innerHTML = '<div class="h">语音设置</div><div id="rdVoiceList" class="vlist"></div>'
      + '<div class="h" style="margin-top:6px">播放语速 <span id="rdRateVal" style="color:#ff5a24"></span></div>'
      + '<div id="rdRates" class="rates"></div>'
      + '<div class="h" style="margin-top:10px">听书定时</div>'
      + '<div id="rdSleep" class="rates"></div>'
      + '<div class="h" style="margin-top:10px">单章循环</div>'
      + '<div class="rates"><button class="r' + (localStorage.getItem('novel:ttsLoop') === '1' ? ' on' : '') + '" id="rdLoop">' + (localStorage.getItem('novel:ttsLoop') === '1' ? '单章循环：开' : '单章循环：关') + '</button></div>'
      + '<button class="c" id="rdVoiceTest">试听当前音色</button>'
      + '<button class="c" id="rdSheetClose">关闭</button>';
    document.body.appendChild(sheet);
    document.getElementById('rdSheetClose').onclick = () => { sheet.classList.remove('on'); };
    document.getElementById('rdVoiceTest').onclick = () => {
      try { new Audio(ttsUrl('这是当前音色的试听。')).play().catch(() => toast('试听失败，请稍后再试')); }
      catch (e) { toast('试听失败'); }
    };
  }

  const opt = await ttsOptions();
  const cfg = ttsCfg();
  let edgeVoices = (opt.edge && opt.edge.voices) || [];
  // 服务端没返回音色（离线/接口慢）时用内置清单兜底，保证一定能选男声/女声
  if (!edgeVoices.length) edgeVoices = [
    { id: 'zh-CN-XiaoxiaoNeural', name: '晓晓 · 女声（标准）' },
    { id: 'zh-CN-XiaoyiNeural', name: '晓伊 · 女声（活泼）' },
    { id: 'zh-CN-XiaochenNeural', name: '晓辰 · 女声（自然）' },
    { id: 'zh-CN-XiaohanNeural', name: '晓涵 · 女声（沉稳）' },
    { id: 'zh-CN-YunxiNeural', name: '云希 · 男声（青年）' },
    { id: 'zh-CN-YunjianNeural', name: '云健 · 男声（浑厚）' },
    { id: 'zh-CN-YunyangNeural', name: '云扬 · 男声（播音）' },
    { id: 'zh-CN-XiaobeiNeural', name: '晓北 · 女声（东北）' },
    { id: 'zh-CN-XiaoniNeural', name: '晓妮 · 女声（陕西）' }
  ];
  const curEdge = cfg.voice || (edgeVoices[0] && edgeVoices[0].id) || '';
  const rows = [];

  if (edgeVoices.length) {
    rows.push('<div class="vh">在线音色 · Edge<small>' + (opt.edge.available ? '音质自然，需联网' : '服务器未装 edge-tts，将自动回落到在线合成') + '</small></div>');
    edgeVoices.forEach(v => {
      const on = v.id === curEdge;
      rows.push('<button class="vrow' + (on ? ' sel' : '') + '" data-kind="edge" data-v="' + esc(v.id) + '"><b>' + esc(v.name) + '</b><span>在线合成</span></button>');
    });
  }
  const list = document.getElementById('rdVoiceList');
  list.innerHTML = rows.length ? rows.join('') + '<div class="set-note" style="padding:10px 2px 0">只使用在线语音；音色、语速、听书定时都在这里设置。</div>'
    : '<div class="empty">在线音色暂时不可用，请检查网络或服务器</div>';
  list.querySelectorAll('.vrow').forEach(b => {
    b.onclick = () => {
      const val = b.getAttribute('data-v');
      setStore('novel:ttsEdgeVoice', val);
      setStore('novel:ttsEngine', 'edge');
      list.querySelectorAll('.vrow').forEach(x => x.classList.remove('sel'));
      b.classList.add('sel');
      toast('已切换在线音色');
      if (tts.playing) {
        tts.mode = 'server';
        if (ttsAudio) { try { ttsAudio.pause(); } catch (e) { } }
        speakCurrent();
      }
    };
  });

  // 语速：0.5× – 3×，选中即生效（正在朗读时实时变速）
  const box = document.getElementById('rdRates');
  const showRate = () => {
    box.querySelectorAll('.rchip').forEach(x => {
      x.classList.toggle('on', Math.abs(parseFloat(x.getAttribute('data-r')) - tts.rate) < 0.01);
    });
    document.getElementById('rdRateVal').textContent = tts.rate.toFixed(2).replace(/0$/, '') + '×';
  };
  box.innerHTML = TTS_RATES.map(r =>
    `<button class="rchip${Math.abs(r - tts.rate) < 0.01 ? ' on' : ''}" data-r="${r}">${r}×</button>`).join('');
  box.querySelectorAll('.rchip').forEach(b => {
    b.onclick = () => {
      applyRate(b.getAttribute('data-r'));
      showRate();
      if (tts.playing) {
        if (tts.mode === 'android') speakCurrent();
        else if (tts.mode === 'web' && window.speechSynthesis) {
          try { speechSynthesis.cancel(); } catch (e) { }
          speakCurrent();
        }
      }
      toast('语速 ' + tts.rate + '×');
    };
  });
  showRate();
  sheet.classList.add('on');
}

function rdLayout(keepPage) {
  const wrap = document.getElementById('rdWrap');
  const body = document.getElementById('rdBody');
  if (!wrap || !body) return;
  const fs = getFont();
  const lh = getLH(), pm = getPM();
  body.style.fontSize = fs + 'px';
  const width = Math.max(240, body.clientWidth || wrap.clientWidth);
  let avail = body.clientHeight || wrap.clientHeight;
  if (!(avail > 160)) {
    const top = wrap.getBoundingClientRect().top || 60;
    avail = Math.max(160, window.innerHeight - top - 40);
  }

  const items = [];
  rd.paras.forEach((p, pi) => {
    const sents = p.match(/[^。！？!?…；;]+[。！？!?…；;]?[”’"」』]?/g) || [p];
    let first = true;
    sents.forEach(st => { if (!st) return; items.push({ t: st, brk: first, pi: pi }); first = false; });
  });

  // 分页缓存：同章 + 同字号/行距/段距 + 同宽度可直接复用
  const cacheKey = 'novel:pgc:' + (rd.cid || 0) + ':' + fs + ':' + width + ':' + Math.round(avail) + ':' + lh + ':' + pm + ':' + getFontFam();
  if (items.length && !rd._splitting) {
    try {
      const counts = JSON.parse(localStorage.getItem(cacheKey) || 'null');
      if (Array.isArray(counts) && counts.length) {
        const total = counts.reduce((a, b) => a + b, 0);
        if (total === items.length) {
          const pages = []; let idx = 0;
          counts.forEach(c => { pages.push(items.slice(idx, idx + c)); idx += c; });
          rd.sent = pages; rd.pages = pages.length;
          let acc2 = 0;
          rd.offsets = pages.map(pg => { const st0 = acc2; pg.forEach(x => acc2 += x.t.length); return st0; });
          rd.page = keepPage ? Math.min(rd.page, rd.pages - 1) : 0;
          rdRenderPage(); return;
        }
      }
    } catch (e) { }
  }
  if (!items.length) {
    rd.sent = [[{ t: '（本章暂无正文）', brk: true, pi: 0 }]];
    rd.pages = 1; rd.page = 0; rdRenderPage(); return;
  }

  // 用真实排版测量分页，保证每页填满（不再按字数估算）
  const probe = document.createElement('div');
  probe.className = 'rd-body';
  probe.style.cssText = 'position:absolute;left:-99999px;top:0;height:auto;overflow:visible;line-height:' + lh + ';font-size:' + fs + 'px;width:' + width + 'px';
  document.body.appendChild(probe);

  const paint = (from, to) => {
    probe.innerHTML = '';
    let para = null;
    for (let i = from; i < to; i++) {
      const it = items[i];
      if (!para || it.brk) { para = document.createElement('p'); probe.appendChild(para); }
      const sp = document.createElement('span');
      sp.textContent = it.t;
      para.appendChild(sp);
    }
    return probe.scrollHeight;
  };

  const pages = [];
  let start = 0;
  while (start < items.length && pages.length < 500) {
    let lo = start + 1, hi = items.length, best = start;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (paint(start, mid) <= avail) { best = mid; lo = mid + 1; } else { hi = mid - 1; }
    }
    if (best <= start) {
      // 单句就超一页：按比例切开
      const it = items[start];
      const hOne = paint(start, start + 1);
      let cut = Math.max(6, Math.floor(it.t.length * avail / Math.max(1, hOne)));
      if (cut >= it.t.length) cut = Math.max(1, it.t.length - 1);
      rd._splitting = true;
      items.splice(start, 1,
        { t: it.t.slice(0, cut), brk: it.brk, pi: it.pi },
        { t: it.t.slice(cut), brk: false, pi: it.pi });
      best = start + 1;
    }
    pages.push(items.slice(start, best));
    start = best;
  }
  probe.remove();

  rd.sent = pages.length ? pages : [[{ t: '（本章暂无正文）', brk: true, pi: 0 }]];
  if (!rd._splitting) {
    try {
      localStorage.setItem(cacheKey, JSON.stringify(rd.sent.map(pg => pg.length)));
    } catch (e) { }
  }
  rd._splitting = false;
  rd.pages = rd.sent.length;
  let acc = 0;
  rd.offsets = rd.sent.map(pg => { const st0 = acc; pg.forEach(x => acc += x.t.length); return st0; });
  if (rdPendingLast) { rd.page = rd.pages - 1; rdPendingLast = false; }
  else if (typeof rdPendingPara === 'number' && rdPendingPara >= 0) {
    let hit = -1;
    for (let p = 0; p < rd.sent.length && hit < 0; p++) {
      if ((rd.sent[p] || []).some(x => Number(x.pi) === rdPendingPara && String(x.t || '').trim())) hit = p;
    }
    rd.page = hit >= 0 ? hit : (keepPage ? Math.min(rd.page, rd.pages - 1) : 0);
    rdPendingPara = -1;
  }
  else if (typeof rdPendingPage === 'number' && rdPendingPage >= 0) {
    rd.page = Math.min(rdPendingPage, rd.pages - 1); rdPendingPage = -1;
  }
  else rd.page = keepPage ? Math.min(rd.page, rd.pages - 1) : 0;
  rdRenderPage();
}

// 把页码/段落进度存本地，登录后再同步到服务端（跨设备续读能落到具体段落）
let rdPosTimer = 0;
let rdPendingPara = -1, rdPendingPage = -1;
function scheduleRdPos() {
  clearTimeout(rdPosTimer);
  rdPosTimer = setTimeout(saveRdPos, 1500);
}
function rdPagePara(page) {
  const arr = (rd.sent && rd.sent[page]) || [];
  const first = arr.find(x => x && x.pi != null && String(x.t || '').trim());
  return first ? Number(first.pi) : -1;
}
function saveRdPos() {
  if (!rd || !rd.cid || !rd.sent || !rd.sent.length) return;
  const para = rdPagePara(rd.page);
  try {
    localStorage.setItem('novel:pg:' + rd.cid, JSON.stringify({ page: rd.page, para: para, at: Date.now() }));
    if (rd.book && rd.book.id) localStorage.setItem('novel:pos:' + rd.book.id, JSON.stringify({ cid: rd.cid, para: para, at: Date.now() }));
  } catch (e) { }
  if (uTok() && rd.book && rd.book.id) {
    api('/api/progress', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ book: rd.book.id, chapter: rd.cid, pct: bmPct(), para: para < 0 ? 0 : para }) }).catch(() => { });
  }
}
function rdJumpPara(pi) {
  pi = Number(pi);
  if (!rd.sent || !rd.sent.length) return false;
  for (let p = 0; p < rd.sent.length; p++) {
    const hit = (rd.sent[p] || []).some(x => Number(x.pi) === pi && String(x.t || '').trim());
    if (hit) { rd.page = p; if (tts.playing) { tts.follow = false; setPlayUI(); } rdRenderPage(); saveRdPos(); return true; }
  }
  return false;
}
function openParaJump() {
  const list = (rd.paras || []);
  if (!list.length) { toast('本章没有可定位的段落'); return; }
  const m = openSheet('本章段落定位',
    '<div class="set-note">共 ' + list.length + ' 段，点任意一段直接跳过去</div>'
    + '<div class="jump-row"><span>跳到第</span><input class="set-in" id="pjNo" type="number" min="1" max="' + list.length + '" placeholder="1-' + list.length + '"><span>段</span>'
    + '<button class="btn" id="pjGo" style="flex:none;padding:0 14px">跳</button></div>'
    + '<div class="set-list" id="pjList" style="max-height:46vh;overflow:auto">'
    + list.map((t, i) => '<button class="set-row" data-pi2="' + i + '"><span>' + (i + 1) + '. ' + esc(t.slice(0, 36)) + (t.length > 36 ? '…' : '') + '</span></button>').join('')
    + '</div>');
  const go = pi => { closeSheet(); if (!rdJumpPara(pi)) toast('这一页没找到该段'); };
  m.querySelectorAll('[data-pi2]').forEach(b => b.onclick = () => go(Number(b.getAttribute('data-pi2'))));
  const goBtn = m.querySelector('#pjGo');
  if (goBtn) goBtn.onclick = () => go(Math.max(1, Number(m.querySelector('#pjNo').value || 1)) - 1);
}

function rdProgressText() {
  const mode = localStorage.getItem('novel:rdProg') || 'page';
  if (mode === 'percent') {
    const pct = rd.pages > 1 ? Math.round((rd.page + 1) / rd.pages * 100) : 100;
    return pct + '%';
  }
  return (rd.page + 1) + '/' + rd.pages + ' 页';
}
function rdRenderPage() {
  const body = document.getElementById('rdBody');
  if (!body) return;
  try {
    const wrap = document.getElementById('rdWrap');
    const a = getAnim();
    if (wrap) {
      wrap.classList.remove('pg-slide-go', 'pg-slide-back', 'pg-cover-go', 'pg-cover-back', 'pg-fade');
      if (a !== 'none') {
        const cls = a === 'fade' ? 'pg-fade' : ('pg-' + a + '-' + ((rd.dir || 1) < 0 ? 'back' : 'go'));
        void wrap.offsetWidth; wrap.classList.add(cls);
        setTimeout(() => wrap.classList.remove(cls), a === 'flip' ? 430 : 340);
      }
    }
  } catch (e) { }
  const items = rd.sent[rd.page] || [];
  let html = '', open = false, curPi = -1;
  const closePara = () => {
    if (!open) return;
    const n = (rd.pc && rd.pc[curPi]) || 0;
    if (n) html += `<button class="pa-cm has${n >= 5 ? " hot" : ""}" data-pi="${curPi}">💬${n}${n >= 5 ? "🔥" : ""}</button>`;
    html += '</p>';
    open = false;
  };
  items.forEach((s, i) => {
    if (!open || s.brk) { closePara(); curPi = (s.pi == null ? -1 : s.pi); html += '<p data-pi="' + curPi + '">'; open = true; }
    html += `<span class="rd-s" data-i="${i}">${esc(s.t)}</span>`;
  });
  closePara();
  body.innerHTML = html;
  if (rd.kw) {
    const re = new RegExp(escRe(rd.kw), 'g');
    body.innerHTML = body.innerHTML.replace(re, m => '<mark class="rd-hit">' + m + '</mark>');
    const hit = body.querySelector('mark.rd-hit');
    if (hit) setTimeout(() => { try { hit.scrollIntoView({ block: 'center' }); } catch (e) { } }, 60);
  }
  const info = document.getElementById('rdInfo');
  if (info) info.textContent = (rd.page + 1) + ' / ' + rd.pages;
  const pno = document.getElementById('rdPageNo');
  if (pno) pno.textContent = rdProgressText();
  try { scheduleRdPos(); } catch (e) { }
  const slider = document.getElementById('rdSlider');
  if (slider) { slider.max = String(Math.max(1, rd.pages - 1)); slider.value = String(rd.page); }
  const pc = document.getElementById('rdPrevCh'), nc = document.getElementById('rdNextCh');
  if (pc) pc.style.opacity = rd.prev ? '1' : '.35';
  if (nc) nc.style.opacity = rd.next ? '1' : '.35';
  syncReadPct();
  markNotes();
  body.querySelectorAll('p[data-pi]').forEach(p => {
    const pi = Number(p.getAttribute('data-pi'));
    const openIt = () => {
      const txt = (rd.paras && rd.paras[pi]) || p.textContent;
      openParaComments(rd.book.id, rd.cid, pi, txt);
    };
    let tm = 0;
    const begin = () => { clearTimeout(tm); tm = setTimeout(() => { tm = 0; try { if (window.AndroidTTS && AndroidTTS.haptic) AndroidTTS.haptic(); } catch (e) { } openIt(); }, 460); };
    const end = () => clearTimeout(tm);
    p.addEventListener('touchstart', begin, { passive: true });
    p.addEventListener('touchend', end);
    p.addEventListener('touchmove', end, { passive: true });
    p.addEventListener('mousedown', begin);
    p.addEventListener('mouseup', end);
    p.addEventListener('mouseleave', end);
    p.addEventListener('contextmenu', e => { e.preventDefault(); openIt(); });
  });
  body.querySelectorAll('.pa-cm').forEach(b => {
    b.onclick = e => {
      e.stopPropagation();
      const pi = Number(b.getAttribute('data-pi'));
      openParaComments(rd.book.id, rd.cid, pi, (rd.paras && rd.paras[pi]) || '');
    };
  });
  const ttsBtn = document.getElementById('rdTtsBtn');
  if (ttsBtn) ttsBtn.classList.toggle('on', !!tts.playing);
  if (tts.playing && tts.own && Number(tts.own.cid) === Number(rd.cid)) {
    const line = tts.own.lines && tts.own.lines[tts.own.idx];
    const arr = rd.sent[rd.page] || [];
    const pos = line ? arr.findIndex(x => Number(x.pi) === Number(line.pi) && String(x.t || '') === line.t) : -1;
    rdHighlight(pos);
  } else rdHighlight(-1);
  setPlayUI();
}

const escRe = t => String(t).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

function rdJumpPos(pos) {
  const arr = rd.offsets || [];
  let page = 0;
  for (let i = 0; i < arr.length; i++) if (arr[i] <= Number(pos || 0)) page = i;
  rd.page = Math.min(rd.pages - 1, Math.max(0, page));
  if (tts.playing) { tts.follow = false; setPlayUI(); }
  rdRenderPage();
}

function jumpToChapter(cid, pos, kw) {
  try { sessionStorage.setItem('novel:jump', JSON.stringify({ cid: Number(cid), pos: Number(pos || 0), kw: kw || '' })); } catch (e) { }
  if (Number(cid) === Number(rd.cid)) { rdJumpPos(pos); rd.kw = kw || ''; rdRenderPage(); return; }
  goRead(cid);
}

let pctTimer = 0;
function syncReadPct() {
  if (!rd.book || !rd.pages) return;
  const now = Date.now();
  if (window.__pctAt && now - window.__pctAt < 5000) return;   // 5 秒最多同步一次
  window.__pctAt = now;
  const pct = Math.round((rd.page + 1) / rd.pages * 100);
  pushState(rd.book.id, { last_pct: pct, last_ch: Number(rd.cid || 0) });
}

function rdGoForward() {
  if (rd.page < rd.pages - 1) {
    rd.page++;
    if (tts.playing) tts.follow = false;
    rdRenderPage();
    return;
  }
  if (rd.next) { rdNavLock = true; goRead(rd.next); return; }
  toast('已是最后一章');
}
function rdGoBack() {
  if (rd.page > 0) {
    rd.page--;
    if (tts.playing) tts.follow = false;
    rdRenderPage();
    return;
  }
  if (rd.prev) { rdPendingLast = true; rdNavLock = true; goRead(rd.prev); return; }
  toast('已是第一章');
}
function rdTurn(delta) {
  // 连点保护：上一页/下一页翻页、跨章加载期间不重复处理
  if (rdNavLock) return;
  rd.dir = delta > 0 ? 1 : -1;
  if (delta > 0) {
    if (rd.page >= rd.pages - 1 && !rd.next) { toast('已是最后一章'); return; }
    if (!rdNavLock) rdGoForward();
  } else {
    if (rd.page <= 0 && !rd.prev) { toast('已是第一章'); return; }
    if (!rdNavLock) rdGoBack();
  }
}

function openChapterImages() {
  const list = (rd && rd.imgs) || [];
  if (!list.length) { toast('本章没有插图'); return; }
  const m = openSheet('本章插图',
    '<div class="set-note">共 ' + list.length + ' 张。点图片可放大查看，长按可保存。</div>'
    + '<div class="rd-imglist">' + list.map((u, i) => '<a class="rd-imgitem" href="' + esc(u) + '" target="_blank" rel="noopener"><img src="' + esc(u) + '" loading="lazy" alt="插图 ' + (i + 1) + '"></a>').join('') + '</div>');
  m.querySelectorAll('.rd-imgitem img').forEach(img => img.onclick = e => { e.preventDefault(); openImageViewer(img.src); });
}
function openImageViewer(url) {
  closeSheet();
  const m = document.createElement('div');
  m.id = 'setMask';
  m.className = 'set-mask rdimg-mask';
  m.innerHTML = '<div class="rdimg-view"><button class="rdimg-x">✕</button><img src="' + esc(url) + '" alt="插图"></div>';
  document.body.appendChild(m);
  m.onclick = e => { if (e.target === m || e.target.classList.contains('rdimg-x')) closeSheet(); };
}
function rdBind() {
  const wrap = document.getElementById('rdWrap');
  if (!wrap) return;
  const prevCh = document.getElementById('rdPrevCh'), nextCh = document.getElementById('rdNextCh');
  if (prevCh) prevCh.onclick = () => { if (rdNavLock) return; if (rd.prev) { rdPendingLast = true; rdNavLock = true; goRead(rd.prev); } else toast('已是第一章'); };
  if (nextCh) nextCh.onclick = () => { if (rdNavLock) return; if (rd.next) { rdNavLock = true; goRead(rd.next); } else toast('已是最后一章'); };
  const ttsBtn = document.getElementById('rdTtsBtn');
  if (ttsBtn) ttsBtn.onclick = () => { if (tts.playing) stopTts(); else listenFromHere(); };
  const slider = document.getElementById('rdSlider');
  if (slider) slider.oninput = () => { rd.page = Math.min(rd.pages - 1, Math.max(0, Number(slider.value) || 0)); if (tts.playing) tts.follow = false; rdRenderPage(); };
  const shelfBtn = document.getElementById('rdShelfBtn');
  if (shelfBtn) shelfBtn.onclick = () => { if (OFFLINE) return toast('离线模式不能加书架'); toggleReaderShelf(); };
  const dlBtn = document.getElementById('rdDlBtn');
  if (dlBtn) dlBtn.onclick = () => { if (OFFLINE) return toast('这本书已经在离线书库里'); downloadBook(rd.book.id); };
  if (rd.book) syncDlBtn(rd.book.id);
  const searchBtn = document.getElementById('rdSearchBtn');
  if (searchBtn) searchBtn.onclick = () => { if (OFFLINE) return toast('离线模式不能搜索正文'); openBookSearch(rd.book.id); };
  const imgsBtn = document.getElementById('rdImgsBtn');
  if (imgsBtn) imgsBtn.onclick = openChapterImages;
  const moreBtn = document.getElementById('rdMoreBtn');
  if (moreBtn) moreBtn.onclick = () => openBookMore();
  syncReaderShelf();
  const fromHere = document.getElementById('rdFromHere');
  if (fromHere) fromHere.onclick = listenFromHere;

  const toggleFloat = () => {
    const page = document.querySelector('.reader2');
    const box = document.getElementById('rdFloat');
    const on = page ? page.classList.toggle('imm') : false;
    if (box) box.style.display = on ? 'flex' : 'none';
    setPlayUI();
    // 切换沉浸/工具栏后可用高度变了，按新高度重排当前页，避免底部留一大片空白
    requestAnimationFrame(() => { try { rdLayout(true); } catch (e) { } });
  };

  let sx = 0, sy = 0, st = 0, moved = false, lastTap = 0, tapEl = null, pullHint = null, pullDone = false, edgeStart = false;
  const TAP_MS = 260, TAP_PX = 10, PULL_PX = 90;
  const barHidden = () => { const pg = document.querySelector('.reader2'); return !!(pg && pg.classList.contains('imm')); };
  const pullTip = txt => {
    if (!pullHint) {
      pullHint = document.createElement('div');
      pullHint.style.cssText = 'position:fixed;top:14px;left:50%;transform:translateX(-50%);z-index:60;padding:6px 14px;border-radius:16px;background:rgba(0,0,0,.62);color:#fff;font-size:13px;pointer-events:none;opacity:0;transition:opacity .15s';
      document.body.appendChild(pullHint);
    }
    pullHint.textContent = txt;
    pullHint.style.opacity = txt ? '1' : '0';
  };
  const tapAt = (clientX, clientY) => {
    const r = wrap.getBoundingClientRect();
    const w = wrap.clientWidth || r.width;
    const h = wrap.clientHeight || r.height;
    const x = clientX - r.left, y = clientY - r.top;
    // 顶部一条区域只唤出/收起顶栏，避免想点返回时误翻上一页
    if (y < h * 0.12) { toggleFloat(); return; }
    // 只有正文区域的正中间才唤出/收起底栏菜单；左右两侧一律翻页
    if (x > w * 0.28 && x < w * 0.72 && y > h * 0.16 && y < h * 0.84) { toggleFloat(); return; }
    if (rdFlag('novel:singleHand', true)) { rdTurn(1); return; }
    if (x <= w * 0.28) rdTurn(-1);
    else if (x >= w * 0.72) rdTurn(1);
  };
  wrap.addEventListener('touchstart', e => {
    const t = e.touches[0]; sx = t.clientX; sy = t.clientY; st = Date.now(); moved = false; pullDone = false;
    edgeStart = !!(rdFlag('novel:sideExit', true) && sx <= 26);
    tapEl = e.target && e.target.closest ? e.target.closest('.pa-cm') : null;
    pullTip('');
  }, { passive: true });
  wrap.addEventListener('touchmove', e => {
    const t = e.touches[0];
    if (Math.abs(t.clientX - sx) > TAP_PX || Math.abs(t.clientY - sy) > TAP_PX) moved = true;
    const dy = t.clientY - sy;
    if (rdFlag('novel:pullBm', true) && dy > 36 && Math.abs(t.clientX - sx) < 40) {
      pullTip(dy >= PULL_PX ? '松开' + (bmHas() ? '取消' : '添加') + '书签' : '下拉添加书签');
      if (dy >= PULL_PX && !pullDone) { pullDone = true; toggleBookmark(); }
    } else if (pullHint) pullTip('');
  }, { passive: true });
  wrap.addEventListener('touchend', e => {
    const t = e.changedTouches[0], dx = t.clientX - sx, dy = t.clientY - sy;
    pullTip('');
    if (edgeStart && dx > 76 && Math.abs(dx) > Math.abs(dy) * 1.2) { rdBack(); return; }
    if (!rdFlag('novel:pullBm', true)) { edgeStart = false; }
    // 下拉手势：加/取消书签，不翻页（move 阶段已触发过就不再重复）
    if (rdFlag('novel:pullBm', true) && (dy >= PULL_PX || pullDone) && Math.abs(dx) < 60) { if (!pullDone) { pullDone = true; toggleBookmark(); } return; }
    edgeStart = false;
    if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(dy) * 1.4) { rdTurn(dx < 0 ? 1 : -1); return; }
    if (moved || Date.now() - st > TAP_MS || Math.abs(dx) >= TAP_PX || Math.abs(dy) >= TAP_PX) return;
    lastTap = Date.now();
    // 点中段评气泡：只开段评，绝不翻页
    if (tapEl) { const el = tapEl; tapEl = null; el.click(); return; }
    tapAt(t.clientX, t.clientY);          // 只有“短按且没位移”才算点击
  }, { passive: true });
  wrap.onclick = e => {
    if (e.detail === 0) return;
    if (Date.now() - lastTap < 400) return;   // 触摸刚处理过，忽略合成 click，避免切两次
    tapAt(e.clientX, e.clientY);
  };
  let tm = 0;
  window.onresize = () => { clearTimeout(tm); tm = setTimeout(() => rdLayout(true), 250); };
}

// ---------- 阅读页书签（下拉手势添加/取消，本地与服务端 state 双写） ----------
function bmBookId() { return (rd.book && rd.book.id) || rd.bookId || 0; }
function bmKey(bid) { return 'novel:bm:' + (bid || bmBookId()); }
function bmList(bid) { try { return JSON.parse(localStorage.getItem(bmKey(bid)) || '[]') || []; } catch (e) { return []; } }
function bmHas(cid) {
  cid = cid || rd.cid || rd.chapterId || 0;
  return bmList().some(x => Number(x.cid) === Number(cid));
}
function bmPct() {
  const p = rd.pages > 1 ? rd.page / (rd.pages - 1) : 1;
  return Math.max(1, Math.min(100, Math.round(p * 100)));
}
async function bmCloudPut(bm) {
  if (!uTok() || !bm) return;
  try {
    await api('/api/bookmarks', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ book: bmBookId(), cid: bm.cid, title: bm.title, pct: bm.pct, pos: bm.pos }) });
  } catch (e) { }
}
async function bmCloudDel(cid) {
  if (!uTok()) return;
  try { await api('/api/bookmarks?book=' + bmBookId() + '&cid=' + cid, { method: 'DELETE' }); } catch (e) { }
}
function bmStore(list, bid) {
  try { localStorage.setItem(bmKey(bid || bmBookId()), JSON.stringify((list || []).slice(0, 50))); } catch (e) { }
}
async function toggleBookmark() {
  const cid = rd.cid || rd.chapterId; if (!cid) return;
  const bid = bmBookId(); if (!bid) return;
  let list = bmList(bid).slice();
  const i = list.findIndex(x => Number(x.cid) === Number(cid));
  const pos = (rd.offsets && rd.offsets[rd.page]) || 0;
  if (i >= 0) {
    list.splice(i, 1);
    toast('已取消书签');
    bmCloudDel(cid);
    try { await pushState(bid, { mark_delete: Number(cid) }); } catch (e) { }
  } else {
    const bm = { cid: Number(cid), title: rd.ctitle || rd.title || '', pct: bmPct(), pos: pos, t: Date.now() };
    list.unshift(bm);
    toast('已添加书签 · 第' + ((rd.page || 0) + 1) + '页');
    bmCloudPut(bm);
    try { await pushState(bid, { bookmark: bm }); } catch (e) { }
  }
  bmStore(list);
}
function bmSync(bid) {
  loadState(bid).then(st => {
    const list = (st && st.bookmarks) || [];
    if (list.length) { try { localStorage.setItem(bmKey(bid), JSON.stringify(list)); } catch (e) { } }
  }).catch(() => { });
  if (uTok()) {
    api('/api/bookmarks?book=' + bid).then(d => {
      const remote = (d && d.items) || [];
      if (!remote.length) return;
      const merged = bmList(bid).slice();
      remote.forEach(x => {
        const i = merged.findIndex(y => Number(y.cid) === Number(x.cid));
        const it = { cid: Number(x.cid), title: x.title || '', pct: x.pct || 0, pos: x.pos || 0, t: Date.parse(String(x.t || '').replace(' ', 'T')) || 0 };
        if (i >= 0) merged[i] = it; else merged.push(it);
      });
      merged.sort((a, b) => (b.t || 0) - (a.t || 0));
      bmStore(merged, bid);
    }).catch(() => { });
  }
}
function showReaderTips() {
  const old = document.getElementById('rdTipBar');
  if (old) old.remove();
  const el = document.createElement('div');
  el.id = 'rdTipBar';
  el.className = 'rd-tipbar';
  el.innerHTML = '点正文中间收起工具栏 · 点左右翻页 · 下拉加书签 · 长按段落看段评';
  document.body.appendChild(el);
  setTimeout(() => { if (el.parentNode) el.remove(); }, 3000);
  el.onclick = () => el.remove();
}

function openJump(cid, bookId) {
  const m = openSheet('跳转到',
    '<div class="jump-row"><span>本页</span><b>' + ((rd.page || 0) + 1) + ' / ' + rd.pages + '</b></div>'
    + '<div class="jump-row"><input id="jumpPct" type="range" min="1" max="100" value="' + bmPct() + '" style="flex:1">'
    + '<b id="jumpPctVal">' + bmPct() + '%</b></div>'
    + '<div class="set-note" style="margin:-4px 0 8px">拖动时只改数字，松手后跳转</div>'
    + '<div class="jump-row"><span>跳到页码</span><input class="set-in" id="jumpPage" type="number" min="1" max="' + rd.pages + '" placeholder="1-' + rd.pages + '"></div>'
    + '<div class="set-list" style="margin-top:10px">'
    + '<button class="set-row" id="jumpPrevCh"><span>上一章</span><i class="val">›</i></button>'
    + '<button class="set-row" id="jumpNextCh"><span>下一章</span><i class="val">›</i></button>'
    + '<button class="set-row" id="jumpPara"><span>本章段落定位</span><i class="val">跳到第几段 ›</i></button>'
    + '<button class="set-row" id="jumpToc"><span>目录</span><i class="val">›</i></button>'
    + '</div>');

  const pct = m.querySelector('#jumpPct');
  const pctVal = m.querySelector('#jumpPctVal');
  const go = p => { rd.page = Math.max(0, Math.min(rd.pages - 1, Number(p) || 0)); rdRenderPage(); closeSheet(); };
  let jumpTo = 0;
  const pjRow = m.querySelector('#jumpPara');
  if (pjRow) pjRow.onclick = () => { closeSheet(); setTimeout(openParaJump, 120); };
  pct.oninput = () => {
    const v = Number(pct.value) || 1; pctVal.textContent = v + '%';
    jumpTo = Math.max(0, Math.min(rd.pages - 1, Math.round((v / 100) * (rd.pages - 1))));
  };
  pct.onchange = () => { rd.page = jumpTo; rdRenderPage(); closeSheet(); };
  m.querySelector('#jumpPage').onkeydown = e => { if (e.key === 'Enter') go(Number(e.target.value) - 1); };
  m.querySelector('#jumpPage').onblur = () => { if (m.querySelector('#jumpPage').value) go(Number(m.querySelector('#jumpPage').value) - 1); };
  m.querySelector('#jumpPrevCh').onclick = () => { closeSheet(); if (rd.prev) { stopTts(); rdPendingLast = true; goRead(rd.prev); } else toast('已是第一章'); };
  m.querySelector('#jumpNextCh').onclick = () => { closeSheet(); if (rd.next) { stopTts(); goRead(rd.next); } else toast('已是最后一章'); };
  m.querySelector('#jumpToc').onclick = () => { closeSheet(); openTocSheet(bookId, cid); };
}

function rdNowText() {
  const d = new Date();
  return ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2);
}
function paintRdNow() {
  const el = document.getElementById('rdClockTime');
  if (el) el.textContent = rdNowText();
}
function startRdNow() {
  clearInterval(rdNowTimer);
  paintRdNow();
  rdNowTimer = setInterval(paintRdNow, 30000);
}
function stopRdNow() { clearInterval(rdNowTimer); rdNowTimer = 0; }
function startReadClock(bookId) {
  stopReadClock();
  startRdNow();
  rdClock = { book: bookId, sec: 0, t: Date.now() };
  rdClock.timer = setInterval(() => {
    const now = Date.now();
    const add = Math.min(60, Math.round((now - rdClock.t) / 1000));
    rdClock.t += add * 1000;
    rdClock.sec += add;
    if (rdClock.sec >= 30) { flushReadClock(); }
  }, 30000);
}

function flushReadClock() {
  if (!rdClock || !rdClock.sec) return;
  const sec = rdClock.sec; rdClock.sec = 0;
  try { api('/api/readtime', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ book: rdClock.book, seconds: sec }) }).catch(() => { }); } catch (e) { }
}

function stopReadClock() {
  stopRdNow();
  if (!rdClock) return;
  clearInterval(rdClock.timer);
  flushReadClock();
  rdClock = null;
}

async function startBattery() {
  try { if (window.AndroidTTS && window.AndroidTTS.warmup) window.AndroidTTS.warmup(); } catch (e) { }
  const el = document.getElementById('rdBatt');
  if (!el) return;
  const paint = v => {
    const e2 = document.getElementById('rdBatt');
    if (!e2) return;
    if (v === null || v === undefined || v < 0) { e2.innerHTML = ''; return; }
    const p = Math.max(0, Math.min(100, Number(v)));
    e2.innerHTML = '<i class="bi"><b style="width:' + p + '%"></b></i><em>' + p + '%</em>';
    e2.classList.toggle('low', p <= 20);
  };
  if (window.battTimer) clearInterval(window.battTimer);
  if (window.AndroidTTS && window.AndroidTTS.battery) {
    try { paint(window.AndroidTTS.battery()); } catch (e) { }
    window.battTimer = setInterval(() => { try { paint(window.AndroidTTS.battery()); } catch (e) { } }, 15000);
    return;
  }
  if (navigator.getBattery) {
    try {
      const b = await navigator.getBattery();
      paint(Math.round(b.level * 100));
      const upd = () => paint(Math.round(b.level * 100));
      b.addEventListener('levelchange', upd);
      b.addEventListener('chargingchange', upd);
      window.battTimer = setInterval(upd, 15000);
      return;
    } catch (e) { }
  }
  const e3 = document.getElementById('rdBatt');
  if (e3) e3.innerHTML = '';
}

function parseChapterImages(text) {
  const out = [];
  const push = u => {
    u = String(u || '').trim();
    if (!u) return;
    if (!/^https?:\/\//i.test(u) && !u.startsWith('/uploads/') && !u.startsWith('uploads/')) return;
    if (!out.includes(u)) out.push(u);
  };
  String(text || '').replace(/!\[[^\]]*\]\(([^)\s]+)[^)]*\)/g, (m, u) => { push(u); return ''; });
  String(text || '').replace(/<img\b[^>]*\bsrc=["']([^"']+)["'][^>]*>/gi, (m, u) => { push(u); return ''; });
  return out;
}
async function renderRead(cid) {
  const seq = ++rdRenderSeq;
  if (!tts.playing) stopTts();     // 听书中途手动翻章：朗读继续按它自己的章节走
  headerBack('阅读');
  header.style.display = 'none';
  document.body.classList.add('reading');
  applyReaderLook();
  window.scrollTo(0, 0);
  let d;
  try {
    const pre = window.__chPre || {};
    if (pre[cid]) { d = pre[cid]; delete pre[cid]; }
    else d = await api('/api/chapters/' + cid);
  } catch (e) {
    if (seq !== rdRenderSeq) return;
    d = await offlineChapter(cid);
    if (seq !== rdRenderSeq) return;
    if (!d) {
      rdNavLock = false;
      toast(navigator.onLine === false ? '网络不可用，且这本书还没有离线缓存' : '章节加载失败，请稍后重试');
      return;
    }
  }
  if (seq !== rdRenderSeq) return;
  const ch = d.chapter, b = d.book || {};
  track('read', ch.book_id, ch.id);
  setProgress(ch.book_id, ch.id);
  pushHistory(b, ch.title, ch.id);
  if (uTok()) { api('/api/progress', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ book: ch.book_id, chapter: ch.id, pct: 0 }) }).catch(() => { }); }
  pushState(ch.book_id, { last_ch: ch.id });
  const rawContent = hantOn() ? toHant(ch.content || '') : (ch.content || '');
  const chapterImgs = parseChapterImages(rawContent);
  const textContent = rawContent
    .replace(/!\[[^\]]*\]\(([^)\s]+)[^)]*\)/g, '')
    .replace(/<img\b[^>]*>/gi, '');
  rd = {
    prev: d.prev_id || 0, next: d.next_id || 0, page: 0, pages: 1, sent: [], bookId: ch.book_id,
    imgs: chapterImgs,
    paras: textContent.split(/\n+/).map(s => s.trim()).filter(Boolean)
  };
  rd.book = { id: ch.book_id, title: b.title || '', author: b.author || '', cover: b.cover || '' };
  rd.cid = ch.id; rd.ctitle = ch.title || '';
  if (!tts.playing) { tts.page = 0; tts.idx = 0; tts.follow = true; }
  // 预取上一章/下一章，翻到章末时不再等网络，翻页更连贯
  window.__chPre = window.__chPre || {};
  [d.prev_id, d.next_id].forEach(id => {
    if (id && !window.__chPre[id]) {
      api('/api/chapters/' + id).then(x => { if (x && x.chapter) window.__chPre[id] = x; }).catch(() => { });
    }
  });
  view.innerHTML = `
    <div class="reader2">
      <div class="rd-top" id="rdTop">
        <button class="rd-tb rd-back" onclick="rdBack()" aria-label="返回">‹</button>
        <button class="rd-tb rd-shelf" id="rdShelfBtn">加入书架</button>
        <button class="rd-tb" id="rdDlBtn" data-dl-book="${ch.book_id}" aria-label="下载">${dlRingHTML('')}</button>
        <span class="rd-sp"></span>
        <button class="rd-tb" id="rdSearchBtn" aria-label="全书搜索">🔍</button>
        ${(rd.imgs && rd.imgs.length && rdFlag('novel:rdImgs', true)) ? '<button class="rd-tb" id="rdImgsBtn" aria-label="本章插图">🖼</button>' : ''}
        <button class="rd-tb" id="rdMoreBtn" aria-label="更多">⋮</button>
      </div>
      <h2 id="rdTitleBtn" class="rd-title" title="点击跳转">${esc(hantOn() ? toHant(ch.title) : ch.title)}<span class="rd-jump-ic">↕</span></h2>
      <div class="meta">${esc(b.title || '')}${b.author ? ' · ' + esc(b.author) : ''}</div>
      <div class="rd-wrap" id="rdWrap">
        <div class="rd-body" id="rdBody" style="font-size:${getFont()}px"></div>
      </div>
      <div class="rd-bottom" id="rdBottom">
        <div class="rd-chap">
          <button class="rd-ch" id="rdPrevCh">上一章</button>
          <input class="rd-slider" id="rdSlider" type="range" min="0" max="0" value="0" step="1">
          <button class="rd-ch" id="rdNextCh">下一章</button>
        </div>
        <div class="rd-acts">
          <button id="rdTocBtn"><i>☰</i><span>目录</span></button>
          <button onclick="toggleNight()"><i>${rdDarkNow() ? '☀' : '☾'}</i><span>${rdDarkNow() ? '白天' : '夜间'}</span></button>
          <button onclick="openReadPanel()"><i>⚙</i><span>设置</span></button>
          <button id="rdVoiceBtn"><i>🎙</i><span>语音</span></button>
          <button id="rdTtsBtn"><i>▶</i><span>听书</span></button>
        </div>
      </div>
      <div class="rd-live" id="rdLive">
        <span id="rdLiveTxt">听书暂停跟随</span>
        <button id="rdLiveHere">从本页听</button>
        <button id="rdLiveBack">回到听书处</button>
      </div>
      <div class="rd-status"><span id="rdPageNo" class="pg">1/1 页</span><span id="rdClockTime" class="cl"></span><span id="rdBatt" class="bt"><i class="bi"><b></b></i><em>--</em></span></div>
    </div>`;
  rd.pc = {};
  api('/api/comments/counts?book=' + ch.book_id + '&chapter=' + ch.id).then(d => {
    (d.items || []).forEach(x => { rd.pc[Number(x.para) - 1] = Number(x.n); });
    if (typeof rdRenderPage === 'function') rdRenderPage();
  }).catch(() => { });
  applyReaderChrome();
  const pg0 = document.querySelector('.reader2');
  if (pg0) pg0.setAttribute('data-bar', '0');
  rdLayout(false);
  rdBind();
  rdNavLock = false;
  if (!localStorage.getItem('novel:tipsShown')) {
    localStorage.setItem('novel:tipsShown', '1');
    setTimeout(() => showReaderTips(), 500);
  }
  // 首屏是空内容时量不到真实高度，稍微再排一次版，避免一页只显示两三行
  requestAnimationFrame(() => setTimeout(() => { try { rdLayout(true); } catch (e) { } }, 60));
  const rdLiveHere = document.getElementById('rdLiveHere');
  if (rdLiveHere) rdLiveHere.onclick = () => listenFromHere();
  const rdLiveBack = document.getElementById('rdLiveBack');
  if (rdLiveBack) rdLiveBack.onclick = () => {
    if (!tts.playing || !tts.own) return;
    if (Number(tts.own.cid) !== Number(rd.cid)) {
      const line = tts.own.lines && tts.own.lines[tts.own.idx];
      goRead(tts.own.cid, false, (line && Number.isFinite(Number(line.pg))) ? Number(line.pg) : -1);
      return;
    }
    const p = (typeof ttsOwnLinePage === 'function') ? ttsOwnLinePage() : -1;
    tts.follow = true;
    if (p >= 0) { rd.page = p; rdRenderPage(); }
    setPlayUI();
  };
  const fsUp = document.getElementById('rdFsUp'), fsDown = document.getElementById('rdFsDown');
  if (fsUp) fsUp.onclick = () => setFont(getFont() + 1);
  if (fsDown) fsDown.onclick = () => setFont(getFont() - 1);
  const rdToc = document.getElementById('rdTocBtn');
  if (rdToc) rdToc.onclick = () => openTocSheet(ch.book_id, ch.id);
  const rdVoice = document.getElementById('rdVoiceBtn');
  if (rdVoice) rdVoice.onclick = () => openVoiceSheet();
  // 回到本章上次读到的位置（本地优先，登录时用服务端段落兜底）
  try {
    const pg = JSON.parse(localStorage.getItem('novel:pg:' + ch.id) || 'null');
    const pos = JSON.parse(localStorage.getItem('novel:pos:' + ch.book_id) || 'null');
    if (pg && Number(pg.page) >= 0) { rdPendingPage = Number(pg.page); }
    else if (pos && Number(pos.cid) === Number(ch.id) && Number(pos.para) >= 0) { rdPendingPara = Number(pos.para); }
  } catch (e) { }
  let ttsJump = null;
  try { ttsJump = JSON.parse(sessionStorage.getItem('novel:ttsJumpPage') || 'null'); } catch (e) { ttsJump = null; }
  if (ttsJump && Number(ttsJump.cid) === Number(ch.id) && Number(ttsJump.page) >= 0) {
    sessionStorage.removeItem('novel:ttsJumpPage');
    const jumpPage = Number(ttsJump.page);
    rdPendingPage = jumpPage;
    tts.follow = true;
    setTimeout(() => { try { rd.page = Math.min(jumpPage, Math.max(0, rd.pages - 1)); rdRenderPage(); } catch (e) { } }, 90);
  }
  prefetchChapter(rd.next);
  loadNotes(ch.book_id, ch.id);
  startReadClock(ch.book_id);
  ttsWarmup();
  startBattery();
  let jump = null;
  try { jump = JSON.parse(sessionStorage.getItem('novel:jump') || 'null'); } catch (e) { jump = null; }
  if (jump && Number(jump.cid) === Number(ch.id)) {
    sessionStorage.removeItem('novel:jump');
    rd.kw = jump.kw || '';
    if (jump.pos) rdJumpPos(jump.pos);
    else { rdRenderPage(); }
  }
  let jp = null;
  try { jp = JSON.parse(sessionStorage.getItem('novel:jumpPara') || 'null'); } catch (e) { jp = null; }
  if (jp && Number(jp.cid) === Number(ch.id)) {
    sessionStorage.removeItem('novel:jumpPara');
    setTimeout(() => { if (!rdJumpPara(jp.pi)) toast('没找到这一段，已从本章开头显示'); }, 200);
  }
  api('/api/books/' + ch.book_id).then(bd => {
    const bk = bd.book || {};
    rd.book.cover = bk.cover || rd.book.cover || '';
    rd.book.author = rd.book.author || bk.author || '';
    rd.chapterCount = bk.chapter_count || 0;
    rd.bookStatus = bk.status || '连载';
    const titleBtn = document.getElementById('rdTitleBtn');
  if (titleBtn) titleBtn.onclick = () => openJump(ch.id, ch.book_id);
  syncReaderShelf();
  bmSync(ch.book_id);
  }).catch(() => { });
  if (rdAutoPlayNext) { rdAutoPlayNext = false; setTimeout(() => startTts(0), 350); }
}

// ---------- 阅读页工具：书架 / 下载 / 全书搜索 / 更多 ----------
function syncReaderShelf() {
  const el = document.getElementById('rdShelfBtn');
  if (!el || !rd.book) return;
  el.textContent = inShelf(rd.book.id) ? '已在书架' : '加入书架';
}
function toggleReaderShelf() {
  if (!rd.book) return;
  const id = rd.book.id;
  if (inShelf(id)) { removeShelf(id); toast('已移出书架'); }
  else {
    addShelf({ id: Number(id), title: rd.book.title || '', author: rd.book.author || '佚名', cover: rd.book.cover || '',
      chapter_count: Number(rd.chapterCount || 0), status: rd.bookStatus || '连载' });
    toast('已加入书架');
  }
  syncReaderShelf();
}

const IDB_NAME = 'novelbox', IDB_STORE = 'books';
function idbOpen() {
  return new Promise((res, rej) => {
    const r = indexedDB.open(IDB_NAME, 1);
    r.onupgradeneeded = () => { const d = r.result; if (!d.objectStoreNames.contains(IDB_STORE)) d.createObjectStore(IDB_STORE); };
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
}
async function idbPut(k, v) {
  const d = await idbOpen();
  return new Promise((res, rej) => {
    const t = d.transaction(IDB_STORE, 'readwrite');
    t.objectStore(IDB_STORE).put(v, k);
    t.oncomplete = () => res(true);
    t.onerror = () => rej(t.error);
  });
}
async function idbGet(k) {
  const d = await idbOpen();
  return new Promise((res, rej) => {
    const t = d.transaction(IDB_STORE, 'readonly');
    const q = t.objectStore(IDB_STORE).get(k);
    q.onsuccess = () => res(q.result || null);
    q.onerror = () => rej(q.error);
  });
}
async function idbKeys() {
  const d = await idbOpen();
  return new Promise((res, rej) => {
    const t = d.transaction(IDB_STORE, 'readonly');
    const q = t.objectStore(IDB_STORE).getAllKeys();
    q.onsuccess = () => res(q.result || []);
    q.onerror = () => rej(q.error);
  });
}
async function idbDel(k) {
  const d = await idbOpen();
  return new Promise((res, rej) => {
    const t = d.transaction(IDB_STORE, 'readwrite');
    t.objectStore(IDB_STORE).delete(k);
    t.oncomplete = () => res(true);
    t.onerror = () => rej(t.error);
  });
}

async function offlineChapter(cid) {
  try {
    const rec = await idbGet('ch:' + Number(cid));
    if (rec) {
      const meta = await idbGet('book:' + Number(rec.bookId));
      const ids = (meta && meta.ids) || [];
      const idx = ids.indexOf(Number(cid));
      return {
        chapter: { id: rec.id, idx: rec.idx, title: rec.title, content: rec.content, book_id: rec.bookId },
        book: { id: rec.bookId, title: (meta && meta.title) || '', author: (meta && meta.author) || '' },
        prev_id: idx > 0 ? ids[idx - 1] : null,
        next_id: idx >= 0 && idx < ids.length - 1 ? ids[idx + 1] : null
      };
    }
  } catch (e) { }
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (!k || k.indexOf('novel:dl:') !== 0) continue;
      let d;
      try { d = JSON.parse(localStorage.getItem(k) || '{}'); } catch (e) { continue; }
      const chs = d.chapters || [];
      const idx = chs.findIndex(x => Number(x.id) === Number(cid));
      if (idx < 0) continue;
      const ch = chs[idx];
      return {
        chapter: { id: ch.id, idx: idx, title: ch.title, content: ch.content, book_id: d.bookId },
        book: { id: d.bookId, title: d.title || '', author: d.author || '' },
        prev_id: idx > 0 ? chs[idx - 1].id : null,
        next_id: idx < chs.length - 1 ? chs[idx + 1].id : null
      };
    }
  } catch (e) { }
  return null;
}

let dlState = {};
let dlTasks = {};
let dlEditing = false;
const DL_CIRC = 100.53;

function dlRingHTML(cls) {
  return '<span class="dl-ring ' + (cls || '') + '"><svg viewBox="0 0 36 36" aria-hidden="true">'
    + '<circle class="dl-bg" cx="18" cy="18" r="16"></circle>'
    + '<circle class="dl-fg" cx="18" cy="18" r="16" style="stroke-dasharray:' + DL_CIRC + ';stroke-dashoffset:' + DL_CIRC + '"></circle>'
    + '</svg><b class="dl-arrow">⤓</b></span>';
}

function isDownloaded(bookId) {
  const id = Number(bookId);
  if (dlMeta(id)) return true;
  try { if (offStore.ok() && offStore.has(id)) return true; } catch (e) { }
  return false;
}

function syncDlBtn(bookId) {
  const id = Number(bookId);
  const task = dlTasks[id];
  const done = task ? task.status === 'done' : isDownloaded(id);
  const pct = task ? (task.status === 'done' ? 100 : task.pct) : (done ? 100 : 0);
  document.querySelectorAll('[data-dl-book="' + id + '"]').forEach(el => {
    const fg = el.querySelector('.dl-fg');
    if (fg) fg.style.strokeDashoffset = String(DL_CIRC * (1 - Math.max(0, Math.min(100, pct)) / 100));
    el.classList.toggle('dl-done', done);
    el.classList.toggle('dl-busy', !!(task && task.status === 'downloading'));
    const arrow = el.querySelector('.dl-arrow');
    if (arrow) arrow.textContent = done ? '✓' : (task && task.status === 'downloading' ? Math.round(pct) + '' : '⤓');
    const label = el.querySelector('.dl-label');
    if (label) label.textContent = done ? '已下载' : (task && task.status === 'downloading' ? '下载中 ' + Math.round(pct) + '%' : '下载全本');
  });
}

function dlTaskStart(bookId, title, total) {
  const id = Number(bookId);
  dlTasks[id] = { bookId: id, title: title || '', total: total || 0, done: 0, pct: 1, status: 'downloading', ts: Date.now() };
  syncDlBtn(id);
  if (location.hash.indexOf('#/downloads') === 0) renderDownloads();
}

function dlTaskProgress(bookId, done, total) {
  const t = dlTasks[Number(bookId)];
  if (!t) return;
  t.done = done; t.total = total || t.total;
  t.pct = t.total ? Math.max(1, Math.min(99, Math.round(done / t.total * 100))) : 1;
  syncDlBtn(bookId);
  const row = document.getElementById('dlp-' + Number(bookId));
  if (row) {
    const fg = row.querySelector('.dl-fg');
    if (fg) fg.style.strokeDashoffset = String(DL_CIRC * (1 - t.pct / 100));
    const p = row.querySelector('.dlp-pct');
    if (p) p.textContent = t.pct + '%';
    const n = row.querySelector('.dlp-n');
    if (n) n.textContent = t.done + ' / ' + t.total + ' 章';
  }
}

function dlTaskDone(bookId) {
  const id = Number(bookId);
  const t = dlTasks[id];
  if (t) t.status = 'done'; t.pct = 100;
  syncDlBtn(id);
  setTimeout(() => {
    if (dlTasks[id] && dlTasks[id].status === 'done') delete dlTasks[id];
    syncDlBtn(id);
  }, 6000);
}

async function downloadBook(bookId, btnId) {
  if (!bookId) return;
  bookId = Number(bookId);
  if (dlTasks[bookId] && dlTasks[bookId].status === 'downloading') return toast('正在下载…');
  if (isDownloaded(bookId)) { go('#/downloads'); return; }
  dlTaskStart(bookId, '', 0);
  try {
    const d = await api('/api/books/' + bookId + '/full');
    const chs = (d.chapters || []).map((x, i) => ({ id: x.id, idx: x.idx || i + 1, title: x.title, content: x.content }));
    const total = chs.length;
    const title = (d.book && d.book.title) || '';
    const author = (d.book && d.book.author) || '佚名';
    const cover = (d.book && d.book.cover) || '';
    dlTasks[bookId].title = title;
    dlTasks[bookId].total = total;
    dlTaskProgress(bookId, 1, total);
    const size = chs.reduce((a, x) => a + (x.content || '').length, 0);
    const meta = { bookId: bookId, title: title, author: author, cover: cover,
      ids: chs.map(x => x.id), n: total, size: size, t: Date.now() };
    let stored = false;
    try {
      for (let i = 0; i < chs.length; i++) {
        const x = chs[i];
        await idbPut('ch:' + x.id, { bookId: bookId, id: x.id, idx: x.idx, title: x.title, content: x.content });
        dlTaskProgress(bookId, i + 1, total);
        if (i % 10 === 0) await new Promise(r => setTimeout(r, 12));
      }
      await idbPut('book:' + bookId, meta);
      stored = true;
    } catch (err) {
      // IndexedDB 不可用时退回 localStorage（仅小书能成功）
      const data = { t: Date.now(), bookId: bookId, title: meta.title, author: meta.author, cover: cover,
        chapters: chs.map(x => ({ id: x.id, title: x.title, content: x.content })) };
      try { localStorage.setItem('novel:dl:' + bookId, JSON.stringify(data)); stored = true; }
      catch (e2) { toast('存储失败，这本书太大，建议清一点空间'); dlTaskFail(bookId); return; }
    }
    if (offStore.ok()) {
      try {
        offStore.save({ bookId: bookId, title: title, author: author, cover: cover,
          chapters: chs.map(x => ({ id: x.id, idx: x.idx, title: x.title, content: x.content })) });
        __offBooks = null;
      } catch (e) { }
    }
    localStorage.setItem('novel:dlmeta:' + bookId, JSON.stringify({ n: total, t: Date.now(), size: size }));
    dlState[bookId] = { n: total };
    const wasInShelf = inShelf(bookId);
    addShelf({ id: bookId, title: title, author: author, cover: cover,
      chapter_count: total, status: (d.book && d.book.status) || '连载' });
    dlTaskDone(bookId);
    toast(wasInShelf ? '已下载成功，可离线阅读' : '已下载成功，已加入书架');
    if (location.hash.indexOf('#/downloads') === 0) renderDownloads();
    else if (document.getElementById('dlBookBtn')) syncDlBtn(bookId);
    if (btnId === 'rdDlBtn' && document.getElementById('rdShelfBtn')) syncReaderShelf();
  } catch (e) {
    dlTaskFail(bookId);
    toast('下载失败，检查网络后重试');
  }
}

function dlTaskFail(bookId) {
  const id = Number(bookId);
  delete dlTasks[id];
  syncDlBtn(id);
  if (location.hash.indexOf('#/downloads') === 0) renderDownloads();
}

function dlMeta(bookId) {
  try { return JSON.parse(localStorage.getItem('novel:dlmeta:' + Number(bookId)) || 'null'); } catch (e) { return null; }
}

function openBookSearch(bookId) {
  const m = openSheet('全书搜索',
    '<input class="set-in" id="bsQ" placeholder="搜句子、章节名、角色名">'
    + '<button class="set-btn" id="bsGo">搜索</button>'
    + '<div class="bs-res" id="bsRes"></div>');
  const input = m.querySelector('#bsQ');
  const box = m.querySelector('#bsRes');
  const run = async () => {
    const kw = input.value.trim();
    if (!kw) { box.innerHTML = '<div class="set-note">输入关键词，比如一句话、章节名或人物名</div>'; return; }
    box.innerHTML = '<div class="set-note">搜索中…</div>';
    let off = 0, all = [];
    const paint = (d) => {
      const moreRow = d.has_more ? '<button class="set-btn ghost" id="bsMore">加载更多（已显示 ' + all.length + ' 条）</button>' : '';
      const escKw = esc(kw).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      box.innerHTML = '<div class="set-note">共 ' + (d.total || 0) + ' 章匹配 · ' + (d.hits || all.length) + ' 处命中</div>'
        + all.map((it, i) => '<button class="bs-item" data-i="' + i + '"><b>' + esc(it.title || '')
          + '</b><span>' + esc(it.snippet || '').replace(new RegExp(escKw, 'g'), '<em>' + esc(kw) + '</em>') + '</span></button>').join('')
        + moreRow;
      box.querySelectorAll('.bs-item').forEach(btn => {
        btn.onclick = () => {
          const it = all[Number(btn.getAttribute('data-i'))];
          closeSheet();
          jumpToChapter(it.chapter_id, it.pos > 0 ? it.pos : 0, kw);
        };
      });
      const more = box.querySelector('#bsMore');
      if (more) more.onclick = () => load(true);
    };
    const load = async (next) => {
      if (next) off = all.length; else { off = 0; all = []; }
      const d = await api('/api/books/' + bookId + '/search?q=' + encodeURIComponent(kw) + '&offset=' + off + '&limit=20');
      all = all.concat(d.items || []);
      if (!all.length) { box.innerHTML = '<div class="set-note">没有找到「' + esc(kw) + '」</div>'; return; }
      paint(d);
    };
    try { await load(false); }
    catch (e) { box.innerHTML = '<div class="set-note">搜索失败，稍后再试</div>'; }
  };
  m.querySelector('#bsGo').onclick = run;
  input.addEventListener('keydown', e => { if (e.key === 'Enter') run(); });
  run();
}

function getRate(id) { return Number((stateCache[Number(id)] || {}).score || 0); }
function setRate(id, v) {
  const c = stateCache[Number(id)] = stateCache[Number(id)] || {};
  c.score = v;
  pushState(id, { score: v }).then(d => { if (d) toast('已评分 ' + v + ' 星'); });
}

function curOffset() { return (rd.offsets && rd.offsets[rd.page]) || 0; }

async function addBookmark() {
  if (!rd.book) return;
  const bm = { cid: Number(rd.cid), title: rd.ctitle || '', pos: curOffset(),
    pct: rd.pages ? Math.round((rd.page + 1) / rd.pages * 100) : 0, t: Date.now() };
  const list = bmList(rd.book.id).filter(x => Number(x.cid) !== bm.cid);
  list.unshift(bm); bmStore(list, rd.book.id);
  bmCloudPut(bm);
  await pushState(rd.book.id, { bookmark: bm }).catch(() => { });
  toast('已添加书签');
}

const DIS_KEY = 'novel:dislike';
const getDislike = () => { try { return JSON.parse(localStorage.getItem(DIS_KEY) || '[]').map(Number); } catch (e) { return []; } };
const saveDislike = l => localStorage.setItem(DIS_KEY, JSON.stringify(l.slice(-200)));
function dislikeBook(id) { const l = getDislike(); if (!l.includes(Number(id))) { l.push(Number(id)); saveDislike(l); } }
function undislike(id) { saveDislike(getDislike().filter(x => x !== Number(id))); }
function isDisliked(id) { return getDislike().includes(Number(id)); }
function disParam() { const l = getDislike(); return l.length ? '&dis=' + encodeURIComponent(l.join(',')) : ''; }

function bmTime(t) {
  try {
    const d = new Date(Number(t) * 1000);
    const p = n => (n < 10 ? '0' : '') + n;
    return p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
  } catch (e) { return ''; }
}

function openHotParas() {
  const keys = Object.keys(rd.pc || {}).map(Number).filter(k => (rd.pc[k] || 0) > 0)
    .sort((a, b) => (rd.pc[b] || 0) - (rd.pc[a] || 0));
  const rowsHtml = keys.length
    ? keys.slice(0, 15).map(k => '<button class="set-row hp-row" data-pi="' + k + '"><span>第 ' + (k + 1) + ' 段 · ' + esc(((rd.paras || [])[k] || '').slice(0, 22)) + '…</span><i class="val">💬 ' + rd.pc[k] + '</i></button>').join('')
    : '<div class="set-note">本章还没有段评，长按任意段落就能发第一条</div>';
  const m = openSheet('本章热门段评', '<div class="set-list">' + rowsHtml + '</div>');
  m.querySelectorAll('.hp-row').forEach(btn => {
    btn.onclick = () => {
      const pi = Number(btn.getAttribute('data-pi'));
      closeSheet();
      const pg = (rd.sent || []).findIndex(arr => (arr || []).some(x => Number(x.pi) === pi));
      if (pg >= 0) { rd.page = pg; rdRenderPage(); toast('已跳到第 ' + (pi + 1) + ' 段'); }
      else toast('这一段在别的页');
    };
  });
}

function rdFindJump(kw, dir) {
  kw = (kw || '').trim();
  if (!kw || !rd.sent || !rd.sent.length) return false;
  const start = Number(rd.findPos || 0);
  const order = [];
  for (let i = 0; i < rd.sent.length; i++) order.push(i);
  let pages = dir < 0 ? order.slice().reverse() : order;
  for (const p of pages) {
    const txt = (rd.sent[p] || []).map(x => x.t || '').join('');
    if (txt.indexOf(kw) >= 0) { rd.page = p; rd.kw = kw; rd.findPos = p; rdRenderPage(); return true; }
  }
  return false;
}

function openFindSheet() {
  const m = openSheet('本章内查找',
    '<div class="set-note">输入关键词，只在当前这一章里找，命中会跳到对应页并高亮。</div>'
    + '<input id="fdKw" placeholder="输入关键词" value="' + esc(rd.kw || '') + '" style="width:100%;box-sizing:border-box">'
    + '<div class="btnline" style="display:flex;gap:8px;margin-top:10px">'
    + '<button class="set-btn" id="fdPrev">上一个</button><button class="set-btn" id="fdNext">下一个</button></div>');
  const go = dir => {
    const kw = (m.querySelector('#fdKw').value || '').trim();
    if (!kw) { toast('先输入关键词'); return; }
    if (rdFindJump(kw, dir)) { toast('第 ' + (rd.page + 1) + ' 页' + (dir < 0 ? ' 向前' : '') + ' 找到'); }
    else toast('这一章没有找到「' + kw + '」');
  };
  m.querySelector('#fdNext').onclick = () => go(1);
  m.querySelector('#fdPrev').onclick = () => go(-1);
}

async function openBookMore() {
  if (!rd.book) return;
  const b = rd.book, id = b.id;
  const st = await loadState(id);
  const rate = Number(st.score || 0);
  const bms = st.bookmarks || [];
  const stars = [1, 2, 3, 4, 5].map(n => '<button class="star' + (n <= rate ? ' on' : '') + '" data-r="' + n + '">★</button>').join('');
  const m = openSheet('书籍信息',
    '<div class="bm-head"><div class="bm-cover">' + (b.cover ? '<img src="' + esc(b.cover) + '" alt="">' : '<span class="ph">' + esc((b.title || '').slice(0, 4)) + '</span>')
    + '</div><div class="bm-meta"><b>' + esc(b.title || '') + '</b><span>' + esc(b.author || '佚名') + '</span>'
    + '<div class="bm-stars" id="bmStars">' + stars + '</div>'
    + '<div class="bm-avg">' + (st.count ? '平均 ' + st.avg + ' 分 · ' + st.count + ' 人评' : '还没有人评分') + '</div>'
    + '</div></div>'
    + (bms.length ? '<div class="bm-bms">' + bms.map((x, i) => '<div class="bm-bm"><button class="bm-jump" data-i="' + i + '">'
      + '<b>' + esc(x.title || ('第 ' + (x.cid || 0) + ' 章')) + '</b><span>' + (x.pct ? x.pct + '%' : '') + (x.t ? ' · ' + bmTime(x.t) : '') + '</span></button>'
      + '<button class="bm-x" data-d="' + i + '">×</button></div>').join('') + '</div>' : '')
    + '<div class="set-list">'
    + '<button class="set-row" id="bmHot"><span>本章热门段评</span><i class="val">›</i></button>'
    + '<button class="set-row" id="bmCm"><span>查看评论</span><i class="val">›</i></button>'
    + '<button class="set-row" id="bmDetail"><span>书籍详情</span><i class="val">›</i></button>'
    + '<button class="set-row" id="bmMark"><span>添加书签</span><i class="val">›</i></button>'
    + '<button class="set-row" id="bmDislike"><span>' + (isDisliked(id) ? '取消不感兴趣' : '不感兴趣') + '</span><i class="val">›</i></button>'
    + '</div>');
  m.querySelectorAll('.star').forEach(st => {
    st.onclick = () => {
      const v = Number(st.getAttribute('data-r'));
      setRate(id, v);
      m.querySelectorAll('.star').forEach(x => x.classList.toggle('on', Number(x.getAttribute('data-r')) <= v));
      toast('已评分 ' + v + ' 星');
    };
  });
  m.querySelector('#bmHot').onclick = () => { closeSheet(); openHotParas(); };
  m.querySelector('#bmCm').onclick = () => { closeSheet(); openBookComments(id, rd.chapterId || rd.cid || 0); };
  m.querySelector('#bmDetail').onclick = () => { closeSheet(); location.hash = '#/book/' + id; };
  m.querySelector('#bmMark').onclick = async () => { await addBookmark(); closeSheet(); };
  m.querySelector('#bmDislike').onclick = () => {
    if (isDisliked(id)) { undislike(id); toast('已恢复推荐'); }
    else { dislikeBook(id); toast('已减少这类推荐，可在设置里恢复'); }
    closeSheet(); location.hash = '#/';
  };
  m.querySelectorAll('.bm-jump').forEach(btn => {
    btn.onclick = () => {
      const x = bms[Number(btn.getAttribute('data-i'))];
      closeSheet();
      jumpToChapter(x.cid, x.pos || 0, '');
    };
  });
  m.querySelectorAll('.bm-x').forEach(btn => {
    btn.onclick = async () => {
      const x = bms[Number(btn.getAttribute('data-d'))];
      await pushState(id, { mark_delete: Number(x.cid) });
      closeSheet();
      openBookMore();
    };
  });
}

async function renderAuthor(name) {
  headerBack('作者主页');
  window.scrollTo(0, 0);
  let d = { items: [], total_books: 0, total_views: 0 };
  try { d = await api('/api/author?name=' + encodeURIComponent(name)); } catch (e) { }
  const list = d.items || [];
  view.innerHTML = `
    <div class="au-head">
      <div class="au-ava">${esc((name || '?').slice(0, 1))}</div>
      <div class="au-info"><div class="au-name">${esc(name)}</div>
      <div class="au-sub">作品 ${d.total_books || list.length} 本 · 累计 ${d.total_views || 0} 人在读</div></div>
    </div>
    <div class="card list">
      ${list.length ? list.map(b => `<a class="row" href="#/book/${b.id}">
        <div class="cover">${coverBlock(b)}</div>
        <div class="meta"><div class="t">${esc(b.title)}</div>
        <div class="d"><span class="tag">${esc(b.status || '连载')}</span> ${b.chapter_count || 0} 章 · ${esc((b.intro || '暂无简介').slice(0, 40))}</div></div>
      </a>`).join('') : '<div class="empty">这位作者还没上架作品</div>'}
    </div>`;
}

async function openBookLast(bookId) {
  const cid = getProgress(bookId);
  if (cid) { location.hash = '#/read/' + cid; return; }
  const d = await api('/api/books/' + bookId);
  const chs = d.chapters || [];
  if (chs[0]) location.hash = '#/read/' + chs[0].id;
  else { headerBack('书籍详情'); toast('这本还没有章节'); renderBook(bookId); }
}

// ---------- 搜索 / 分类 / 其它 ----------
const rowCard = b => `<a class="row" href="#/book/${b.id}">
  <div class="cover">${coverBlock(b)}</div>
  <div class="meta">
    <div class="t">${esc(b.title)}</div>
    <div class="d"><span class="tag">${esc(b.status || '连载')}</span> ${esc(b.intro || '暂无简介')}</div>
  </div></a>`;

const comicCard = b => `<a class="comic-card" href="#/comic/${b.id}">
  <div class="cc-cover">${coverBlock(b)}<span class="cc-badge">${b.page_count || 0} 页</span></div>
  <div class="cc-body"><div class="cc-title">${esc(b.title)}</div>
    <div class="cc-sub">${esc(b.author || '佚名')} · ${esc(b.status || '连载')}</div></div></a>`;

async function renderComics(q) {
  header.style.display = '';
  header.innerHTML = '<div class="hd-row"><div class="hd-title">漫画</div></div>';
  setTab('comic');
  document.body.classList.remove('reading');
  applyReaderChrome();
  window.scrollTo(0, 0);
  q = q || '';
  const d = await api('/api/books?kind=comic&size=60' + (q ? '&q=' + encodeURIComponent(q) : ''));
  const items = d.items || [];
  view.innerHTML = `
    <div class="searchbox" style="margin-top:4px">
      <input id="comicQ" placeholder="搜漫画名、作者" value="${esc(q)}" autocomplete="off">
      <button class="btn" id="comicGo">搜索</button>
    </div>
    <div class="hint" style="padding:2px 2px 10px">漫画来自 NAS 书库里的 PDF 文件，和书城的 TXT/EPUB 分开显示。</div>
    ${items.length ? `<div class="comic-grid">${items.map(comicCard).join('')}</div>` : '<div class="empty">还没有漫画。把 PDF 放进 NAS 书库，后台扫描后会自动出现在这里。</div>'}`;
  const input = document.getElementById('comicQ');
  const goSearch = () => go('#/comics' + (input.value.trim() ? '?q=' + encodeURIComponent(input.value.trim()) : ''));
  document.getElementById('comicGo').onclick = goSearch;
  input.addEventListener('keydown', e => { if (e.key === 'Enter') goSearch(); });
}

let comicCleanup = null;

async function renderComic(id) {
  if (comicCleanup) { comicCleanup(); comicCleanup = null; }
  header.style.display = 'none';
  document.body.classList.add('reading');
  window.scrollTo(0, 0);
  const d = await api('/api/comics/' + id + '/info');
  const b = d.book || {}, pages = Number(d.pages || 0);
  if (!pages) { view.innerHTML = '<div class="empty">这本漫画没有可显示的页</div>'; return; }
  const tok = uTok();
  let page = Math.min(Math.max(1, comicProgress(id) || 1), pages);
  const src = n => '/api/comics/' + id + '/pages/' + n + '.jpg' + (tok ? '?t=' + encodeURIComponent(tok) : '');
  view.innerHTML = `<div class="comic-reader">
    <div class="comic-bar">
      <button class="cb-back" aria-label="返回">‹</button>
      <div class="cb-title">${esc(b.title || '漫画')}</div>
      <span class="cb-count" id="comicCount">${page}/${pages}</span>
    </div>
    <div class="comic-stage" id="comicStage">
      <img id="comicImg" alt="${esc(b.title || '漫画')}" draggable="false" style="width:100%;height:100%;object-fit:contain;background:#000">
    </div>
    <button class="comic-nav left" id="comicPrev" aria-label="上一页">‹</button>
    <button class="comic-nav right" id="comicNext" aria-label="下一页">›</button>
  </div>`;
  const img = document.getElementById('comicImg');
  const count = document.getElementById('comicCount');
  const stage = document.getElementById('comicStage');
  const preload = n => { if (n >= 1 && n <= pages) { const im = new Image(); im.src = src(n); } };
  const show = n => {
    page = Math.min(Math.max(1, n), pages);
    img.src = src(page);
    count.textContent = page + '/' + pages;
    localStorage.setItem('novel:comic:' + id, String(page));
    preload(page + 1); preload(page - 1);
  };
  const step = delta => show(page + delta);
  document.querySelector('.comic-bar .cb-back').onclick = () => go('#/comics');
  document.getElementById('comicPrev').onclick = e => { e.stopPropagation(); step(-1); };
  document.getElementById('comicNext').onclick = e => { e.stopPropagation(); step(1); };

  let sx = 0, sy = 0, moved = false, lastSwipe = 0;
  const onStart = e => { const t = e.touches[0]; sx = t.clientX; sy = t.clientY; moved = false; };
  const onMove = e => {
    const t = e.touches[0];
    if (Math.abs(t.clientX - sx) > 12 && Math.abs(t.clientX - sx) > Math.abs(t.clientY - sy)) moved = true;
  };
  const onEnd = e => {
    const t = e.changedTouches[0];
    const dx = t.clientX - sx, dy = t.clientY - sy;
    if (Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy)) {
      lastSwipe = Date.now();
      e.preventDefault();
      step(dx < 0 ? 1 : -1);
    }
  };
  const onClick = e => {
    if (Date.now() - lastSwipe < 350) return;
    if (e.target.closest('.comic-nav') || e.target.closest('.comic-bar')) return;
    const x = e.clientX;
    if (x < window.innerWidth * 0.3) step(-1);
    else if (x > window.innerWidth * 0.7) step(1);
  };
  stage.addEventListener('touchstart', onStart, { passive: true });
  stage.addEventListener('touchmove', onMove, { passive: true });
  stage.addEventListener('touchend', onEnd, { passive: false });
  stage.addEventListener('click', onClick);
  const onKey = e => { if (e.key === 'ArrowLeft') step(-1); else if (e.key === 'ArrowRight') step(1); };
  window.addEventListener('keydown', onKey);
  comicCleanup = () => {
    stage.removeEventListener('touchstart', onStart);
    stage.removeEventListener('touchmove', onMove);
    stage.removeEventListener('touchend', onEnd);
    stage.removeEventListener('click', onClick);
    window.removeEventListener('keydown', onKey);
  };
  show(page);
}

function renderSearch(q) {
  q = q || '';
  headerBack('搜索');
  view.innerHTML = `
    <div class="searchbox">
      <input id="q" placeholder="搜书名、作者或正文" value="${esc(q)}" autocomplete="off">
      <button class="btn" id="go">搜索</button>
    </div>
    <div class="set-chips" id="smTabs" style="margin:2px 0 8px">
      <button class="set-chip on" data-sm="book">书名 / 作者</button>
      <button class="set-chip" data-sm="full">正文全文</button>
    </div>
    <div id="sug" class="sug-list"></div>
    <div id="result"></div>`;
  const input = document.getElementById('q');
  const sug = document.getElementById('sug');
  let sugTimer = 0;
  const showHot = async () => {
    const d = await api('/api/hot_words').catch(() => ({ items: [] }));
    sug.innerHTML = (d.items && d.items.length)
      ? '<div class="sug-hd">大家都在搜</div>' + d.items.map(x =>
        `<button class="sug-hot" data-kw="${esc(x.kw)}">${esc(x.kw)}</button>`).join('')
      : '';
    sug.querySelectorAll('[data-kw]').forEach(b => b.onclick = () => { input.value = b.getAttribute('data-kw'); sug.innerHTML = ''; run(); });
  };
  let smode = 'book';
  document.querySelectorAll('#smTabs [data-sm]').forEach(b => b.onclick = () => {
    smode = b.getAttribute('data-sm');
    document.querySelectorAll('#smTabs [data-sm]').forEach(x => x.classList.toggle('on', x === b));
    if (input.value.trim()) run();
  });
  const run = async () => {
    const kw = input.value.trim();
    const box = document.getElementById('result');
    if (!kw) { box.innerHTML = '<div class="empty">输入关键词开始搜索</div>'; return; }
    box.innerHTML = '<div class="empty">搜索中…</div>';
    if (smode === 'full') {
      const d = await api('/api/search/full?q=' + encodeURIComponent(kw) + '&size=20');
      if (!d.items || !d.items.length) { box.innerHTML = '<div class="empty">正文里没搜到「' + esc(kw) + '」</div>'; return; }
      box.innerHTML = '<div class="hint" style="padding:4px 2px 8px">共命中 ' + d.total + ' 处，点一下直接跳过去</div>'
        + '<div class="card list">' + d.items.map(x =>
          '<button class="set-row" data-fc="' + x.chapter_id + '" data-fp="' + x.para + '" data-fpos="' + (x.pos || 0) + '" style="display:block;text-align:left">'
          + '<div style="font-size:14px;color:#222;margin-bottom:4px"><b>' + esc(x.book_title) + '</b>'
          + ' <span style="color:#9aa0aa;font-size:12px">' + esc(x.chapter_title) + '</span></div>'
          + '<div style="font-size:13px;color:#666;line-height:1.6">' + esc(x.snippet) + '</div></button>').join('') + '</div>';
      box.querySelectorAll('[data-fc]').forEach(b => b.onclick = () => {
        const cid = Number(b.getAttribute('data-fc'));
        sessionStorage.setItem('novel:jumpPara', JSON.stringify({ cid, pi: Number(b.getAttribute('data-fp')) }));
        sessionStorage.setItem('novel:jump', JSON.stringify({ cid, pos: Number(b.getAttribute('data-fpos') || 0), kw }));
        goRead(cid);
      });
      return;
    }
    const d = await api('/api/books?q=' + encodeURIComponent(kw) + '&size=30');
    box.innerHTML = d.items.length
      ? `<div class="card list">${d.items.map(rowCard).join('')}</div>`
      : '<div class="empty">本站书库还没有这本书。把 TXT 放进 NAS 书库目录，后台扫描后就能看。</div>';
  };
  sug.innerHTML = ''; showHot();
  input.addEventListener('input', () => {
    clearTimeout(sugTimer);
    const kw = input.value.trim();
    if (!kw) { showHot(); return; }
    sugTimer = setTimeout(async () => {
      const d = await api('/api/search/suggest?q=' + encodeURIComponent(kw)).catch(() => ({ items: [] }));
      sug.innerHTML = (d.items && d.items.length) ? d.items.map(x =>
        `<button class="sug-item" data-id="${x.id}" data-kw="${esc(x.title)}"><b>${esc(x.title)}</b><span>${esc(x.author || '')}</span></button>`).join('') : '';
      sug.querySelectorAll('.sug-item').forEach(b => b.onclick = () => { location.hash = '#/book/' + b.getAttribute('data-id'); });
    }, 220);
  });
  document.getElementById('go').onclick = run;
  input.addEventListener('keydown', e => { if (e.key === 'Enter') { sug.innerHTML = ''; run(); } });
  if (q) run();
}

async function renderCategory(catId) {
  if (!catId) {
    header.style.display = '';
    header.innerHTML = '<div class="hd-row"><div class="hd-title">分类</div></div>';
  } else {
    headerBack('分类');
  }
  if (!catId) {
    const cats = await api('/api/home').then(d => d.categories || []).catch(() => []);
    view.innerHTML = (cats.length
      ? `<div class="cat-grid">${cats.map(c => `<a href="#/category/${c.id}">${esc(c.name)}</a>`).join('')}</div>`
      : '<div class="empty"><b>还没有分类</b>后台添加分类后，这里会按品类聚合</div>')
      + `<div class="card" style="margin-top:12px;display:flex;align-items:center;justify-content:space-between;padding:14px 16px" onclick="go('#/tags')">
          <div><div style="font-size:15px;font-weight:600">标签广场</div><div style="font-size:12px;color:#8f8f99;margin-top:3px">按标签找书，可多标签组合筛选</div></div>
          <span style="color:#bbb">›</span></div>`;
    return;
  }
  const d = await api('/api/books?category_id=' + catId + '&size=40');
  view.innerHTML = `<div class="card list">${(d.items || []).map(rowCard).join('') ||
    '<div class="empty">这个分类下还没有书</div>'}</div>`;
}

async function renderTag(name) {
  headerBack('标签专题');
  const d = await api('/api/tag?name=' + encodeURIComponent(name) + '&size=40').catch(() => null);
  if (!d) { view.innerHTML = '<div class="empty">标签加载失败</div>'; return; }
  view.innerHTML = `<div class="card" style="padding:14px 14px 6px">
      <div style="font-size:16px;font-weight:600">#${esc(d.name)}</div>
      <div style="font-size:12px;color:#8f8f99;margin-top:4px">共 ${d.total} 本同标签作品</div>
    </div>
    <div class="card list">${(d.items || []).map(rowCard).join('') || '<div class="empty">这个标签下还没有书</div>'}</div>`;
}

async function renderTags() {
  headerBack('全部标签');
  const d = await api('/api/tags').catch(() => ({ items: [] }));
  if (!d.items.length) { view.innerHTML = '<div class="empty">还没有标签，后台给书籍填标签后这里会自动聚合</div>'; return; }
  view.innerHTML = `<div class="card" style="padding:14px 16px 6px">
      <div style="font-size:13px;color:#8f8f99">点标签可多选（最多 4 个），组合后只显示同时有这个几个标签的书</div>
    </div>
    <div class="card" id="tagCloud" style="display:flex;flex-wrap:wrap;gap:10px;padding:16px">
      ${d.items.map(t => `<span class="tag" data-tn="${esc(t.name)}" style="cursor:pointer;padding:7px 14px;font-size:13px">${esc(t.name)} <span style="color:#b0b0b8">${t.count}</span></span>`).join('')}
    </div>
    <div class="card" style="display:flex;gap:10px;padding:12px 16px">
      <button class="btn" id="tagGo" style="flex:1">查看选中标签的书</button>
      <button class="btn ghost" id="tagClear" style="flex:none;padding:0 16px">清空</button>
    </div>`;
  const picked = new Set();
  const sync = () => {
    document.querySelectorAll('#tagCloud .tag').forEach(x => x.classList.toggle('on', picked.has(x.getAttribute('data-tn'))));
    const goBtn = document.getElementById('tagGo');
    if (goBtn) goBtn.textContent = picked.size ? '查看 ' + [...picked].join(' + ') + ' 的书' : '查看选中标签的书';
  };
  document.querySelectorAll('#tagCloud .tag').forEach(x => x.onclick = () => {
    const n = x.getAttribute('data-tn');
    if (picked.has(n)) picked.delete(n);
    else if (picked.size >= 4) { toast('最多选 4 个标签'); return; }
    else picked.add(n);
    sync();
  });
  document.getElementById('tagClear').onclick = () => { picked.clear(); sync(); };
  document.getElementById('tagGo').onclick = () => {
    if (!picked.size) return toast('先点上面的标签');
    go('#/tag/' + encodeURIComponent([...picked].join('+')));
  };
}

async function route() {
  const hash = location.hash || '#/';
  if (hash.indexOf('#/read') !== 0) stopReadClock();
  if (hash.indexOf('#/read') !== 0) stopAutoRead();
  const path = hash.replace(/^#\//, '');
  const parts = path.split('?')[0].split('/');
  const query = new URLSearchParams(path.split('?')[1] || '');
  const q = query.get('q') || '';
  const resetToken = query.get('token') || '';
  if (comicCleanup) { comicCleanup(); comicCleanup = null; }
  document.body.classList.remove('reading');
  applyReaderChrome();
  document.querySelectorAll('.tabbar a').forEach(a => a.classList.remove('active'));
  view.innerHTML = '';
  try { setPlayUI(); } catch (e) { }
  if (OFFLINE) {
    try {
      if (parts[0] === 'read' && parts[1]) { setTab('shelf'); await renderRead(parts[1]); }
      else { setTab('shelf'); renderOfflineShelf(); }
    } catch (e) {
      view.innerHTML = `<div class="empty">离线加载失败：${esc(e.message)}</div>`;
    }
    return;
  }
  try {
    if (parts[0] === 'book' && parts[1]) { setTab('home'); await renderBook(parts[1]); }
    else if (parts[0] === 'author' && parts[1]) { setTab('home'); await renderAuthor(decodeURIComponent(parts[1])); }
    else if (parts[0] === 'read' && parts[1]) { setTab('home'); await renderRead(parts[1]); }
    else if (parts[0] === 'read-book' && parts[1]) { setTab('mine'); await openBookLast(parts[1]); }
    else if (parts[0] === 'comics' || parts[0] === 'comic') { setTab('category'); await renderCategory(0); }
    else if (parts[0] === 'shelf') { setTab('shelf'); await renderShelf('shelf'); }
    else if (parts[0] === 'history') { setTab('shelf'); await renderShelf('history'); }
    else if (parts[0] === 'mine') { setTab('mine'); await renderMine(); }
    else if (parts[0] === 'mybooks') { setTab('mine'); await renderMyBooks(); }
    else if (parts[0] === 'reset') { setTab('mine'); await renderReset(resetToken); }
    else if (parts[0] === 'downloads') { setTab('mine'); await renderDownloads(); }
    else if (parts[0] === 'channel') { setTab('home'); await renderHome(decodeURIComponent(parts[1] || '推荐')); }
    else if (parts[0] === 'category') { setTab('category'); await renderCategory(parts[1]); }
    else if (parts[0] === 'tag' && parts[1]) { setTab('home'); await renderTag(decodeURIComponent(parts[1])); }
    else if (parts[0] === 'tags') { setTab('home'); await renderTags(); }
    else if (parts[0] === 'search') { setTab('home'); renderSearch(q); }
    else if (parts[0] === 'collection' && parts[1]) { setTab('home'); await renderCollection(parts[1]); }
    else { setTab('home'); await renderHome('推荐'); }
  } catch (e) {
    view.innerHTML = `<div class="empty">加载失败：${esc(e.message)}</div>`;
  }
}

function setTab(n) {
  const a = document.querySelector(`.tabbar a[data-tab="${n}"]`);
  if (a) a.classList.add('active');
}

// 暴露给 inline 事件
window.route = route;
window.go = h => { location.hash = h; };
window.goHome = () => { try { history.replaceState(null, '', '#/'); route(); } catch (e) { location.hash = '#/'; } };
window.toast = toast;
window.switchChannel = c => {
  if (c === '推荐') { if (location.hash === '#/' || !location.hash) route(); else location.hash = '#/'; return; }
  location.hash = '#/channel/' + encodeURIComponent(c);
};
window.signIn = signIn;
window.toggleNight = toggleNight;
window.openSettings = openSettings;
window.closeSheet = closeSheet;
window.getTheme = getTheme;
window.setTheme = setTheme;
window.getFont = getFont;
window.setFont = setFont;
window.renderShelf = renderShelf;
window.renderMine = renderMine;
window.toggleEdit = toggleEdit;
window.hideBanner = hideBanner;
window.delShelf = delShelf;
window.shelfAllOn = shelfAllOn;


// ---------- 账号：注册 / 登录 / 我的书库 / 评论 ----------
const UTOK_KEY = 'user:token';
function uTok() { try { return localStorage.getItem(UTOK_KEY) || ''; } catch (e) { return ''; } }
let uInfo = null, uPromise = null;
const avatarChar = () => ((uInfo && uInfo.user && uInfo.user.nickname) || '星').slice(0, 1);
const nickText = () => (uInfo && uInfo.user && uInfo.user.nickname) || '书友';
const isAuthor = () => !!(uInfo && uInfo.user && uInfo.user.role === 'author');
const isAdmin = () => !!(uInfo && uInfo.user && uInfo.user.role === 'admin');
async function loadUser(force) {
  if (!uTok()) { uInfo = null; window.myBookCount = 0; return null; }
  if (uInfo && !force) return uInfo;
  if (uPromise && !force) return uPromise;
  uPromise = api('/api/user/me').then(d => {
    uInfo = d; window.myBookCount = d.books || 0; return d;
  }).catch(() => {
    uInfo = null; window.myBookCount = 0;
    try { localStorage.removeItem(UTOK_KEY); } catch (e) { }
    return null;
  }).finally(() => { uPromise = null; });
  return uPromise;
}

function pwdEye(id) {
  return '<div class="pwd-wrap"><input class="set-in" id="' + id + '" type="password" placeholder="密码（至少 8 位）" autocomplete="new-password">'
    + '<button type="button" class="pwd-eye" data-eye="' + id + '" aria-label="显示密码">👁</button></div>';
}

function bindEyes(root) {
  root.querySelectorAll('[data-eye]').forEach(b => {
    b.onclick = () => {
      const el = root.querySelector('#' + b.getAttribute('data-eye'));
      if (!el) return;
      const show = el.type === 'password';
      el.type = show ? 'text' : 'password';
      b.textContent = show ? '🙈' : '👁';
      b.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
    };
  });
}

function bindNameCheck(m) {
  const inp = m.querySelector('#auUser');
  const tip = m.querySelector('#auUserMsg');
  if (!inp || !tip) return;
  let timer = 0, seq = 0;
  const run = async () => {
    const v = inp.value.trim();
    if (v.length < 2) { tip.textContent = ''; tip.className = 'auth-hint'; return; }
    const my = ++seq;
    try {
      const d = await api('/api/user/check_name?u=' + encodeURIComponent(v));
      if (my !== seq) return;
      tip.textContent = d.available ? '这个用户名可以用' : (d.reason || '这个用户名不能用，请换一个');
      tip.className = 'auth-hint ' + (d.available ? 'ok' : 'bad');
    } catch (e) {
      if (my === seq) { tip.textContent = ''; tip.className = 'auth-hint'; }
    }
  };
  inp.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(run, 350); });
  inp.addEventListener('blur', run);
}

function openAuth(mode, regRole) {
  const tab = mode === 'reg' ? 'reg' : 'login';
  const rr = regRole === 'author' ? 'author' : 'reader';
  const isReg = tab === 'reg';
  const m = openSheet('登录星空书城',
    '<div class="set-chips" id="auTabs">'
    + '<button class="set-chip' + (tab === 'login' ? ' on' : '') + '" data-m="login">登录</button>'
    + '<button class="set-chip' + (isReg ? ' on' : '') + '" data-m="reg">注册</button>'
    + '</div>'
    + (isReg ? '<div class="set-chips" id="auRole" style="margin-top:-4px">'
      + '<button class="set-chip' + (rr === 'reader' ? ' on' : '') + '" data-r="reader">读者注册</button>'
      + '<button class="set-chip' + (rr === 'author' ? ' on' : '') + '" data-r="author">作者注册</button>'
      + '</div>' : '')
    + '<input class="set-in" id="auUser" placeholder="用户名（2-20 位，中文/字母/数字；不是昵称）" autocomplete="username">'
    + (isReg ? '<div class="auth-hint" id="auUserMsg"></div>' : '')
    + '<input class="set-in" id="auNick" placeholder="昵称（展示用，可留空）" style="display:' + (isReg ? '' : 'none') + '">'
    + (isReg ? '<input class="set-in" id="auEmail" type="email" placeholder="邮箱（选填，用于忘记密码时找回）" autocomplete="email">' : '')
    + '<div class="pwd-wrap"><input class="set-in" id="auPwd" type="password" placeholder="密码（至少 8 位）" autocomplete="' + (isReg ? 'new-password' : 'current-password') + '">'
    + '<button type="button" class="pwd-eye" data-eye="auPwd" aria-label="显示密码">👁</button></div>'
    + (isReg ? '<div class="pwd-wrap"><input class="set-in" id="auPwd2" type="password" placeholder="再输一次密码" autocomplete="new-password">'
      + '<button type="button" class="pwd-eye" data-eye="auPwd2" aria-label="显示密码">👁</button></div>' : '')
    + '<button class="set-btn" id="auGo">' + (isReg ? (rr === 'author' ? '注册作者账号' : '注册读者账号') : '登录') + '</button>'
    + (isReg ? '' : '<button type="button" class="auth-link" id="auForgot">忘记密码？用邮箱重置</button>')
    + '<div class="set-note">' + (isReg
      ? (rr === 'author' ? '作者账号登录后会多出「我的书库」，可以上传书籍和章节；书籍需站长审核后才会公开。' : '读者账号只能看书、评论，不显示上传入口。')
      : '登录填的是注册时的用户名，昵称不能用来登录。') + '</div>');
  bindEyes(m);
  if (isReg) bindNameCheck(m);
  m.querySelectorAll('#auTabs .set-chip').forEach(c => {
    c.onclick = () => { const mm = c.getAttribute('data-m'); closeSheet(); openAuth(mm, rr); };
  });
  if (isReg) m.querySelectorAll('#auRole .set-chip').forEach(c => {
    c.onclick = () => { const r2 = c.getAttribute('data-r'); closeSheet(); openAuth('reg', r2); };
  });
  const fg = m.querySelector('#auForgot');
  if (fg) fg.onclick = () => { closeSheet(); openForgot(); };
  document.getElementById('auGo').onclick = () => doAuth(tab, rr);
}

async function doAuth(mode, role) {
  const u = (document.getElementById('auUser').value || '').trim();
  const p = (document.getElementById('auPwd').value || '').trim();
  const p2 = document.getElementById('auPwd2') ? (document.getElementById('auPwd2').value || '').trim() : '';
  const nk = (document.getElementById('auNick').value || '').trim();
  const em = document.getElementById('auEmail') ? (document.getElementById('auEmail').value || '').trim() : '';
  if (!u || !p) return toast('用户名和密码都要填');
  if (mode === 'reg' && p.length < 8) return toast('密码至少 8 位');
  if (mode === 'reg' && p !== p2) return toast('两次输入的密码不一致');
  try {
    const url = mode === 'reg'
      ? (role === 'author' ? '/api/user/author/register' : '/api/user/register')
      : '/api/user/login';
    const d = await api(url, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: u, password: p, nickname: nk, email: em })
    });
    try { localStorage.setItem(UTOK_KEY, d.token); } catch (e) { }
    uInfo = null;
    await loadUser(true);
    shelfCloudPull(true);
    closeSheet();
    toast(mode === 'reg' ? ('注册成功，登录账号是 ' + d.user.username) : '登录成功');
    route();
  } catch (e) {
    const detail = e && e.detail ? String(e.detail) : '';
    if (e && e.status === 401) toast(detail || '用户名或密码不对');
    else if (e && e.status === 403) toast(detail || '站长已关闭注册');
    else if (e && e.status === 429) toast(detail || '操作太频繁，请稍后再试');
    else toast(detail || (e && e.message === 'HTTP 400' ? '用户名已被注册或格式不对' : '操作失败，请重试'));
  }
}

function openForgot() {
  const m = openSheet('用邮箱找回密码',
    '<input class="set-in" id="fgEmail" type="email" placeholder="注册时绑定的邮箱" autocomplete="email">'
    + '<button class="set-btn" id="fgGo">发送重置链接</button>'
    + '<div class="set-note">邮件里的链接 30 分钟内有效，只能使用一次。没收到请检查垃圾箱。</div>');
  const btn = m.querySelector('#fgGo');
  btn.onclick = async () => {
    const email = (m.querySelector('#fgEmail').value || '').trim();
    if (!email || email.indexOf('@') < 1) return toast('请输入正确的邮箱');
    try {
      await api('/api/user/forgot', { method: 'POST', body: JSON.stringify({ email: email }) });
      closeSheet();
      toast('如果这个邮箱绑定过账号，重置链接已经发出，请查收');
    } catch (e) {
      toast((e && e.detail) ? String(e.detail) : '发送失败，请稍后再试');
    }
  };
}

async function renderReset(tok) {
  headerBack('重置登录密码');
  window.scrollTo(0, 0);
  if (!tok) {
    view.innerHTML = '<div class="empty">重置链接不完整，请从邮件里重新打开</div>';
    return;
  }
  view.innerHTML = '<div class="reset-box">'
    + '<div class="reset-title">设置新的登录密码</div>'
    + '<div class="set-note">链接 30 分钟内有效，只能使用一次。</div>'
    + pwdEye('rsPwd')
    + '<div class="pwd-wrap"><input class="set-in" id="rsPwd2" type="password" placeholder="再输一次新密码" autocomplete="new-password">'
    + '<button type="button" class="pwd-eye" data-eye="rsPwd2" aria-label="显示密码">👁</button></div>'
    + '<button class="set-btn" id="rsGo">确认重置</button></div>';
  bindEyes(view);
  view.querySelector('#rsGo').onclick = async () => {
    const p = (view.querySelector('#rsPwd').value || '').trim();
    const p2 = (view.querySelector('#rsPwd2').value || '').trim();
    if (p.length < 8) return toast('密码至少 8 位');
    if (p !== p2) return toast('两次输入的密码不一致');
    try {
      const d = await api('/api/user/reset', { method: 'POST', body: JSON.stringify({ token: tok, password: p }) });
      try { localStorage.setItem(UTOK_KEY, d.token); } catch (e) { }
      uInfo = null;
      await loadUser(true);
      toast('密码已重置，已经帮你登录');
      location.hash = '#/';
    } catch (e) {
      toast((e && e.detail) ? String(e.detail) : '重置失败，请重新获取链接');
    }
  };
}

function openUserPwd() {
  const m = openSheet('修改登录密码',
    '<div class="pwd-wrap"><input class="set-in" id="upOld" type="password" placeholder="原密码" autocomplete="current-password">'
    + '<button type="button" class="pwd-eye" data-eye="upOld" aria-label="显示密码">👁</button></div>'
    + '<div class="pwd-wrap"><input class="set-in" id="upNew" type="password" placeholder="新密码（至少 8 位）" autocomplete="new-password">'
    + '<button type="button" class="pwd-eye" data-eye="upNew" aria-label="显示密码">👁</button></div>'
    + '<div class="pwd-wrap"><input class="set-in" id="upNew2" type="password" placeholder="再输一次新密码" autocomplete="new-password">'
    + '<button type="button" class="pwd-eye" data-eye="upNew2" aria-label="显示密码">👁</button></div>'
    + '<button class="set-btn" id="upSave">保存新密码</button>'
    + '<div class="set-note">这里改的是账号登录密码，不是后台管理员密码。改完当前登录不会掉线。</div>');
  bindEyes(m);
  m.querySelector('#upSave').onclick = async () => {
    const o = m.querySelector('#upOld').value.trim();
    const n1 = m.querySelector('#upNew').value.trim();
    const n2 = m.querySelector('#upNew2').value.trim();
    if (!o || !n1) return toast('请填写原密码和新密码');
    if (n1.length < 8) return toast('新密码至少 8 位');
    if (n1 !== n2) return toast('两次输入的新密码不一致');
    try {
      const r = await api('/api/user/pwd', { method: 'POST', body: JSON.stringify({ old: o, new: n1 }) });
      if (r.token) { try { localStorage.setItem(UTOK_KEY, r.token); } catch (e) { } }
      closeSheet(); toast('密码已修改，下次用新密码登录');
    } catch (e) { toast(e.detail || e.message || '修改失败，请检查原密码'); }
  };
}

async function openUserCenter() {
  const d = await loadUser(true);
  if (!d) { openAuth('login'); return; }
  const pub = d.user.public ? 1 : 0;
  const email = d.user.email || '';
  const m = openSheet('我的账号',
    '<div class="uc-head"><div class="me-avatar">' + esc(avatarChar()) + '</div>'
    + '<div class="uc-nm"><b>' + esc(nickText()) + '</b><span>@' + esc(d.user.username) + ' · 上架 ' + (d.books || 0) + ' 本 · 评论 ' + (d.comments || 0) + ' 条</span></div></div>'
    + '<div class="set-list">'
    + (isAuthor() ? '<button class="set-row" id="ucBooks"><span>我的书库</span><i class="val">上传 / 管理我的书 ›</i></button>' : '')
    + (isAuthor() ? '<button class="set-row" id="ucPub"><span>书库公开</span><i class="val">' + (pub ? '已公开 · 点此关闭' : '仅自己可见 · 点此公开') + '</i></button>' : '')
    + (isAdmin() ? '<button class="set-row" id="ucAdmin"><span>管理后台</span><i class="val">站长权限 ›</i></button>' : '')
    + '<button class="set-row" id="ucEmail"><span>找回密码邮箱</span><i class="val">' + (email ? esc(email) : '未绑定 ›') + '</i></button>'
    + '<button class="set-row" id="ucPwd"><span>修改登录密码</span><i class="val">›</i></button>'
    + '<button class="set-row" id="ucOut"><span>退出登录</span><i class="val">›</i></button>'
    + '</div>'
    + '<div class="set-note">' + (isAuthor() ? '作者上传的书要先提交站长审核，审核通过后才会出现在书城。' : '读者账号只能看书、评论，没有上传入口。') + '</div>');
  const ucBooks = m.querySelector('#ucBooks');
  if (ucBooks) ucBooks.onclick = () => { closeSheet(); go('#/mybooks'); };
  const ucAdmin = m.querySelector('#ucAdmin');
  if (ucAdmin) ucAdmin.onclick = () => { closeSheet(); location.href = '/admin'; };
  const ucEmail = m.querySelector('#ucEmail');
  if (ucEmail) ucEmail.onclick = () => { closeSheet(); openEmailBind(email); };
  const ucPwd = m.querySelector('#ucPwd');
  if (ucPwd) ucPwd.onclick = () => { closeSheet(); openUserPwd(); };
  const ucPub = m.querySelector('#ucPub');
  if (ucPub) ucPub.onclick = async () => {
    try {
      await api('/api/user/public', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on: pub ? 0 : 1 }) });
      closeSheet(); toast(pub ? '书库已改为仅自己可见' : '书库已公开'); openUserCenter();
    } catch (e) { toast((e && e.detail) ? String(e.detail) : '操作失败'); }
  };
  m.querySelector('#ucOut').onclick = () => {
    try { localStorage.removeItem(UTOK_KEY); } catch (e) { }
    uInfo = null; window.myBookCount = 0; closeSheet(); toast('已退出登录'); route();
  };
}

function openEmailBind(cur) {
  const m = openSheet('找回密码邮箱',
    '<input class="set-in" id="emAddr" type="email" placeholder="例如 name@qq.com" autocomplete="email" value="' + esc(cur || '') + '">'
    + '<button class="set-btn" id="emSave">保存邮箱</button>'
    + '<div class="set-note">绑定后忘记密码时，可以在这里收一次性重置链接。换邮箱直接覆盖，原邮箱不再收到链接。</div>');
  m.querySelector('#emSave').onclick = async () => {
    const email = (m.querySelector('#emAddr').value || '').trim();
    if (!email || email.indexOf('@') < 1) return toast('请输入正确的邮箱');
    try {
      await api('/api/user/email', { method: 'POST', body: JSON.stringify({ email: email }) });
      closeSheet(); toast('邮箱已保存'); openUserCenter();
    } catch (e) { toast((e && e.detail) ? String(e.detail) : '保存失败'); }
  };
}

async function renderMyBooks() {
  if (!uTok()) { openAuth('login'); return; }
  await loadUser();
  if (!isAuthor()) { toast('读者账号没有上传权限，请注册作者账号'); return; }
  headerBack('我的书库');
  window.scrollTo(0, 0);
  let d = { items: [], public: 0 };
  try { d = await api('/api/user/books'); } catch (e) { toast('请先登录'); openAuth('login'); return; }
  const items = d.items || [];
  view.innerHTML = '<div class="mb-head"><b>我的书库</b><button class="mb-new" id="mbNew">＋ 新建书</button></div>'
    + '<div class="set-note mb-note">' + (d.public ? '整间书库已公开；新书和修改仍需站长审核通过后才会出现在书城。' : '新书提交后会进入站长审核，审核通过才公开。') + '</div>'
    + (items.length ? '<div class="mb-list">' + items.map(b => '<div class="mb-item">'
      + '<div class="cover">' + (b.cover ? '<img src="' + esc(b.cover) + '" alt="">' : '<span class="ph">' + esc((b.title || '').slice(0, 4)) + '</span>') + '</div>'
      + '<div class="meta"><b>' + esc(b.title) + '</b><span>' + (b.chapter_count || 0) + ' 章 · ' + esc(b.status || '连载') + ' · ' + heat(b.views || 0) + ' 阅读</span></div>'
      + '<div class="acts">'
      + '<button data-ch="' + b.id + '">章节</button>'
      + '<button data-ed="' + b.id + '">编辑</button>'
      + '<button class="danger" data-del="' + b.id + '">删除</button>'
      + '</div></div>').join('') + '</div>'
      : '<div class="empty">还没有书，点右上角「＋ 新建书」开始上架</div>')
    + '<div class="mb-foot"><button class="set-btn ghost" id="mbBack">返回我的</button></div>';
  document.getElementById('mbNew').onclick = () => openBookForm(0);
  document.getElementById('mbBack').onclick = () => go('#/mine');
  view.querySelectorAll('[data-ch]').forEach(b => b.onclick = () => openBookChapters(Number(b.getAttribute('data-ch'))));
  view.querySelectorAll('[data-ed]').forEach(b => b.onclick = () => openBookForm(Number(b.getAttribute('data-ed'))));
  view.querySelectorAll('[data-del]').forEach(b => b.onclick = async () => {
    const id = Number(b.getAttribute('data-del'));
    const m = openSheet('删除确认', '<div class="set-note">删除后这本书和它的章节、评论都会消失，不能恢复。</div>'
      + '<button class="set-btn" id="mbDelOk" style="background:#e64c3c">确认删除</button>');
    m.querySelector('#mbDelOk').onclick = async () => {
      try { await api('/api/user/books/' + id, { method: 'DELETE' }); closeSheet(); toast('已删除'); renderMyBooks(); }
      catch (e) { toast('删除失败'); }
    };
  });
}

async function openBookForm(bookId) {
  if (!uTok()) { openAuth('login'); return; }
  await loadUser();
  if (!isAuthor()) { toast('读者账号没有上传权限，请注册作者账号'); return; }
  let b = { title: '', author: '', intro: '', cover: '', status: '连载' };
  if (bookId) {
    try { const d = await api('/api/books/' + bookId); b = d.book || b; } catch (e) { toast('读取失败'); return; }
  }
  const m = openSheet(bookId ? '编辑书籍' : '新建书籍',
    '<input class="set-in" id="bfTitle" placeholder="书名" value="' + esc(b.title || '') + '">'
    + '<input class="set-in" id="bfAuthor" placeholder="作者（默认用你的昵称）" value="' + esc(b.author || '') + '">'
    + '<input class="set-in" id="bfCover" placeholder="封面图片地址（可留空）" value="' + esc(b.cover || '') + '">'
    + '<textarea class="set-in" id="bfIntro" placeholder="简介（可留空）" style="min-height:90px">' + esc(b.intro || '') + '</textarea>'
    + '<button class="set-btn" id="bfSave">' + (bookId ? '保存修改' : '创建') + '</button>'
    + '<div class="set-note">创建后可在「章节」里一次性粘贴整本书，系统按「第 X 章」自动分章。</div>');
  m.querySelector('#bfSave').onclick = async () => {
    const body = {
      title: (document.getElementById('bfTitle').value || '').trim(),
      author: (document.getElementById('bfAuthor').value || '').trim(),
      cover: (document.getElementById('bfCover').value || '').trim(),
      intro: (document.getElementById('bfIntro').value || '').trim(),
      category_id: 0, status: '连载'
    };
    if (!body.title) return toast('书名不能为空');
    try {
      if (bookId) await api('/api/user/books/' + bookId, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      else await api('/api/user/books', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      closeSheet(); toast(bookId ? '已保存' : '已创建，去「章节」粘贴正文吧');
      if (location.hash.indexOf('#/mybooks') >= 0) renderMyBooks();
    } catch (e) { toast('保存失败，请重试'); }
  };
}

async function openBookChapters(bookId) {
  if (!uTok()) { openAuth('login'); return; }
  await loadUser();
  if (!isAuthor()) { toast('读者账号没有上传权限，请注册作者账号'); return; }
  let chs = [];
  try { const d = await api('/api/books/' + bookId); chs = d.chapters || []; } catch (e) { toast('读取失败'); return; }
  const list = chs.length
    ? chs.map(c => '<div class="bm-bm"><b>' + esc(c.title) + '</b><button class="bm-x" data-dc="' + c.id + '">×</button></div>').join('')
    : '<div class="set-note">还没有章节，下面粘贴正文即可。</div>';
  const m = openSheet('章节管理 · ' + chs.length + ' 章',
    '<textarea class="set-in" id="bcText" placeholder="把整本正文粘贴进来，按「第 X 章」自动分章；没有章节标题就当成一章" style="min-height:150px"></textarea>'
    + '<div class="set-note" style="margin:6px 0 0">定时发布（可留空，立即发布）</div>'
    + '<input class="set-in" id="bcPub" type="datetime-local">'
    + '<button class="set-btn" id="bcAdd">解析并添加</button>'
    + '<div class="set-hd-sub" style="margin-top:14px">已有章节</div>'
    + '<div class="bm-bms">' + list + '</div>');
  m.querySelector('#bcAdd').onclick = async () => {
    const t = (document.getElementById('bcText').value || '').trim();
    if (!t) return toast('先粘贴正文');
    try {
      const pv = (document.getElementById('bcPub').value || '').trim().replace('T', ' ').slice(0, 16);
      const r = await api('/api/user/books/' + bookId + '/chapters/bulk', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: t, publish_at: pv }) });
      closeSheet(); toast('已添加 ' + (r.count || 0) + ' 章'); openBookChapters(bookId);
    } catch (e) { toast('添加失败'); }
  };
  m.querySelectorAll('[data-dc]').forEach(b => b.onclick = async () => {
    try { await api('/api/user/chapters/' + b.getAttribute('data-dc'), { method: 'DELETE' }); closeSheet(); openBookChapters(bookId); }
    catch (e) { toast('删除失败'); }
  });
}

// ---------- 评论 ----------
const cmItemHtml = x => '<div class="cm-item">'
  + '<div class="cm-ava">' + esc((x.nickname || '书友').slice(0, 1)) + '</div>'
  + '<div class="cm-body"><div class="cm-who">' + (x.pinned ? '<b class="cm-pin">📌 置顶</b>' : '') + '<b>' + esc(x.nickname || '书友') + '</b><span>' + esc((x.created_at || '').slice(5, 16)) + '</span></div>'
  + '<div class="cm-txt">' + esc(x.content) + '</div>'
  + '<div class="cm-acts"><button class="cm-like' + (x.liked ? ' on' : '') + '" data-lk="' + x.id + '">♥ ' + (x.likes || 0) + '</button>'
  + '<button class="cm-rep" data-rp="' + x.id + '">回复' + (x.reply_count ? ' ' + x.reply_count : '') + '</button>'
  + '<button class="cm-rep" data-rp2="' + x.id + '">举报</button></div>'
  + '<div class="cm-replies" data-rl="' + x.id + '" style="display:none"></div>'
  + '</div></div>';

function bindCm(box) {
  if (!box) return;
  box.querySelectorAll('[data-lk]').forEach(b => {
    b.onclick = async () => {
      try {
        const r = await api('/api/comments/' + b.getAttribute('data-lk') + '/like', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ device: getDevice() }) });
        b.textContent = '♥ ' + (r.likes || 0);
        b.classList.toggle('on', !!r.liked);
      } catch (e) { toast('操作失败'); }
    };
  });
  box.querySelectorAll('[data-rp]').forEach(b => {
    b.onclick = async () => {
      const cid = b.getAttribute('data-rp');
      const holder = box.querySelector('[data-rl="' + cid + '"]');
      if (!holder) return;
      if (holder.style.display !== 'none') { holder.style.display = 'none'; return; }
      holder.style.display = 'block';
      holder.innerHTML = '<div class="cm-empty">加载中…</div>';
      try {
        const r = await api('/api/comments/' + cid + '/replies');
        const items = r.items || [];
        const first = items.slice(0, 3).map(x => '<div class="cm-reply"><b>' + esc(x.nickname || '书友') + '</b>：' + esc(x.content) + '</div>').join('');
        const rest = items.slice(3).map(x => '<div class="cm-reply"><b>' + esc(x.nickname || '书友') + '</b>：' + esc(x.content) + '</div>').join('');
        const more = items.length > 3 ? '<button class="cm-more" data-more="' + cid + '">展开其余 ' + (items.length - 3) + ' 条回复⌄</button>' : '';
        holder.innerHTML = (first || '<div class="cm-empty">还没有回复</div>') + more
          + (rest ? '<div class="cm-rest" id="rpRest' + cid + '" style="display:none">' + rest + '</div>' : '')
          + '<div class="cm-write" style="margin-top:8px"><input class="cm-in" id="rpIn' + cid + '" placeholder="回复这条…" maxlength="200"><button class="cm-send" id="rpGo' + cid + '">回复</button></div>';
        const moreBtn = holder.querySelector('[data-more]');
        if (moreBtn) moreBtn.onclick = () => {
          const box2 = holder.querySelector('#rpRest' + cid);
          if (!box2) return;
          const open = box2.style.display !== 'none';
          box2.style.display = open ? 'none' : 'block';
          moreBtn.textContent = open ? '展开其余 ' + (items.length - 3) + ' 条回复⌄' : '收起回复⌃';
        };
        holder.querySelector('#rpGo' + cid).onclick = async () => {
          const txt = holder.querySelector('#rpIn' + cid).value.trim();
          if (!txt) return toast('写点内容');
          try {
            await api('/api/comments/' + cid + '/reply', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ book: 0, content: txt, device: getDevice() }) });
            toast('回复成功'); holder.style.display = 'none'; b.click();
          } catch (e) { toast('回复失败'); }
        };
      } catch (e) { holder.innerHTML = '<div class="cm-empty">加载失败</div>'; }
    };
  });
  box.querySelectorAll('[data-rp2]').forEach(b => {
    b.onclick = async () => {
      try { const r = await api('/api/comments/' + b.getAttribute('data-rp2') + '/report', { method: 'POST' }); toast(r.hidden ? '已举报，该评论已自动隐藏' : '已举报，站长会处理'); }
      catch (e) { toast('操作失败'); }
    };
  });
}

async function loadComments(box, book, chapter, limit, sort, para) {
  if (!box) return;
  try {
    const d = await api('/api/comments?book=' + book + '&chapter=' + (chapter || 0) + '&limit=' + (limit || 20)
      + '&sort=' + (sort || 'new') + '&para=' + (para || 0) + '&device=' + encodeURIComponent(getDevice()));
    const items = d.items || [];
    box.innerHTML = items.length ? items.map(cmItemHtml).join('')
      : '<div class="cm-empty">还没有评论，来抢第一条</div>';
    bindCm(box);
    const cnt = document.getElementById('cmCount');
    if (cnt) cnt.textContent = (d.total || 0) + ' 条';
  } catch (e) { box.innerHTML = '<div class="cm-empty">评论加载失败</div>'; }
}

async function sendComment(book, chapter, inputEl) {
  const el = inputEl || document.getElementById('cmInput');
  const text = (el && el.value || '').trim();
  if (!text) return toast('说点什么吧');
  try {
    await api('/api/comments', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ book: book, chapter: chapter || 0, content: text, device: getDevice() })
    });
    el.value = '';
    toast('评论已发布');
    const list = document.getElementById('cmList');
    if (list) loadComments(list, book, 0, 3);
    else openBookComments(book, chapter);
  } catch (e) {
    toast(e.message === 'HTTP 429' ? '发得太快了，等一会儿再发' : '发布失败');
  }
}

async function openBookComments(book, chapter) {
  let sort = 'new';
  const m = openSheet('全部评论',
    '<div class="cm-sort" id="cmSort"><span class="on" data-s="new">最新</span><span data-s="hot">最热</span></div>'
    + '<div class="cm-write" style="margin-top:0">'
    + '<input id="cmAllInput" class="cm-in" placeholder="说点什么…" maxlength="300">'
    + '<button class="cm-send" id="cmAllSend">发送</button></div>'
    + '<div id="cmAllBox" class="cm-list"></div>');
  const box = document.getElementById('cmAllBox');
  loadComments(box, book, chapter || 0, 30, sort);
  m.querySelectorAll('#cmSort span').forEach(sp => {
    sp.onclick = () => {
      m.querySelectorAll('#cmSort span').forEach(x => x.classList.remove('on'));
      sp.classList.add('on'); sort = sp.getAttribute('data-s');
      loadComments(box, book, chapter || 0, 30, sort);
    };
  });
  m.querySelector('#cmAllSend').onclick = () => sendComment(book, chapter || 0, document.getElementById('cmAllInput'));
}

function openTocSheet(bookId, curCid) {
  let off = 0, total = 0, loading = false, done = false;
  const m = openSheet('目录',
    '<div class="toc-hd" id="tocHd">加载中…</div><div class="toc-list" id="tocBox"></div>');
  const box = document.getElementById('tocBox');
  const add = list => {
    list.forEach(c => {
      const a = document.createElement('a');
      a.className = 'chapter-item' + (Number(c.id) === Number(curCid) ? ' cur' : '');
      a.href = '#/read/' + c.id;
      a.innerHTML = `<span>${esc(c.title)}</span><span class="n">${c.idx}</span>`;
      a.onclick = e => { e.preventDefault(); closeSheet(); goRead(c.id); };
      box.appendChild(a);
    });
  };
  const load = async () => {
    if (loading || done) return;
    loading = true;
    let first = true;
    try {
      // 一次性把所有章节取完，不再让用户点「加载更多」
      while (!done) {
        const d = await api('/api/books/' + bookId + '/toc?offset=' + off + '&limit=200');
        total = d.total || 0;
        const items = d.items || [];
        document.getElementById('tocHd').textContent = '共 ' + total + ' 章' + (done ? '' : '（加载 ' + (off + items.length) + '/' + total + '）');
        add(items);
        off += items.length;
        done = !d.has_more || !items.length;
        if (first && items.length) {
          first = false;
          const cur = box.querySelector('.cur');
          if (cur) setTimeout(() => { try { cur.scrollIntoView({ block: 'center' }); } catch (e) { } }, 60);
        }
      }
      document.getElementById('tocHd').textContent = '共 ' + total + ' 章';
    } catch (e) { toast('目录加载失败'); }
    loading = false;
  };
  load();
}

function openParaComments(book, chapter, pi, text) {
  const para = Number(pi) + 1;
  const m = openSheet('这一段的书友评论',
    '<div class="pa-quote">' + esc(String(text || '').slice(0, 100)) + (String(text || '').length > 100 ? '…' : '') + '</div>'
    + '<button class="pa-listen" id="paListen">🎧 从这一段开始听</button>'
    + '<button class="pa-note" id="paCopy">📋 复制这一段文字</button>'
    + '<button class="pa-note" id="paNote">✎ 划线并记笔记</button>'
    + '<div id="paNoteBox" style="display:none"><textarea id="paNoteIn" class="set-in" rows="3" placeholder="写点笔记，比如这句的感受、伏笔…"></textarea><button class="set-btn" id="paNoteSave">保存笔记</button></div>'
    + '<div class="cm-write" style="margin-top:8px">'
    + '<input id="paIn" class="cm-in" placeholder="就这一段说点什么…" maxlength="200">'
    + '<button class="cm-send" id="paSend">发送</button></div>'
    + '<div id="paBox" class="cm-list"></div>');
  m.classList.add('full');
  const box = document.getElementById('paBox');
  loadComments(box, book, chapter, 30, 'new', para);
  const paListen = m.querySelector('#paListen');
  if (paListen) paListen.onclick = () => { closeSheet(); startTtsAtPara(Number(pi)); };
  const paCopy = m.querySelector('#paCopy');
  if (paCopy) paCopy.onclick = () => {
    const txt = String(text || (rd.paras && rd.paras[Number(pi)]) || '').trim();
    if (!txt) return toast('这段没有文字');
    try { navigator.clipboard.writeText(txt); toast('已复制这一段'); }
    catch (e) { toast('复制失败，长按文字手动复制'); }
  };
  const paNote = m.querySelector('#paNote');
  const paNoteBox = m.querySelector('#paNoteBox');
  const paNoteIn = m.querySelector('#paNoteIn');
  if (paNote) paNote.onclick = () => {
    const old = rdNotes[para];
    paNoteBox.style.display = 'block';
    paNoteIn.value = (old && old.note) || '';
    paNoteIn.focus();
  };
  m.querySelector('#paNoteSave').onclick = async () => {
    const txt = (paNoteIn.value || '').trim();
    if (!txt) return toast('写点内容再保存');
    try {
      await api('/api/notes', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ book: book, chapter: chapter, para: para, text: String(text || '').slice(0, 120), note: txt })
      });
      rdNotes[para] = Object.assign(rdNotes[para] || {}, { para: para, note: txt });
      markNotes();
      toast('笔记已保存');
      closeSheet();
    } catch (e) { toast('保存失败'); }
  };
  m.querySelector('#paSend').onclick = async () => {
    const txt = (document.getElementById('paIn').value || '').trim();
    if (!txt) return toast('写点内容');
    try {
      await api('/api/comments', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ book: book, chapter: chapter, para: para, content: txt, device: getDevice() }) });
      document.getElementById('paIn').value = '';
      toast('段评已发布');
      rd.pc = rd.pc || {}; rd.pc[para - 1] = (rd.pc[para - 1] || 0) + 1;
      rdRenderPage();
      loadComments(box, book, chapter, 30, 'new', para);
    } catch (e) { toast(e.message === 'HTTP 429' ? '发得太快了，等一会儿' : '发布失败'); }
  };
}

function openChapterComments(book, chapter, title) {
  const m = openSheet('本章说 · ' + (title || ''),
    '<div class="cm-write" style="margin-top:0">'
    + '<input id="ccInput" class="cm-in" placeholder="这一章写点什么…" maxlength="300">'
    + '<button class="cm-send" id="ccSend">发送</button></div>'
    + '<div id="ccBox" class="cm-list"></div>');
  const box = document.getElementById('ccBox');
  loadComments(box, book, chapter || 0, 30);
  m.querySelector('#ccSend').onclick = async () => {
    const txt = (document.getElementById('ccInput').value || '').trim();
    if (!txt) return toast('说点什么吧');
    try {
      await api('/api/comments', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ book: book, chapter: chapter || 0, content: txt, device: getDevice() }) });
      document.getElementById('ccInput').value = '';
      toast('已发布'); loadComments(box, book, chapter || 0, 30);
    } catch (e) { toast('发布失败'); }
  };
}

// ---------- 1.6.19：封面代理 / 榜单 / 书单 / 猜你喜欢 / 分享海报 ----------
const WEBP_OK = (() => { try { return document.createElement('canvas').toDataURL('image/webp').indexOf('data:image/webp') === 0; } catch (e) { return false; } })();
const coverThumb = u => u ? ('/api/cover?u=' + encodeURIComponent(u) + '&w=300' + (WEBP_OK ? '&fmt=webp' : '')) : '';

async function loadLikeRow(b) {
  const card = document.getElementById('likeCard');
  const row = document.getElementById('likeRow');
  if (!card || !row) return;
  try {
    const d = await api('/api/books?size=8' + (b.category_id ? '&category_id=' + b.category_id : ''));
    const items = (d.items || []).filter(x => Number(x.id) !== Number(b.id)).slice(0, 6);
    if (!items.length) return;
    row.innerHTML = items.map(x => `<a class="like-item" href="#/book/${x.id}">
      <div class="cv">${x.cover ? `<img src="${esc(coverThumb(x.cover))}" alt="">` : `<span class="ph">${esc((x.title || '').slice(0, 4))}</span>`}</div>
      <div class="t">${esc(x.title)}</div></a>`).join('');
    card.style.display = '';
  } catch (e) { }
}

async function renderRank() {
  const tabs = [['hot', '人气榜'], ['new', '最新上架'], ['done', '完结榜'], ['top', '评分榜'], ['rising', '飙升榜']];
  let type = window.__rankType || 'hot';
  const load = async () => {
    const d = await api('/api/rank?type=' + type + '&limit=20');
    const items = d.items || [];
    document.getElementById('rankList').innerHTML = items.length
      ? items.map((x, i) => `<a class="rank-item" href="#/book/${x.id}">
          <span class="rk${i < 3 ? ' top' : ''}">${i + 1}</span>
          <div class="cv">${x.cover ? `<img src="${esc(coverThumb(x.cover))}" alt="">` : `<span class="ph">${esc((x.title || '').slice(0, 3))}</span>`}</div>
          <div class="meta"><b>${esc(x.title)}</b><span>${esc(x.author || '佚名')} · ${x.chapter_count || 0}章${x.status === '完结' ? ' · 完结' : ''}</span>
          <span class="hint">${x.rating ? x.rating + '分 · ' + (x.rating_count || 0) + '人评' : heat(x.views)}</span></div></a>`).join('')
      : '<div class="empty">还没有书</div>';
  };
  view.innerHTML = `<div class="rk-tabs">${tabs.map(t => `<span class="${t[0] === type ? 'on' : ''}" data-t="${t[0]}">${t[1]}</span>`).join('')}</div><div id="rankList" class="rank-list"></div>`;
  view.querySelectorAll('[data-t]').forEach(sp => sp.onclick = () => {
    type = sp.getAttribute('data-t'); window.__rankType = type;
    view.querySelectorAll('[data-t]').forEach(x => x.classList.toggle('on', x === sp));
    load();
  });
  await load();
}

async function renderCollections() {
  const d = await api('/api/collections');
  const items = d.items || [];
  view.innerHTML = items.length ? items.map(c => `<a class="coll-card" href="#/collection/${c.id}">
      <div class="coll-hd"><b>${esc(c.title)}</b><span>${c.n || 0} 本</span></div>
      <div class="coll-intro">${esc(c.intro || '')}</div></a>`).join('')
    : '<div class="empty"><b>还没有书单</b>后台「书单」里建一个，这里就会出现</div>';
}

async function renderCollection(cid) {
  headerBack('书单');
  const d = await api('/api/collections/' + cid);
  const c = d.collection || {}, items = d.items || [];
  view.innerHTML = `<div class="card"><b style="font-size:16px">${esc(c.title || '')}</b>
      <div class="coll-intro">${esc(c.intro || '')}</div></div>
    <div class="card list">${items.length ? items.map(rowCard).join('') : '<div class="empty">这个书单还没加书</div>'}</div>`;
}

function openShareSheet(b) {
  const m = openSheet('分享这本书',
    '<div id="posterBox" style="text-align:center"></div>'
    + '<div class="set-chips" style="margin-top:10px"><button class="set-chip on" id="pvSave">保存海报</button><button class="set-chip" id="pvCopy">复制链接</button></div>'
    + '<div class="set-note">海报可直接发微信/群里，别人扫码点开就是这本书。</div>');
  const link = location.origin + '/#/book/' + b.id;
  drawPoster(b).then(url => {
    const box = document.getElementById('posterBox');
    if (!box) return;
    box.innerHTML = `<img src="${url}" style="width:100%;max-width:300px;border-radius:10px;box-shadow:0 6px 18px rgba(0,0,0,.12)">`;
  }).catch(() => { });
  m.querySelector('#pvCopy').onclick = () => {
    try { navigator.clipboard.writeText(b.title + ' ' + link); toast('链接已复制'); } catch (e) { toast(link); }
  };
  m.querySelector('#pvSave').onclick = async () => {
    try {
      const url = await drawPoster(b);
      const a = document.createElement('a');
      a.href = url; a.download = (b.title || 'book') + '.png'; a.click();
      toast('已保存到相册/下载');
    } catch (e) { toast('保存失败，可长按图片保存'); }
  };
}

function drawPoster(b) {
  return new Promise((resolve, reject) => {
    const W = 400, H = 560;
    const cv = document.createElement('canvas');
    cv.width = W * 2; cv.height = H * 2;
    const ctx = cv.getContext('2d');
    ctx.scale(2, 2);
    ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, W, H);
    const g = ctx.createLinearGradient(0, 0, 0, 190);
    g.addColorStop(0, '#ffb08a'); g.addColorStop(1, '#ff7a45');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, 190);
    const after = () => {
      ctx.fillStyle = '#1f1f24';
      ctx.font = 'bold 24px system-ui';
      const title = String(b.title || '').slice(0, 12);
      ctx.fillText(title, 28, 250);
      ctx.font = '14px system-ui'; ctx.fillStyle = '#8f8f99';
      ctx.fillText((b.author || '佚名') + ' · ' + (b.status || '连载'), 28, 278);
      ctx.fillStyle = '#3a3a42'; ctx.font = '13px system-ui';
      const intro = String(b.intro || '暂无简介');
      let line = '', y = 312;
      for (const ch of intro) {
        if (ctx.measureText(line + ch).width > W - 56) { ctx.fillText(line, 28, y); y += 22; line = ''; if (y > 420) break; }
        line += ch;
      }
      if (line && y <= 420) ctx.fillText(line, 28, y);
      ctx.fillStyle = '#fff'; ctx.fillRect(0, H - 72, W, 72);
      ctx.fillStyle = '#ff5a2c'; ctx.font = 'bold 15px system-ui';
      ctx.fillText(site.site_name || '星空书城', 28, H - 40);
      ctx.fillStyle = '#a8a8b2'; ctx.font = '12px system-ui';
      ctx.fillText('扫码或点链接直接看 · ' + location.host, 28, H - 20);
      if (b.cover) {
        const im = new Image();
        im.onload = () => {
          const ratio = Math.min(120 / im.width, 160 / im.height);
          ctx.drawImage(im, 28, 40, im.width * ratio, im.height * ratio);
          resolve(cv.toDataURL('image/png'));
        };
        im.onerror = () => resolve(cv.toDataURL('image/png'));
        im.src = coverThumb(b.cover);
      } else resolve(cv.toDataURL('image/png'));
    };
    after();
  });
}

// ---------- 离线书架（APK 断网时） ----------
function renderOfflineShelf() {
  header.style.display = 'none';
  const books = offAll();
  const dl = () => {
    const total = books.reduce((a, b) => a + ((b.chapters || []).reduce((x, c) => x + (c.content || '').length, 0)), 0);
    return total > 1048576 ? (total / 1048576).toFixed(1) + ' MB' : Math.round(total / 1024) + ' KB';
  };
  if (!books.length) {
    view.innerHTML = '<div class="empty">离线书库还是空的<br><br>联网时打开一本书，点右上角 ⤓ 下载整本，断网后就能在这里看</div>';
    return;
  }
  view.innerHTML = `
    <div class="sec-hd"><b>离线书库</b><span>${books.length} 本 · ${dl()}</span></div>
    <div class="big-grid">${books.map(b => {
      const chs = b.chapters || [];
      return `<div class="bk-card" data-b="${b.bookId}">
        <div class="bk-cover" style="background:${coverBg(b.title)}">${esc((b.title || '书')[0])}</div>
        <div class="bk-name">${esc(b.title)}</div>
        <div class="bk-sub">${esc(b.author || '')} · ${chs.length} 章</div>
      </div>`;
    }).join('')}</div>
    <div class="set-note" style="padding:14px">长按封面可删除已下载的书。</div>`;
  view.querySelectorAll('.bk-card').forEach(el => {
    const id = el.getAttribute('data-b');
    const b = books.find(x => String(x.bookId) === String(id));
    const open = () => { const chs = (b && b.chapters) || []; if (!chs.length) return toast('这本书没有章节'); location.hash = '#/read/' + chs[0].id; };
    el.onclick = open;
    let tm = 0;
    el.addEventListener('touchstart', () => { tm = setTimeout(() => {
      openSheet('删除离线书籍', `<div class="set-note">《${esc(b.title)}》已下载 ${((b.chapters) || []).length} 章，删除后断网就看不了了。</div>
        <button class="set-btn danger" id="offDel">删除这本书</button>`).querySelector('#offDel').onclick = () => {
        offStore.del(b.bookId);__offBooks = null; closeSheet(); toast('已删除'); renderOfflineShelf();
      };
    }, 500); }, { passive: true });
    el.addEventListener('touchend', () => clearTimeout(tm));
  });
}

window.renderMyBooks = renderMyBooks;
window.openAuth = openAuth;
window.openUserCenter = openUserCenter;
window.openBookComments = openBookComments;
window.openBookForm = openBookForm;
window.openBookChapters = openBookChapters;

// 锁屏/通知栏 MediaSession 回调
window.ttsPause = () => { if (tts.playing) stopTts(); };
window.ttsNextLine = () => { if (!tts.playing || !tts.own) return; tts.own.idx = Math.min(tts.own.lines.length - 1, tts.own.idx + 1); speakCurrent(); };
window.ttsPrevLine = () => { if (!tts.playing || !tts.own) return; tts.own.idx = Math.max(0, tts.own.idx - 1); speakCurrent(); };
window.ttsStop = () => { if (tts.playing) stopTts(); };
window.ttsResume = () => { if (!tts.playing) listenFromHere(); };
window.onVolumePage = d => { if (!document.body.classList.contains('reading') || !rd || !rd.pages) return; if (document.getElementById('setMask')) return; rdTurn(Number(d) || 1); };

(async function boot() {
  restoreReaderPrefs();
  persistReaderPrefs();
  applyLook();
  applyFontFam();
  applyReaderLook();
  // 提前预热系统 TTS，点听书时不再等 1-2 秒
  try { if (window.AndroidTTS && window.AndroidTTS.warmup) window.AndroidTTS.warmup(); } catch (e) { }
  applyTheme();
  if (OFFLINE) {
    document.title = '星空书城 · 离线';
    window.addEventListener('hashchange', route);
    await route();
    return;
  }
  try { matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { if (getTheme() === 'auto') applyTheme(); }); } catch (e) { }
  setInterval(() => { if (localStorage.getItem('novel:nightAuto') === '1') applyTheme(); }, 60000);
  try { site = await api('/api/site'); } catch (e) { }
  if (site.site_name) document.title = site.site_name;

  bindHomeTabRefresh();
  window.addEventListener('hashchange', route);
  await route();
  checkPushNotify();
})();
