/* 书源阅读器：上下滚动 / 左右翻页 / 仿真翻书 三种模式
 * 依赖 core.js 的 api / esc，app.js 的 getFont / getLH / getPM
 */
(function () {
  const GAP = 44;          // 翻页模式下列间距
  const PAD = 20;          // 左右留白
  const KEY_MODE = 'sr:mode';
  const KEY_THEME = 'sr:theme';
  const KEY_BRIGHT = 'sr:bright';

  const ST = {
    sid: 0, book: '', idx: 0, list: [], loadedList: false,
    ch: null, mode: 'scroll', page: 0, pages: 1, colW: 300,
    menu: false, busy: false, alive: false, theme: 'light', flip: false
  };
  let root = null, stage = null, flow = null, scrollBox = null, topBar = null, botBar = null, tipEl = null;

  const get = (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : v; } catch (e) { return d; } };
  const set = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { } };
  const num = (k, d) => { const v = Number(get(k, '')); return isFinite(v) && v > 0 ? v : d; };

  function fontSize() { return (window.getFont ? getFont() : num('novel:font', 17)); }
  function lineH() { return (window.getLH ? getLH() : num('novel:lh', 1.85)); }
  function paraM() { return (window.getPM ? getPM() : num('novel:pm', 0.78)); }

  const themeBg = () => ({ light: '#f7f7f8', sepia: '#f4ecd9', night: '#141416' })[ST.theme] || '#f7f7f8';
  const themeFg = () => ({ light: '#1d1d1f', sepia: '#3a3226', night: '#c9c9d1' })[ST.theme] || '#1d1d1f';

  function posKey() { return 'sr:pos:' + ST.sid + ':' + encodeURIComponent(ST.book || ''); }

  function readPos() {
    try { return JSON.parse(get(posKey(), 'null')); } catch (e) { return null; }
  }
  function savePos() {
    if (!ST.ch || !ST.ch.url) return;
    const p = { u: ST.ch.url, idx: ST.idx, mode: ST.mode };
    if (ST.mode === 'scroll') {
      const box = scrollBox;
      if (box) p.pct = box.scrollHeight > box.clientHeight ? box.scrollTop / (box.scrollHeight - box.clientHeight) : 0;
    } else {
      p.page = ST.page;
      p.pages = ST.pages;
      p.pct = ST.pages > 1 ? ST.page / (ST.pages - 1) : 0;
    }
    p.at = Date.now();
    set(posKey(), JSON.stringify(p));
  }

  /* ---------- 外壳 ---------- */
  function shell() {
    root = document.createElement('div');
    root.className = 'sr-root';
    root.innerHTML = `
      <div class="sr-stage" id="srStage">
        <div class="sr-flow" id="srFlow"></div>
        <div class="sr-scroll" id="srScroll"></div>
        <div class="sr-flipfx" id="srFlipFx"></div>
        <div class="sr-skel" id="srSkel"><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>
        <div class="sr-tip" id="srTip"></div>
      </div>
      <div class="sr-dim" id="srDim"></div>
      <div class="sr-top" id="srTop">
        <button class="sr-tb" id="srBack" aria-label="返回">‹</button>
        <div class="sr-hd" id="srHd"></div>
        <button class="sr-tb" id="srToc" aria-label="目录">☰</button>
      </div>
      <div class="sr-bot" id="srBot">
        <div class="sr-nav">
          <button class="sr-nb" id="srPrev">上一章</button>
          <button class="sr-nb" id="srToc2">目录</button>
          <button class="sr-nb" id="srNext">下一章</button>
        </div>
        <div class="sr-modes">
          <button data-mode="scroll">上下滑动</button>
          <button data-mode="page">左右翻页</button>
          <button data-mode="flip">仿真翻书</button>
        </div>
        <div class="sr-look">
          <div class="sr-row"><span>字号</span>
            <button class="sr-mini" id="srFontDown">A-</button>
            <button class="sr-mini" id="srFontUp">A+</button>
            <i class="sr-sep"></i>
            <span>行距</span>
            <button class="sr-mini" id="srLhDown">－</button>
            <button class="sr-mini" id="srLhUp">＋</button></div>
          <div class="sr-row"><span>亮度</span><input type="range" class="sr-bright" id="srBright" min="30" max="100" step="1" value="100"></div>
          <div class="sr-row"><span>背景</span>
            <button class="sr-mini" data-theme="light">白</button>
            <button class="sr-mini" data-theme="sepia">米黄</button>
            <button class="sr-mini" data-theme="night">夜间</button>
            <i class="sr-sep"></i>
            <button class="sr-mini" id="srSwap">换源</button></div>
        </div>
      </div>
      <div class="sr-sheet" id="srSheet"><div class="sr-sheet-in" id="srSheetIn"></div></div>`;
    document.body.appendChild(root);

    stage = root.querySelector('#srStage');
    flow = root.querySelector('#srFlow');
    scrollBox = root.querySelector('#srScroll');
    topBar = root.querySelector('#srTop');
    botBar = root.querySelector('#srBot');
    tipEl = root.querySelector('#srTip');
    applyTheme();

    root.querySelector('#srBack').onclick = () => backToBook();
    root.querySelector('#srToc').onclick = () => openToc();
    root.querySelector('#srToc2').onclick = () => openToc();
    root.querySelector('#srPrev').onclick = () => prevChapter();
    root.querySelector('#srNext').onclick = () => nextChapter();
    root.querySelector('#srSwap').onclick = () => swapSource();
    root.querySelector('#srFontUp').onclick = () => { setFont(fontSize() + 1); };
    root.querySelector('#srFontDown').onclick = () => { setFont(fontSize() - 1); };
    root.querySelector('#srLhUp').onclick = () => { setLh(lineH() + 0.1); };
    root.querySelector('#srLhDown').onclick = () => { setLh(lineH() - 0.1); };
    root.querySelectorAll('[data-theme]').forEach(b => b.onclick = () => { ST.theme = b.getAttribute('data-theme'); set(KEY_THEME, ST.theme); applyTheme(); });
    root.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => switchMode(b.getAttribute('data-mode')));
    const brEl = root.querySelector('#srBright');
    const bv = Number(get(KEY_BRIGHT, '100'));
    if (brEl) { brEl.value = String(isFinite(bv) && bv > 0 ? bv : 100); brEl.oninput = () => applyBright(Number(brEl.value)); }
    applyBright(isFinite(bv) && bv > 0 ? bv : 100);
    root.querySelector('#srSheet').onclick = e => { if (e.target.id === 'srSheet') closeSheet(); };

    bindTap();
    bindSwipe();
    window.addEventListener('resize', onResize);
    window.addEventListener('orientationchange', onResize);
    window.addEventListener('popstate', onPop);
    if (window.visualViewport) {
      ST.vv = () => { clearTimeout(ST.vvT); ST.vvT = setTimeout(onResize, 160); };
      window.visualViewport.addEventListener('resize', ST.vv);
      window.visualViewport.addEventListener('scroll', ST.vv);
    }
    ST.mode = get(KEY_MODE, 'scroll');
    ST.theme = get(KEY_THEME, 'light');
    markMode();
    document.body.classList.add('reading');
    const hd = document.getElementById('hdr');
    if (hd) { hd.style.display = 'none'; }
  }

  function applyTheme() {
    if (!root) return;
    root.style.setProperty('--sr-bg', themeBg());
    root.style.setProperty('--sr-fg', themeFg());
    root.style.setProperty('--sr-sub', ST.theme === 'night' ? '#7c7c86' : '#9a9aa3');
  }

  function applyBright(v) {
    v = Math.max(30, Math.min(100, Number(v) || 100));
    set(KEY_BRIGHT, v);
    const d = root && root.querySelector('#srDim');
    if (d) d.style.opacity = String(((100 - v) / 100) * 0.72);
  }

  function markMode() {
    if (!root) return;
    root.querySelectorAll('[data-mode]').forEach(b => b.classList.toggle('on', b.getAttribute('data-mode') === ST.mode));
    root.setAttribute('data-mode', ST.mode);
  }

  // 当前阅读位置占整章的比例，用于改字号/行距后不跳页
  function viewPct() {
    if (ST.mode === 'scroll') {
      const b = scrollBox;
      return b && b.scrollHeight > b.clientHeight ? b.scrollTop / (b.scrollHeight - b.clientHeight) : 0;
    }
    return ST.pages > 1 ? ST.page / (ST.pages - 1) : 0;
  }
  function setFont(v) {
    v = Math.max(13, Math.min(28, v));
    const p = viewPct();
    set('novel:font', v);
    if (ST.mode === 'scroll') renderScroll(false, { pct: p }); else renderPages(false, { pct: p });
  }
  function setLh(v) {
    v = Math.max(1.4, Math.min(2.6, Math.round(v * 100) / 100));
    const p = viewPct();
    set('novel:lh', v);
    if (ST.mode === 'scroll') renderScroll(false, { pct: p }); else renderPages(false, { pct: p });
  }

  /* ---------- 交互 ---------- */
  function bindTap() {
    stage.addEventListener('click', e => {
      if (ST.busy) return;
      const w = stage.clientWidth, x = e.clientX;
      if (x < w * 0.3) { tapPrev(); }
      else if (x > w * 0.7) { tapNext(); }
      else { toggleMenu(); }
    });
  }

  function bindSwipe() {
    let sx = 0, sy = 0, t0 = 0, moved = false;
    stage.addEventListener('touchstart', e => {
      if (!e.touches || !e.touches[0]) return;
      sx = e.touches[0].clientX; sy = e.touches[0].clientY; t0 = Date.now(); moved = false;
    }, { passive: true });
    stage.addEventListener('touchmove', e => {
      if (!e.touches || !e.touches[0]) return;
      const dx = e.touches[0].clientX - sx, dy = e.touches[0].clientY - sy;
      if (Math.abs(dx) > 12 || Math.abs(dy) > 12) moved = true;
    }, { passive: true });
    stage.addEventListener('touchend', e => {
      if (ST.mode === 'scroll' || !moved) return;
      const t = (e.changedTouches && e.changedTouches[0]) || null;
      if (!t) return;
      const dx = t.clientX - sx, dy = t.clientY - sy;
      if (Date.now() - t0 > 900) return;
      if (Math.abs(dx) > 46 && Math.abs(dx) > Math.abs(dy) * 1.4) {
        if (dx < 0) goPage(ST.page + 1, true); else goPage(ST.page - 1, true);
      }
    }, { passive: true });
  }

  function tapNext() {
    if (ST.mode === 'scroll') {
      const box = scrollBox;
      if (!box) return;
      const atEnd = box.scrollTop + box.clientHeight >= box.scrollHeight - 80;
      if (atEnd) nextChapter(); else box.scrollBy({ top: box.clientHeight * 0.85, behavior: 'smooth' });
      return;
    }
    goPage(ST.page + 1, true);
  }
  function tapPrev() {
    if (ST.mode === 'scroll') {
      const box = scrollBox;
      if (!box) return;
      if (box.scrollTop <= 60) prevChapter(); else box.scrollBy({ top: -box.clientHeight * 0.85, behavior: 'smooth' });
      return;
    }
    goPage(ST.page - 1, true);
  }

  // 返回键分层：菜单或目录开着时先关它们，而不是直接退出阅读
  let menuGuard = false, sheetGuard = false, skipPop = 0;
  function toggleMenu(force, fromPop) {
    const want = force == null ? !ST.menu : !!force;
    const was = !!ST.menu;
    ST.menu = want;
    if (root) root.classList.toggle('menu', want);
    if (want && !was && !menuGuard) {
      menuGuard = true;
      try { history.pushState({ srMenu: 1 }, ''); } catch (e) { }
    } else if (!want && was && menuGuard) {
      menuGuard = false;
      if (!fromPop) { skipPop++; try { history.back(); } catch (e) { } }
    }
  }
  function guardSheet() {
    if (sheetGuard) return;
    sheetGuard = true;
    try { history.pushState({ srToc: 1 }, ''); } catch (e) { }
  }
  function onPop() {
    if (skipPop > 0) { skipPop--; return; }
    const sh = root && root.querySelector('#srSheet');
    if (sh && sh.classList.contains('on')) { closeSheet(true); return; }
    if (ST.menu) toggleMenu(false, true);
  }

  function showSkel() { const e = root && root.querySelector('#srSkel'); if (e) e.classList.add('on'); }
  function hideSkel() { const e = root && root.querySelector('#srSkel'); if (e) e.classList.remove('on'); }

  /* ---------- 章节数据 ---------- */
  async function open(opt) {
    ST.sid = Number(opt.sid) || 0;
    ST.book = opt.b || '';
    ST.idx = Number(opt.i) || 0;
    ST.ch = null; ST.alive = true; ST.menu = false; ST.page = 0; ST.pages = 1;
    closeRootOnly();
    shell();
    const pos = readPos();
    // 章节表在后台加载，不挡正文
    loadList();
    await loadChapter(opt.u, pos && pos.u === opt.u ? pos : null);
  }

  async function loadList() {
    if (!ST.book) return;
    try {
      const d = await api('/api/source/book?source_id=' + ST.sid + '&url=' + encodeURIComponent(ST.book));
      ST.list = (d && d.chapters) || [];
      ST.loadedList = true;
      if (ST.ch) {
        const hit = ST.list.findIndex(x => x.url === ST.ch.url);
        if (hit >= 0) ST.idx = hit;
        updateHead();
      }
    } catch (e) { ST.loadedList = false; }
  }

  function chapterByIndex(i) {
    if (ST.list && ST.list.length && i >= 0 && i < ST.list.length) return ST.list[i];
    return null;
  }

  async function loadChapter(url, pos) {
    if (!url) return;
    ST.busy = true;
    if (!ST.ch) showSkel(); else showTip('正在读取正文…');
    try {
      const d = await api('/api/source/chapter?source_id=' + ST.sid + '&url=' + encodeURIComponent(url)
        + '&book_url=' + encodeURIComponent(ST.book) + '&index=' + ST.idx);
      if (!ST.alive) return;
      ST.ch = d;
      hideTip(); hideSkel();
      const errBox = stage && stage.querySelector('.sr-err');
      if (errBox) errBox.remove();
      if (ST.mode === 'scroll') renderScroll(false, pos); else renderPages(false, pos);
      updateHead();
      prefetchNeighbors();
    } catch (e) {
      showError('这一章没读出来', e.message || '');
    } finally {
      ST.busy = false;
    }
  }

  function prefetchNeighbors() {
    const nxt = chapterByIndex(ST.idx + 1);
    if (!nxt || !nxt.url) return;
    const key = 'sr:pc:' + ST.sid + ':' + encodeURIComponent(nxt.url);
    if (sessionStorage.getItem(key)) return;
    setTimeout(() => {
      api('/api/source/chapter?source_id=' + ST.sid + '&url=' + encodeURIComponent(nxt.url)
        + '&book_url=' + encodeURIComponent(ST.book) + '&index=' + (ST.idx + 1))
        .then(x => { try { sessionStorage.setItem(key, JSON.stringify(x)); } catch (e) { } })
        .catch(() => { });
    }, 400);
  }

  function updateHead() {
    if (!root) return;
    const t = (ST.ch && ST.ch.title) || '书源阅读';
    const total = (ST.list && ST.list.length) || 0;
    const hd = root.querySelector('#srHd');
    let sub;
    if (total) {
      const pct = Math.min(100, Math.max(0, ((ST.idx + viewPct()) / total) * 100));
      sub = '第 ' + (ST.idx + 1) + '/' + total + ' 章 · ' + pct.toFixed(1) + '%';
      if (ST.mode !== 'scroll' && ST.pages > 1) sub += ' · ' + (ST.page + 1) + '/' + ST.pages + ' 页';
    } else {
      sub = (ST.ch && ST.ch.source_name) ? esc(ST.ch.source_name) : '';
    }
    if (hd) hd.innerHTML = '<b>' + esc(t) + '</b><span>' + sub + '</span>';
    const prevB = root.querySelector('#srPrev'), nextB = root.querySelector('#srNext');
    if (prevB) prevB.disabled = !_hasPrev();
    if (nextB) nextB.disabled = !_hasNext();
  }

  function _hasNext() {
    return (ST.list && ST.idx < ST.list.length - 1) || !!(ST.ch && ST.ch.next_url);
  }
  function _hasPrev() {
    return ST.idx > 0 || !!(ST.ch && ST.ch.prev_url);
  }

  function paragraphs() {
    if (!ST.ch) return [];
    return String(ST.ch.content || '').split(/\n+/).map(s => s.trim()).filter(Boolean);
  }

  /* ---------- 滚动模式 ---------- */
  function renderScroll(keep, pos) {
    if (!scrollBox) return;
    const ratio = keep && scrollBox.scrollHeight > scrollBox.clientHeight
      ? scrollBox.scrollTop / (scrollBox.scrollHeight - scrollBox.clientHeight) : 0;
    const ps = paragraphs();
    scrollBox.innerHTML = '<div class="sr-inner">'
      + '<h2 class="sr-ctitle">' + esc((ST.ch && ST.ch.title) || '') + '</h2>'
      + (ps.length ? ps.map(x => '<p>' + esc(x) + '</p>').join('') : '<p class="sr-empty">这个源没有解析到正文</p>')
      + (_hasNext()
        ? '<button class="sr-end-btn" id="srEndBtn">下一章 ›</button>'
        : '<div class="sr-end">已经是最后一章</div>')
      + '</div>';
    scrollBox.style.fontSize = fontSize() + 'px';
    scrollBox.style.lineHeight = lineH();
    scrollBox.querySelectorAll('p').forEach(p => { p.style.margin = '0 0 ' + paraM() + 'em'; });
    const endBtn = scrollBox.querySelector('#srEndBtn');
    if (endBtn) endBtn.onclick = () => nextChapter();
    if (pos && typeof pos.pct === 'number') {
      requestAnimationFrame(() => {
        const h = scrollBox.scrollHeight - scrollBox.clientHeight;
        scrollBox.scrollTop = Math.max(0, Math.min(1, pos.pct)) * h;
      });
    } else if (keep && ratio) {
      requestAnimationFrame(() => {
        const h = scrollBox.scrollHeight - scrollBox.clientHeight;
        scrollBox.scrollTop = ratio * h;
      });
    } else {
      scrollBox.scrollTop = 0;
    }
  }

  /* ---------- 翻页模式 ---------- */
  function renderPages(keep, pos) {
    if (!flow) return;
    const ps = paragraphs();
    flow.innerHTML = '<div class="sr-inner">'
      + '<h2 class="sr-ctitle">' + esc((ST.ch && ST.ch.title) || '') + '</h2>'
      + (ps.length ? ps.map(x => '<p>' + esc(x) + '</p>').join('') : '<p class="sr-empty">这个源没有解析到正文</p>')
      + (_hasNext()
        ? '<button class="sr-chapend" id="srChapEnd"><b>本章完</b>点这里看下一章 ›</button>'
        : '<div class="sr-end">全书读完了</div>')
      + '</div>';
    flow.style.fontSize = fontSize() + 'px';
    flow.style.lineHeight = lineH();
    flow.querySelectorAll('p').forEach(p => { p.style.margin = '0 0 ' + paraM() + 'em'; });
    const ce = flow.querySelector('#srChapEnd');
    if (ce) ce.onclick = e => { e.stopPropagation(); nextChapter(); };
    requestAnimationFrame(() => {
      measure();
      let target = 0;
      if (pos && typeof pos.page === 'number') target = Math.min(pos.page, ST.pages - 1);
      else if (pos && typeof pos.pct === 'number') target = Math.round(pos.pct * (ST.pages - 1));
      else if (keep) target = Math.min(ST.page, ST.pages - 1);
      ST.page = Math.max(0, target);
      applyTransform(false);
      updateHead();
    });
  }

  function measure() {
    if (!flow || !stage) return;
    const w = Math.max(200, stage.clientWidth - PAD * 2);
    flow.style.columnWidth = w + 'px';
    flow.style.columnGap = GAP + 'px';
    ST.colW = w;
    const total = flow.scrollWidth + GAP;
    ST.pages = Math.max(1, Math.round(total / (w + GAP)));
  }

  function applyTransform(anim, dir) {
    if (!flow) return;
    const off = ST.page * (ST.colW + GAP);
    flow.style.transition = anim && ST.mode === 'flip' ? 'transform .34s cubic-bezier(.32,.72,.28,1)' : (anim ? 'transform .22s ease-out' : 'none');
    flow.style.transform = 'translate3d(' + (-off) + 'px,0,0)';
    if (anim && ST.mode === 'flip') flipFx(dir);
    updateHead();
    savePos();
  }

  function flipFx(dir) {
    const fx = root && root.querySelector('#srFlipFx');
    if (!fx) return;
    fx.classList.remove('go', 'back');
    void fx.offsetWidth;
    if (dir < 0) fx.classList.add('back');
    fx.classList.add('go');
    setTimeout(() => { fx.classList.remove('go', 'back'); }, 480);
  }

  function goPage(n, anim) {
    if (ST.mode === 'scroll') return;
    if (n < 0) {
      if (ST.idx > 0) prevChapter(true); else ST.page = 0;
      return;
    }
    if (n >= ST.pages) {
      if (ST.idx < ST.list.length - 1 || (ST.ch && ST.ch.next_url)) nextChapter(true);
      else { showTip('已经是最后一章'); setTimeout(hideTip, 1200); }
      return;
    }
    const dir = n > ST.page ? 1 : -1;
    ST.page = n;
    applyTransform(!!anim, dir);
  }

  function onResize() {
    if (!root || !ST.alive) return;
    if (ST.mode === 'scroll') { renderScroll(true); return; }
    const ratio = ST.pages > 1 ? ST.page / (ST.pages - 1) : 0;
    measure();
    ST.page = Math.min(ST.pages - 1, Math.max(0, Math.round(ratio * (ST.pages - 1))));
    applyTransform(false);
  }

  /* ---------- 模式切换 ---------- */
  function switchMode(m) {
    if (m === ST.mode) { toggleMenu(false); return; }
    const pos = ST.mode === 'scroll'
      ? { pct: scrollBox && scrollBox.scrollHeight > scrollBox.clientHeight ? scrollBox.scrollTop / (scrollBox.scrollHeight - scrollBox.clientHeight) : 0 }
      : { pct: ST.pages > 1 ? ST.page / (ST.pages - 1) : 0 };
    ST.mode = m;
    set(KEY_MODE, m);
    markMode();
    if (m === 'scroll') { renderScroll(false, pos); }
    else { renderPages(false, pos); }
    toggleMenu(false);
    if (root) root.setAttribute('data-mode', m);
  }

  /* ---------- 翻章 ---------- */
  function prevChapter(keepEnd) {
    const c = chapterByIndex(ST.idx - 1);
    if (!c) {
      if (ST.ch && ST.ch.prev_url) return goChapter(ST.ch.prev_url, Math.max(0, ST.idx - 1), 'start');
      showTip('已经是第一章'); return;
    }
    goChapter(c.url, ST.idx - 1, keepEnd ? 'end' : 'start');
  }
  function nextChapter(keepStart) {
    const c = chapterByIndex(ST.idx + 1);
    if (!c) {
      if (ST.ch && ST.ch.next_url) return goChapter(ST.ch.next_url, ST.idx + 1, 'start');
      showTip('已经是最后一章'); setTimeout(hideTip, 1200); return;
    }
    goChapter(c.url, ST.idx + 1, 'start');
  }

  function goChapter(url, idx, where) {
    ST.idx = idx;
    const cached = (function () {
      try { const raw = sessionStorage.getItem('sr:pc:' + ST.sid + ':' + encodeURIComponent(url)); return raw ? JSON.parse(raw) : null; } catch (e) { return null; }
    })();
    const pos = where === 'end' ? { page: 9999, pct: 1 } : { page: 0, pct: 0 };
    if (cached && cached.content) {
      ST.ch = cached;
      if (ST.mode === 'scroll') {
        renderScroll(false, pos);
        requestAnimationFrame(() => { if (scrollBox) scrollBox.scrollTop = where === 'end' ? scrollBox.scrollHeight : 0; });
      } else { renderPages(false, pos); }
      updateHead();
      loadChapterQuiet(url, idx);
      return;
    }
    if (ST.mode === 'scroll' && scrollBox) scrollBox.scrollTop = 0;
    loadChapter(url, pos);
  }

  // 命中缓存先渲染，再用网络结果刷新（保证正文完整、拿到 prev/next）
  async function loadChapterQuiet(url, idx) {
    try {
      const d = await api('/api/source/chapter?source_id=' + ST.sid + '&url=' + encodeURIComponent(url)
        + '&book_url=' + encodeURIComponent(ST.book) + '&index=' + idx);
      if (!ST.alive || !d) return;
      const changed = !ST.ch || ST.ch.url !== d.url || String(ST.ch.content || '').length !== String(d.content || '').length;
      if (changed) { ST.ch = d; if (ST.mode === 'scroll') renderScroll(true); else renderPages(true); }
      prefetchNeighbors();
    } catch (e) { }
  }

  /* ---------- 目录 ---------- */
  function openToc() {
    const list = ST.list || [];
    const sheet = root.querySelector('#srSheet');
    const box = root.querySelector('#srSheetIn');
    if (!list.length) {
      box.innerHTML = '<div class="sr-sheet-hd">目录<span id="srSheetX">关闭</span></div><div class="sr-sheet-body"><div class="sr-empty">这个源还没解析出目录，稍等或换个源</div></div>';
      sheet.classList.add('on');
      guardSheet();
      const x = box.querySelector('#srSheetX'); if (x) x.onclick = closeSheet;
      if (!ST.loadedList) loadList().then(() => { if (sheet.classList.contains('on')) openToc(); });
      return;
    }
    box.innerHTML = '<div class="sr-sheet-hd">目录 · 共 ' + list.length + ' 章<span id="srSheetX">关闭</span></div>'
      + (list.length > 30 ? '<div class="sr-toc-s"><input id="srTocQ" type="search" placeholder="搜索章节名" autocomplete="off"></div>' : '')
      + '<div class="sr-sheet-body" id="srTocBody"></div>';
    sheet.classList.add('on');
    guardSheet();
    const body = box.querySelector('#srTocBody');
    const paint = (kw) => {
      const q = String(kw || '').trim();
      const idxs = [];
      for (let i = 0; i < list.length; i++) {
        if (!q || String(list[i].title || '').indexOf(q) >= 0) idxs.push(i);
      }
      body.innerHTML = idxs.length
        ? idxs.map(i => '<button class="sr-toc-item' + (i === ST.idx ? ' on' : '') + '" data-i="' + i + '">' + esc(list[i].title) + '</button>').join('')
        : '<div class="sr-empty">没有匹配的章节</div>';
      body.querySelectorAll('[data-i]').forEach(b => b.onclick = () => {
        const i = Number(b.getAttribute('data-i'));
        closeSheet();
        goChapter(list[i].url, i, 'start');
      });
      if (!q) {
        const cur = body.querySelector('.sr-toc-item.on');
        if (cur) setTimeout(() => { body.scrollTop = Math.max(0, cur.offsetTop - body.clientHeight / 2); }, 30);
      } else { body.scrollTop = 0; }
    };
    paint('');
    const qi = box.querySelector('#srTocQ');
    if (qi) {
      let t = null;
      qi.oninput = () => { clearTimeout(t); t = setTimeout(() => paint(qi.value), 160); };
    }
    const x = box.querySelector('#srSheetX'); if (x) x.onclick = () => closeSheet();
  }
  function closeSheet(fromPop) {
    const s = root && root.querySelector('#srSheet');
    const was = !!(s && s.classList.contains('on'));
    if (s) s.classList.remove('on');
    if (was && sheetGuard) {
      sheetGuard = false;
      if (!fromPop) { skipPop++; try { history.back(); } catch (e) { } }
    }
  }

  /* ---------- 换源 ---------- */
  function swapSource() {
    closeSheet();
    if (window.pickAlternative) { window.pickAlternative(ST.sid, ST.book, '', ''); return; }
    showTip('换源功能不可用');
  }

  /* ---------- 错误卡片 ---------- */
  function showError(title, detail) {
    if (!stage) return;
    const old = stage.querySelector('.sr-err');
    if (old) old.remove();
    const box = document.createElement('div');
    box.className = 'sr-err';
    box.innerHTML = '<div class="sr-err-hd">' + esc(title) + '</div>'
      + '<div class="sr-err-bd">' + esc(String(detail || '').slice(0, 160)) + '</div>'
      + '<div class="sr-err-ft"><button id="srErrSwap">换个源</button><button id="srErrToc">换一章</button><button id="srErrBack">返回</button></div>';
    stage.appendChild(box);
    const sw = box.querySelector('#srErrSwap'), toc = box.querySelector('#srErrToc'), bk = box.querySelector('#srErrBack');
    if (sw) sw.onclick = () => { box.remove(); swapSource(); };
    if (toc) toc.onclick = () => { box.remove(); openToc(); };
    if (bk) bk.onclick = () => { box.remove(); backToBook(); };
  }

  /* ---------- 提示 ---------- */
  function showTip(t) { if (!tipEl) return; tipEl.textContent = t; tipEl.classList.add('on'); }
  function hideTip() { if (tipEl) tipEl.classList.remove('on'); }

  /* ---------- 退出 ---------- */
  function backToBook() {
    savePos();
    close();
    if (ST.book) location.hash = '#/source-book?sid=' + ST.sid + '&u=' + encodeURIComponent(ST.book);
    else history.back();
  }

  function closeRootOnly() {
    const old = document.querySelector('.sr-root');
    if (old) old.remove();
    root = stage = flow = scrollBox = null;
  }

  function close() {
    ST.alive = false;
    closeRootOnly();
    document.body.classList.remove('reading');
    const hd = document.getElementById('hdr');
    if (hd) { hd.style.display = ''; }
    window.removeEventListener('resize', onResize);
    window.removeEventListener('orientationchange', onResize);
    window.removeEventListener('popstate', onPop);
    if (window.visualViewport && ST.vv) {
      window.visualViewport.removeEventListener('resize', ST.vv);
      window.visualViewport.removeEventListener('scroll', ST.vv);
    }
    menuGuard = false; sheetGuard = false; skipPop = 0;
  }

  window.SourceReader = { open: open, close: close, isOpen: () => !!document.querySelector('.sr-root') };
})();