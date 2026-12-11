/* 星空书城：听书引擎（1.15.0 从 app.js 拆出） */
const tts = { playing: false, page: 0, idx: 0, mode: '', voice: '', follow: true, rate: 1, own: null };

const TTS_RATES = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3];

function clampRate(r) {
  r = parseFloat(r);
  if (!isFinite(r)) r = 1;
  return Math.min(3, Math.max(0.5, Math.round(r * 100) / 100));
}

try { tts.rate = clampRate(localStorage.getItem('novel:ttsRate') || 1); } catch (e) { }

function applyRate(rate) {
  tts.rate = clampRate(rate);
  try { localStorage.setItem('novel:ttsRate', String(tts.rate)); } catch (e) { }
  if (ttsAudio) { try { ttsAudio.playbackRate = serverRate(); } catch (e) { } }
  if (window.AndroidTTS && window.AndroidTTS.setRate) {
    try { window.AndroidTTS.setRate(tts.rate); } catch (e) { }
  }
}


function ttsMode() {
  const cfg0 = ttsCfg();
  if (cfg0.engine === 'edge' || cfg0.engine === 'local' || cfg0.engine === 'baidu') return 'server';
  try {
    if (window.AndroidTTS) {
      if (window.AndroidTTS.available && window.AndroidTTS.available()) return 'android';
      // 有 APK 桥但系统没装中文语音引擎 → 用服务器在线合成
      if (window.AndroidTTS.speakLine) return 'server';
    }
  } catch (e) { }
  if (window.speechSynthesis && window.SpeechSynthesisUtterance) return 'web';
  return 'server';
}

function ttsOwnLinePage() {
  const own = tts.own;
  if (!own || !own.lines || own.cid !== rd.cid) return -1;
  const line = own.lines[own.idx];
  if (!line) return -1;
  const pi = Number(line.pi);
  const txt = String(line.t || '').trim();
  let fallback = -1;
  for (let p = 0; p < (rd.sent || []).length; p++) {
    const arr = rd.sent[p] || [];
    for (let i = 0; i < arr.length; i++) {
      const x = arr[i];
      if (Number(x.pi) !== pi) continue;
      if (fallback < 0) fallback = p;
      if (!txt || String(x.t || '').trim() === txt) return p;
    }
  }
  return fallback;
}

function setPlayUI() {
  const b = document.getElementById('rdPlay');
  if (b) b.textContent = tts.playing ? '⏹ 停止听书' : '▶ 听书';
  const fp = document.getElementById('rdFloatPlay');
  if (fp) fp.textContent = tts.playing ? '停' : '听';
  const fb = document.getElementById('rdFloatBack');
  if (fb) fb.style.display = (tts.playing && !tts.follow) ? '' : 'none';
  const tbBtn = document.getElementById('rdTtsBtn');
  if (tbBtn) {
    const i = tbBtn.querySelector('i');
    if (i) i.textContent = tts.playing ? '⏸' : '▶';
    tbBtn.classList.toggle('on', !!tts.playing);
  }
  const live = document.getElementById('rdLive');
  if (live) {
    const awayChapter = !!(tts.playing && tts.own && rd.cid && tts.own.cid !== rd.cid);
    const awayPage = !!(tts.playing && !tts.follow);
    live.style.display = (awayChapter || awayPage) ? 'flex' : 'none';
    const tx = document.getElementById('rdLiveTxt');
    if (tx) {
      if (awayChapter) tx.textContent = '朗读在「' + String(tts.own.title || '另一章') + '」，你看的是「' + String(rd.ctitle || '') + '」';
      else if (awayPage) {
        const lp = ttsOwnLinePage();
        tx.textContent = lp >= 0 ? ('听书停在第 ' + (lp + 1) + ' 页，你在第 ' + (rd.page + 1) + ' 页') : '听书还在继续，你已翻到别的页';
      } else tx.textContent = '';
    }
  }
  syncTtsDock();
}

function syncTtsDock() {
  const dock = document.getElementById('ttsDock');
  if (!dock) return;
  const show = !!(tts.playing && !document.querySelector('.reader2'));
  dock.style.display = show ? 'flex' : 'none';
  if (!show) return;
  const own = tts.own || {};
  const line = own.lines && own.lines[own.idx];
  const t = document.getElementById('ttsDockTitle');
  const sub = document.getElementById('ttsDockSub');
  if (t) t.textContent = own.title || '正在听书';
  if (sub) sub.textContent = line && String(line.t || '').trim()
    ? String(line.t || '').trim().slice(0, 38)
    : '听书还在继续，点击回到阅读页';
}

function ttsOpenNow() {
  if (!tts.playing || !tts.own || !tts.own.cid) return;
  const line = tts.own.lines && tts.own.lines[tts.own.idx];
  const pg = line && Number(line.pg) >= 0 ? Number(line.pg) : -1;
  tts.follow = true;
  if (typeof goRead === 'function') goRead(tts.own.cid, false, pg);
}

function stopTts() {
  tts.playing = false;
  tts.follow = true;
  tts.own = null;
  if (window.AndroidTTS) { try { window.AndroidTTS.stop(); } catch (e) { } }
  if (window.speechSynthesis) { try { speechSynthesis.cancel(); } catch (e) { } }
  if (ttsAudio) { try { ttsAudio.pause(); } catch (e) { } }
  ttsPre = null;
  ttsQueue.length = 0;
  ttsErrKey = ''; ttsErrN = 0;
  rdHighlight(-1);
  setPlayUI();
}

function voiceList() {
  const mode = tts.mode || ttsMode();
  if (mode === 'android' && window.AndroidTTS && window.AndroidTTS.voices) {
    try {
      const raw = window.AndroidTTS.voices();
      const arr = JSON.parse(raw || '[]');
      if (arr.length) return arr.map(v => ({ n: v.n, l: v.l }));
    } catch (e) { }
  }
  if (mode === 'server') {
    return [{ n: '在线朗读·女声', l: '网络合成 标准语速' }, { n: '在线朗读·慢速', l: '网络合成 慢语速' }];
  }
  if (window.speechSynthesis) {
    return (speechSynthesis.getVoices() || []).filter(v => /zh|cmn/i.test(v.lang || ''))
      .map(v => ({ n: v.name, l: v.lang + (/female|女/i.test(v.name) ? ' 女声' : '') }));
  }
  return [];
}

function rdHighlight(i) {
  const box = document.getElementById('rdBody');
  if (!box) return;
  box.querySelectorAll('.rd-s.on').forEach(el => el.classList.remove('on'));
  if (i >= 0) {
    const el = box.querySelector('.rd-s[data-i="' + i + '"]');
    if (el) el.classList.add('on');
  }
}

function webSpeakLine(text) {
  const u = new SpeechSynthesisUtterance(text);
  u.lang = 'zh-CN'; u.rate = clampRate(tts.rate); u.pitch = 1;
  if (tts.voice) u.voice = (speechSynthesis.getVoices() || []).find(v => v.name === tts.voice) || null;
  u.onend = () => { window.__ttsLineDone && window.__ttsLineDone(); };
  u.onerror = () => { window.__ttsLineDone && window.__ttsLineDone(); };
  speechSynthesis.speak(u);
}

// 把整章正文拆成句子（带段落下标 pi），给「朗读自己的章节」用
function ttsSplitText(content) {
  const out = [];
  String(content || '').split(/\n+/).forEach((par, pi) => {
    par.split(/(?<=[。！？!?；;])/).forEach(s => {
      const t = (s || '').replace(/\s+/g, '').trim();
      if (t) out.push({ t: t, pi: pi });
    });
  });
  return out;
}

// 朗读锁定到「当前看的这一章」，之后用户翻多少章都不改变朗读进度
function ttsOwnFromReader(startPage) {
  const flat = [];
  let idx = 0;
  (rd.sent || []).forEach((pg, p) => {
    (pg || []).forEach(x => {
      if (String(x.t || '').trim()) {
        if (p < (startPage || 0)) idx++;
        flat.push({ t: x.t, pi: x.pi, pg: p });
      }
    });
  });
  tts.own = { cid: rd.cid, bookId: rd.bookId, title: rd.ctitle || '', next: rd.next || 0, lines: flat, idx: idx };
}

function ttsAdvanceChapter() {
  const own = tts.own;
  if (!own) { tts.playing = false; setPlayUI(); return; }
  if (localStorage.getItem('novel:ttsLoop') === '1' && own.lines && own.lines.length) {
    own.idx = 0; speakCurrent(); return;      // 单章循环
  }
  if (!own.next) { tts.playing = false; setPlayUI(); toast('这本书读完了'); return; }
  api('/api/chapters/' + own.next).then(d => {
    if (!tts.playing) return;
    const ch = (d && d.chapter) || {};
    const lines = ttsSplitText(ch.content);
    if (!lines.length) { tts.playing = false; setPlayUI(); toast('下一章没有正文'); return; }
    tts.own = { cid: ch.id, bookId: ch.book_id || own.bookId, title: ch.title || '', next: (d && d.next_id) || 0,
      lines: lines, idx: 0 };
    setPlayUI();
    speakCurrent();
  }).catch(() => { toast('下一章加载失败，听书已暂停'); tts.playing = false; setPlayUI(); });
}

function speakCurrent() {
  if (!tts.playing) return;
  if (tts.sleepAt && Date.now() > tts.sleepAt) {
    tts.sleepAt = 0; localStorage.setItem('novel:ttsSleep', '0');
    toast('听书定时结束，已停止');
    tts.playing = false; setPlayUI(); return;
  }
  if (!tts.own) ttsOwnFromReader(tts.page || 0);
  const own = tts.own;
  if (!own) return;
  if (own.idx >= own.lines.length) return ttsAdvanceChapter();
  const line = own.lines[own.idx];
  if (!line || !String(line.t || '').trim()) { own.idx++; return speakCurrent(); }
  // 只有正在看的就是朗读那一章，才在正文里高亮当前句
  if (own.cid === rd.cid) {
    const arr = rd.sent[rd.page] || [];
    const pos = arr.findIndex(x => Number(x.pi) === Number(line.pi) && String(x.t || '') === line.t);
    rdHighlight(pos);
  } else {
    rdHighlight(-1);
  }
  const text = line.t;
  try { syncTtsDock(); } catch (e) { }
  if (tts.mode === 'android' && window.AndroidTTS && window.AndroidTTS.speakLine) {
    try {
      const want = wantVoiceFor(text);
      if (want && want !== tts.__curV && window.AndroidTTS.setVoice) { window.AndroidTTS.setVoice(want); tts.__curV = want; }
      window.AndroidTTS.speakLine(text);
    } catch (e) { tts.playing = false; setPlayUI(); }
  } else if (tts.mode === 'server') {
    serverSpeakLine(text);
  } else {
    webSpeakLine(text);
  }
}

// 双音色：旁白/对话自动换音色（仅系统离线 TTS 生效）
function wantVoiceFor(text) {
  const dv = localStorage.getItem('novel:ttsDialogVoice') || '';
  if (!dv || tts.mode !== 'android') return '';
  const talk = /[“「『]/.test(String(text || ''));
  return talk ? dv : (tts.voice || dv);
}

// 在线朗读：服务端合成 mp3，WebView 里直接播放
let ttsAudio = null;
let ttsPre = null;
const ttsQueue = [];
function ttsSpd() {
  // 百度档位 1–7（5 为常速），Edge/本地引擎可到 15（3×），超出交给 playbackRate 补
  const maxSpd = ttsCfg().engine === 'edge' ? 15 : 7;
  return Math.min(maxSpd, Math.max(1, Math.round(5 * clampRate(tts.rate))));
}
function serverRate() {
  const spd = ttsSpd();
  return Math.min(3, Math.max(0.5, clampRate(tts.rate) / (spd / 5)));
}
function ttsCfg() {
  let e = localStorage.getItem('novel:ttsEngine') || '';
  if (!e || e === 'auto' || e === 'local') e = 'edge';
  return {
    engine: e,
    voice: localStorage.getItem('novel:ttsEdgeVoice') || '',
    model: '',
    sid: 0,
  };
}
function ttsUrl(text) {
  const c = ttsCfg();
  let u = '/api/tts?spd=' + ttsSpd() + '&t=' + encodeURIComponent(String(text).slice(0, 200));
  if (c.engine && c.engine !== 'auto') u += '&engine=' + encodeURIComponent(c.engine);
  if (c.engine === 'edge' && c.voice) u += '&voice=' + encodeURIComponent(c.voice);
  return u;
}
const TTS_CACHE_NAME = 'novel-tts-v1';
function ttsCacheWarm(text) {
  if (!('caches' in window)) return;
  const url = ttsUrl(text);
  try {
    caches.open(TTS_CACHE_NAME).then(c => c.match(url)).then(hit => {
      if (hit) return;
      return fetch(url).then(r => { if (r.ok) return caches.open(TTS_CACHE_NAME).then(c => c.put(url, r.clone())); }).catch(() => { });
    }).catch(() => { });
  } catch (e) { }
}

function ttsSpeakersUrl(model) {
  return '/api/tts/speakers?model=' + encodeURIComponent(String(model || ''));
}
async function ttsSpeakerCount(model) {
  try {
    const r = await fetch(ttsSpeakersUrl(model), { headers: { 'Accept': 'application/json' } });
    if (!r.ok) return 0;
    const d = await r.json();
    return Number(d.speakers || 0);
  } catch (e) { return 0; }
}
function ttsSidClamp(n, count) {
  const max = Math.max(0, (Number(count) || 1) - 1);
  return Math.min(max, Math.max(0, Math.round(Number(n) || 0)));
}
function setTtsSid(n) {
  localStorage.setItem('novel:ttsSid', String(Math.max(0, Math.round(Number(n) || 0))));
  ttsPre = null;
  ttsQueue.length = 0;
}

function ttsMakeAudio(text) {
  const a = new Audio();
  a.preload = 'auto';
  a.dataset.key = ttsUrl(text);
  a.src = a.dataset.key;
  try { a.load(); } catch (e) { }
  return a;
}

function ttsTakePrefetched(text) {
  const key = ttsUrl(text);
  if (ttsPre && ttsPre.dataset && ttsPre.dataset.key === key) {
    const a = ttsPre; ttsPre = null; return a;
  }
  for (let i = 0; i < ttsQueue.length; i++) {
    if (ttsQueue[i].dataset && ttsQueue[i].dataset.key === key) return ttsQueue.splice(i, 1)[0];
  }
  return null;
}

function ttsPrefetchLines(afterIdx, count) {
  const arr = (tts.own && tts.own.lines) || rd.sent[tts.page] || [];
  const keep = [];
  for (let i = 1; i <= count; i++) {
    const line = arr[afterIdx + i];
    if (!line || !String(line.t || '').trim()) continue;
    const key = ttsUrl(line.t);
    const hit = ttsQueue.find(x => x.dataset && x.dataset.key === key)
      || (ttsPre && ttsPre.dataset && ttsPre.dataset.key === key ? ttsPre : null);
    if (hit) { keep.push(hit); continue; }
    const a = ttsMakeAudio(line.t);
    keep.push(a);
  }
  ttsQueue.length = 0;
  keep.forEach(x => ttsQueue.push(x));
  ttsPre = null;
}

let ttsErrKey = '', ttsErrN = 0;
function ttsServerUrl(text) {
  const u = ttsUrl(text);
  try { return new URL(u, location.href).href; } catch (e) { return u; }
}
function ttsPreloadNextNative() {
  try {
    if (!window.AndroidTTS || !window.AndroidTTS.preloadUrl || !tts.own || !tts.own.lines) return;
    const next = tts.own.lines[tts.own.idx + 1];
    if (next && String(next.t || '').trim()) window.AndroidTTS.preloadUrl(ttsServerUrl(next.t));
  } catch (e) { }
}
function serverSpeakLine(text) {
  const t = (text || '').trim();
  if (!t) { window.__ttsLineDone(); return; }
  // APK 内用原生 MediaPlayer 播在线 mp3：息屏不会被 WebView 定时器节流
  if (window.AndroidTTS && window.AndroidTTS.playUrl) {
    try {
      const label = ((tts.own && tts.own.title) ? tts.own.title + '：' : '') + t.slice(0, 48);
      window.AndroidTTS.playUrl(ttsServerUrl(t), serverRate(), label);
      ttsPreloadNextNative();
    } catch (e) { window.__ttsLineError(); }
    return;
  }
  // 旧 APK / 浏览器：预取队列里直接拿已经解码的 Audio 对象，避免每句重新拉起/缓冲
  let a = ttsTakePrefetched(t);
  if (!a) {
    a = new Audio();
    a.src = ttsUrl(t);
  }
  if (ttsAudio && ttsAudio !== a) {
    try { ttsAudio.onended = null; ttsAudio.onerror = null; ttsAudio.pause(); } catch (e) { }
  }
  ttsAudio = a;
  try { a.pause(); a.currentTime = 0; } catch (e) { }
  a.onended = () => { if (tts.playing) window.__ttsLineDone(); };
  a.onerror = () => { if (tts.playing) window.__ttsLineError(); };
  try { a.playbackRate = serverRate(); } catch (e) { }
  const p = a.play();
  if (p && p.catch) p.catch(() => { if (tts.playing) window.__ttsLineError(); });
  // 预取后 4 句：3 个 Audio 常驻，另外用 CacheStorage 预热，弱网也能连续播
  const cur = tts.own ? tts.own.idx : tts.idx;
  ttsPrefetchLines(cur, 4);
}

window.__ttsLineDone = function () {
  if (!tts.playing) return;
  ttsErrKey = ''; ttsErrN = 0;
  if (tts.own) tts.own.idx++;
  else tts.idx++;
  speakCurrent();
};
window.__ttsDone = window.__ttsLineDone;

// 单句失败先重试 2 次；连续失败才暂停，避免“每句都失败还一路跳完整章”
window.__ttsLineError = function () {
  if (!tts.playing) return;
  const own = tts.own;
  const line = own && own.lines && own.lines[own.idx];
  const key = line ? String(line.t || '') : '';
  if (ttsErrKey === key) ttsErrN++; else { ttsErrKey = key; ttsErrN = 1; }
  if (ttsErrN > 2) {
    tts.playing = false;
    setPlayUI();
    toast('网络中断，听书已暂停');
    return;
  }
  toast('网络不稳，正在重试…');
  setTimeout(() => { if (tts.playing && key) serverSpeakLine(key); }, 800);
};

function ttsWarmup() {
  try { if (window.AndroidTTS && window.AndroidTTS.warmup) window.AndroidTTS.warmup(); } catch (e) { }
}

function startTts(fromPage) {
  if (tts.playing) { stopTts(); return; }
  ttsWarmup();
  const mode = ttsMode();
  if (!mode) { toast('暂时无法朗读，请稍后再试'); return; }
  tts.mode = mode;
  if (mode === 'android' && window.AndroidTTS && window.AndroidTTS.setRate) {
    try { window.AndroidTTS.setRate(clampRate(tts.rate)); } catch (e) { }
  }
  tts.playing = true;
  tts.follow = typeof rdFlag === 'function' ? rdFlag('novel:ttsSync', true) : true;
  const sm = Number(localStorage.getItem('novel:ttsSleep') || 0);
  if (sm > 0 && (!tts.sleepAt || tts.sleepAt < Date.now())) tts.sleepAt = Date.now() + sm * 60000;
  tts.page = typeof fromPage === 'number' ? fromPage : rd.page;
  tts.idx = 0;
  ttsOwnFromReader(tts.page);
  setPlayUI();
  speakCurrent();
}

function loadNotes(book, chapter) {
  rdNotes = {};
  if (OFFLINE) { markNotes(); return; }
  api('/api/notes?book=' + book + '&chapter=' + chapter).then(d => {
    (d.items || []).forEach(n => { if (!rdNotes[n.para]) rdNotes[n.para] = n; });
    markNotes();
  }).catch(() => { });
}

function markNotes() {
  const body = document.getElementById('rdBody');
  if (!body) return;
  body.querySelectorAll('p[data-pi]').forEach(p => {
    const pi = Number(p.getAttribute('data-pi')) + 1;
    p.classList.toggle('has-note', !!rdNotes[pi]);
  });
}

function startTtsAtPara(pi) {
  if (!rd.sent || !rd.sent.length) return;
  let pg = -1, idx = 0;
  for (let p = 0; p < rd.sent.length; p++) {
    const hit = (rd.sent[p] || []).findIndex(x => Number(x.pi) === Number(pi) && String(x.t || '').trim());
    if (hit >= 0) { pg = p; idx = hit; break; }
  }
  if (pg < 0) { toast('这一段没有可朗读的内容'); return; }
  if (tts.playing) stopTts();
  const mode = ttsMode();
  if (!mode) { toast('暂时无法朗读，请稍后再试'); return; }
  tts.mode = mode;
  if (mode === 'android' && window.AndroidTTS && window.AndroidTTS.setRate) {
    try { window.AndroidTTS.setRate(clampRate(tts.rate)); } catch (e) { }
  }
  tts.playing = true; tts.follow = true;
  tts.page = pg; tts.idx = idx;
  rd.page = pg; rdRenderPage();
  ttsOwnFromReader(pg);
  tts.own.idx = idx;
  setPlayUI();
  speakCurrent();
}

function prefetchChapter(cid) {
  if (!cid || OFFLINE) return;
  window.__chPre = window.__chPre || {};
  if (window.__chPre[cid]) return;
  api('/api/chapters/' + cid).then(d => { if (d && d.chapter) window.__chPre[cid] = d; }).catch(() => { });
}

function listenFromHere() {
  // 显式点「从本页听」才把朗读挪到当前这一章这一页
  tts.page = rd.page; tts.idx = 0;
  tts.follow = typeof rdFlag === 'function' ? rdFlag('novel:ttsSync', true) : true;
  try {
    if (typeof rdFlag === 'function' && rdFlag('novel:walkGuide', true) && !localStorage.getItem('novel:walkGuideShown')) {
      localStorage.setItem('novel:walkGuideShown', '1');
      toast('步行听读：建议戴耳机，锁屏后继续播放；音量键可翻页');
    }
  } catch (e) { }
  if (!tts.playing) { startTts(rd.page); return; }
  ttsOwnFromReader(rd.page);
  setPlayUI();
  speakCurrent();
}



try {
  const dockOpen = document.getElementById('ttsDockOpen');
  const dockStop = document.getElementById('ttsDockStop');
  if (dockOpen) dockOpen.onclick = ttsOpenNow;
  if (dockStop) dockStop.onclick = e => { try { e.stopPropagation(); } catch (x) { } stopTts(); };
} catch (e) { }
