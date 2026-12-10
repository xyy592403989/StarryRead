/* 星空书城：基础工具与本地存储（1.15.0 从 app.js 拆出） */
const view = document.getElementById('view');
const header = document.getElementById('hdr');
let site = { site_name: '星空书城' };
let hotText = '搜书名、作者或关键词';

const coverBg = t => {
  const p = ['#f2b3c4', '#b7d7f0', '#c9e4c5', '#f7dcb9', '#d9c7ef', '#f0c9b9', '#bfe0dd'];
  const s = String(t || '书');
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 9973;
  return p[h % p.length];
};

const esc = s => String(s == null ? '' : s)
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;');

const OFFLINE = (function () { try { return location.protocol === 'file:' || location.search.indexOf('offline=1') >= 0; } catch (e) { return false; } })();

const offStore = {
  ok: () => { try { return !!(window.AndroidStore && window.AndroidStore.listBooks); } catch (e) { return false; } },
  list: () => { try { return JSON.parse(window.AndroidStore.listBooks() || '[]'); } catch (e) { return []; } },
  book: id => {
    try {
      const raw = window.AndroidStore.getBook(String(id));
      if (!raw) return null;
      return JSON.parse(raw);
    } catch (e) { return null; }
  },
  save: obj => { try { return window.AndroidStore.saveBook(JSON.stringify(obj)); } catch (e) { return false; } },
  del: id => { try { return window.AndroidStore.delBook(String(id)); } catch (e) { return false; } },
  has: id => { try { return window.AndroidStore.hasBook(String(id)); } catch (e) { return false; } }
};

let __offBooks = null;
function offAll() {
  if (__offBooks) return __offBooks;
  __offBooks = [];
  offStore.list().forEach(m => {
    const b = offStore.book(m.bookId);
    if (b) __offBooks.push(b);
  });
  return __offBooks;
}

function offApi(path) {
  const clean = path.split('?')[0];
  if (clean === '/api/site') return { site_name: '星空书城 · 离线', offline: 1 };
  if (clean === '/api/hot_words' || clean === '/api/search/suggest') return { items: [] };
  if (clean.indexOf('/api/books/') === 0 && clean.endsWith('/full')) {
    const id = clean.split('/')[3];
    const b = offStore.book(id);
    if (!b) throw new Error('离线书库没有这本书');
    return { book: { id: b.bookId, title: b.title, author: b.author, cover: b.cover || '' }, chapters: b.chapters || [] };
  }
  if (clean.indexOf('/api/books/') === 0 && clean.endsWith('/toc')) {
    const id = clean.split('/')[3];
    const b = offStore.book(id);
    if (!b) throw new Error('离线书库没有这本书');
    const items = (b.chapters || []).map((c, i) => ({ id: c.id, idx: c.idx || i + 1, title: c.title }));
    return { total: items.length, items: items, has_more: false };
  }
  if (clean.indexOf('/api/chapters/') === 0) {
    const cid = Number(clean.split('/')[3]);
    for (const b of offAll()) {
      const chs = b.chapters || [];
      const i = chs.findIndex(c => Number(c.id) === cid);
      if (i >= 0) {
        const c = chs[i];
        return {
          chapter: { id: c.id, idx: c.idx || i + 1, title: c.title, content: c.content, book_id: b.bookId },
          book: { id: b.bookId, title: b.title, author: b.author, cover: b.cover || '' },
          prev_id: i > 0 ? chs[i - 1].id : null,
          next_id: i < chs.length - 1 ? chs[i + 1].id : null
        };
      }
    }
    throw new Error('离线书库没有这一章');
  }
  if (clean.indexOf('/api/comments') === 0) return { items: [], total: 0 };
  if (clean.indexOf('/api/books/') === 0) {
    const id = clean.split('/')[3];
    const b = offStore.book(id);
    if (!b) throw new Error('离线书库没有这本书');
    const chapters = (b.chapters || []).map((c, i) => ({ id: c.id, idx: c.idx || i + 1, title: c.title }));
    return { id: Number(b.bookId), title: b.title, author: b.author, cover: b.cover || '', intro: '',
      tags: [], chapter_total: chapters.length, chapters: chapters, score: 0 };
  }
  if (clean === '/api/books') {
    const items = offAll().map(b => ({ id: Number(b.bookId), title: b.title, author: b.author, cover: b.cover || '', intro: '' }));
    return { items: items, total: items.length, has_more: false };
  }
  throw new Error('离线模式暂不支持这个操作');
}

const api = async (path, opt) => {
  if (OFFLINE) return offApi(path);
  opt = opt || {};
  const tk = (() => { try { return localStorage.getItem('user:token') || ''; } catch (e) { return ''; } })();
  if (tk) opt.headers = Object.assign({}, opt.headers || {}, { 'X-User-Token': tk });
  opt.headers = Object.assign({}, opt.headers || {}, { 'X-Device': getDevice() });
  // JSON 字符串 body 自动补 Content-Type；FormData 等不要乱设，否则浏览器会丢 boundary
  if (typeof opt.body === 'string' && !opt.headers['Content-Type'] && !opt.headers['content-type']) {
    opt.headers['Content-Type'] = 'application/json';
  }
  const ctrl = window.AbortController ? new AbortController() : null;
  let timer = 0;
  if (ctrl && !opt.signal) {
    opt.signal = ctrl.signal;
    timer = setTimeout(() => { try { ctrl.abort(); } catch (e) { } }, 30000);
  }
  try {
    const r = await fetch(path, opt);
    if (!r.ok) {
      let data = {};
      try { data = await r.json(); } catch (e) { }
      const err = new Error(data.detail || data.error || ('HTTP ' + r.status));
      err.status = r.status;
      err.detail = data.detail || data.error || err.message;
      throw err;
    }
    return await r.json();
  } catch (e) {
    if (e && e.name === 'AbortError') throw new Error('网络超时，请重试');
    throw e;
  } finally {
    if (timer) clearTimeout(timer);
  }
};

function track(kind, book, chapter) {
  if (OFFLINE) return;
  try {
    fetch('/api/event', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Device': getDevice() },
      body: JSON.stringify({ kind: kind, book: Number(book) || 0, chapter: Number(chapter) || 0, device: getDevice() }),
      keepalive: true
    }).catch(() => { });
  } catch (e) { }
}

function checkPushNotify() {
  try {
    if (window.UiNative && window.UiNative.askNotifyPermission) window.UiNative.askNotifyPermission();
  } catch (e) { }
  if (!uTok() || !window.UiNative || !window.UiNative.notifyUpdate) return;
  const today = new Date().toISOString().slice(0, 10);
  if ((localStorage.getItem('novel:pushAt') || '') === today) return;
  api('/api/follow/updates').then(d => {
    const n = Number(d.count || 0);
    if (n > 0) {
      const total = (d.items || []).reduce((a, x) => a + Math.max(0, (x.chapter_count || 0) - (x.last_ch || 0)), 0);
      try { window.UiNative.notifyUpdate('追更更新', n + ' 本书有新章节，共 ' + total + ' 章'); } catch (e) { }
    }
    localStorage.setItem('novel:pushAt', today);
  }).catch(() => { });
}

const toast = msg => {
  const d = document.createElement('div');
  d.className = 'toast'; d.textContent = msg;
  document.body.appendChild(d);
  setTimeout(() => d.remove(), 1700);
};

const heat = n => {
  n = Number(n || 0);
  if (n >= 10000) return (n / 10000).toFixed(1).replace('.0', '') + '万';
  return String(n);
};

const score = b => {
  const n = (Number(b.id || 0) * 37 + Number(b.views || 0) * 7) % 20;
  return (7.4 + n / 10).toFixed(1);
};

// ---------- 本地存储 ----------
const SHELF_KEY = 'novel:shelf';
const HIST_KEY = 'novel:history';
const readJSON = k => { try { return JSON.parse(localStorage.getItem(k) || '[]') || []; } catch (e) { return []; } };
const writeJSON = (k, v) => localStorage.setItem(k, JSON.stringify(v));

const getShelf = () => readJSON(SHELF_KEY);
const saveShelf = l => { writeJSON(SHELF_KEY, l); try { shelfCloudPush(); } catch (e) { } };
const inShelf = id => getShelf().some(b => Number(b.id) === Number(id));

// ----- 书架云同步（登录后换机合并，本地改动 1.5 秒内自动上传）-----
let __shelfPushT = 0, __shelfPullAt = 0;
function shelfCloudPush() {
  if (!uTok() || OFFLINE) return;
  clearTimeout(__shelfPushT);
  __shelfPushT = setTimeout(async () => {
    try {
      const items = getShelf().slice(0, 500).map(b => ({
        id: Number(b.id), title: b.title || '', author: b.author || '', cover: b.cover || '',
        chapter_count: Number(b.chapter_count || 0), status: b.status || ''
      }));
      await api('/api/shelf', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items }) });
    } catch (e) { }
  }, 1500);
}
async function shelfCloudPull(force) {
  if (!uTok() || OFFLINE) return;
  if (!force && Date.now() - __shelfPullAt < 30000) return;
  __shelfPullAt = Date.now();
  try {
    const d = await api('/api/shelf');
    if (!d.login || !d.items || !d.items.length) { if (d.login) shelfCloudPush(); return; }
    const local = getShelf(), map = new Map(local.map(b => [String(b.id), b]));
    d.items.forEach(it => {
      const k = String(it.id);
      if (!map.has(k)) map.set(k, { id: Number(it.id), title: it.title, author: it.author, cover: it.cover || '',
        status: it.status || '', chapter_count: it.chapter_count || 0, at: Date.now() });
    });
    writeJSON(SHELF_KEY, [...map.values()]);
    shelfCloudPush();
  } catch (e) { }
}

// ----- 设备标识 + 服务端状态（评分/书签/进度，换机也能同步）-----
const DEV_KEY = 'novel:dev';
function getDevice() {
  let d = localStorage.getItem(DEV_KEY);
  if (!d) { d = 'd' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8); localStorage.setItem(DEV_KEY, d); }
  return d;
}
const stateCache = {};
async function loadState(bookId) {
  try {
    const d = await api('/api/state?device=' + encodeURIComponent(getDevice()) + '&book=' + Number(bookId));
    stateCache[Number(bookId)] = d;
    return d;
  } catch (e) { return stateCache[Number(bookId)] || { score: 0, avg: 0, count: 0, bookmarks: [] }; }
}
function pushState(bookId, payload) {
  const body = Object.assign({ device: getDevice(), book: Number(bookId) }, payload || {});
  return api('/api/state', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
    .then(d => { stateCache[Number(bookId)] = Object.assign({}, stateCache[Number(bookId)] || {}, d); return d; })
    .catch(() => null);
}

