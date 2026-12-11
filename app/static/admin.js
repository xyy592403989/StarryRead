let token = localStorage.getItem('novel:admin') || '';
const $ = id => document.getElementById(id);
const esc = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

async function api(path, opt = {}) {
  opt.headers = Object.assign({}, opt.headers || {}, { 'X-Admin-Token': token });
  const ctrl = window.AbortController ? new AbortController() : null;
  let timer = 0;
  if (ctrl && !opt.signal) {
    opt.signal = ctrl.signal;
    timer = setTimeout(() => { try { ctrl.abort(); } catch (e) { } }, 30000);
  }
  try {
    const r = await fetch(path, opt);
    if (r.status === 401) { logout(); throw new Error('未授权'); }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.detail || ('HTTP ' + r.status));
    return data;
  } catch (e) {
    if (e && e.name === 'AbortError') throw new Error('网络超时，请重试');
    throw e;
  } finally {
    if (timer) clearTimeout(timer);
  }
}
const json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

// 危险操作的二次密码：本次登录只输一次，之后自动复用（刷新/关闭标签页即失效）
const PWD_KEY = 'novel:adminpwd';
function saveAdminPwd(p) { if (p) sessionStorage.setItem(PWD_KEY, p); }
function clearAdminPwd() { sessionStorage.removeItem(PWD_KEY); }
function askAdminPwd() {
  let p = sessionStorage.getItem(PWD_KEY) || '';
  if (p) return p;
  p = (window.prompt('请输入后台密码确认（本次登录只输一次）') || '').trim();
  if (p) saveAdminPwd(p);
  return p;
}

function logout() {
  token = '';
  clearAdminPwd();
  localStorage.removeItem('novel:admin');
  localStorage.removeItem('novel:adminRole');
  $('main').style.display = 'none';
  $('loginPanel').style.display = 'block';
}

$('admLogout').onclick = () => { if (confirm('退出登录？')) logout(); };

$('loginBtn').onclick = async () => {
  const pwd = $('pwd').value.trim();
  const uname = ($('uname') && $('uname').value || '').trim();
  $('loginErr').textContent = '';
  try {
    const d = uname
      ? await fetch('/api/admin/sub-login', json('POST', { username: uname, password: pwd })).then(x => x.json())
      : await api('/api/admin/login', json('POST', { password: pwd }));
    if (uname && !d.token) throw new Error(d.detail || '账号或密码错误');
    if (!uname && d.need_change) {
      const np = window.prompt('当前后台密码过弱或仍是默认密码，请先设置新后台密码（至少 8 位）');
      if (!np) throw new Error('请先修改默认密码');
      const cp = await fetch('/api/password', json('POST', { old: pwd, new: np })).then(x => x.json());
      if (!cp.token) throw new Error(cp.detail || '修改默认密码失败');
      d.token = cp.token;
    }
    localStorage.setItem('novel:adminRole', (d.role || 'owner'));
    token = d.token;
    localStorage.setItem('novel:admin', token);
    if (!uname) saveAdminPwd(pwd);   // 站长登录密码即后台密码，删除时不再重复输入
    boot();
  } catch (e) { $('loginErr').textContent = '登录失败：' + e.message; }
};

// ---------- tab ----------
const TAB_TITLES = { books: '书籍', review: '审核', chapters: '章节', rec: '推荐', cats: '分类', collections: '书单',
  comments: '评论', users: '用户', stats: '数据', tools: '工具', library: '书库', about: '关于' };
document.querySelectorAll('.tabs button').forEach(btn => {
  btn.onclick = () => {
    const h = $('admTitle');
    if (h) h.textContent = TAB_TITLES[btn.dataset.tab] || '后台';
    document.querySelectorAll('.tabs button').forEach(b => b.classList.remove('on'));
    btn.classList.add('on');
    document.querySelectorAll('.tabpane').forEach(p => p.style.display = 'none');
    $('tab-' + btn.dataset.tab).style.display = 'block';
    if (btn.dataset.tab === 'chapters') initChapters();
    if (btn.dataset.tab === 'about') loadAbout();
    if (btn.dataset.tab === 'stats') { loadStats(); loadRetention(); fillFunBooks(); loadConversion(); loadSearchWords(); }
    if (btn.dataset.tab === 'tools') { bindTools(); loadBackups(); }
    if (btn.dataset.tab === 'library') { bindLibrary(); loadLibrary(); }
    if (btn.dataset.tab === 'review') loadReviewBooks();
  };
});

async function loadStats() {
  try {
    const d = await api('/api/admin/stats');
    const cards = [['书籍', d.books], ['章节', d.chapters], ['注册用户', d.users], ['有效评论', d.comments], ['有在读记录', d.reads]];
    $('stCards').innerHTML = cards.map(([k, v]) =>
      '<div style="background:#fafafa;border-radius:12px;padding:14px;text-align:center">'
      + '<div style="font-size:22px;font-weight:700;color:#ff5a2c">' + (v || 0) + '</div>'
      + '<div class="hint" style="margin:4px 0 0">' + k + '</div></div>').join('');
    $('stDays').innerHTML = (d.days || []).map(x => x.d + '　评论 ' + x.comments + '　在读 ' + x.reads).join('<br>') || '暂无数据';
    try {
      const rt = await api('/api/admin/readstats');
      const rows = rt.items || [];
      const max = Math.max(1, ...rows.map(r => r.seconds || 0));
      $('stDays').innerHTML += '<div class="hint" style="margin-top:12px">今日阅读 ' + Math.round((rt.today_seconds || 0) / 60) + ' 分钟</div>'
        + rows.map(r => {
          const m = Math.round((r.seconds || 0) / 60);
          const w = Math.round(((r.seconds || 0) / max) * 100);
          return '<div style="display:flex;align-items:center;gap:8px;margin:6px 0"><span style="width:46px;color:#8a8f99">' + r.day.slice(5) + '</span>'
            + '<i style="flex:1;height:8px;background:#f0f0f3;border-radius:4px;overflow:hidden"><b style="display:block;height:100%;width:' + w + '%;background:#ff5a2c"></b></i>'
            + '<span style="width:56px;text-align:right">' + m + ' 分钟</span></div>';
        }).join('');
    } catch (e) { }

    const hot = (d.hot || []);
    $('stHot').innerHTML = hot.length
      ? hot.map((x, i) => '<div style="display:flex;padding:6px 0;border-bottom:1px solid #f2f2f4"><span style="width:24px;color:#999">' + (i + 1) + '</span><span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + esc(x.title) + '</span><b style="color:#ff5a2c">' + x.n + ' 人</b></div>').join('')
      : '<div class="hint">还没有在读数据</div>';
  } catch (e) { $('stCards').innerHTML = '<div class="hint">加载失败：' + esc(e.message || '') + '</div>'; }
}

let toolsBound = false;
async function loadSubAdmins() {
  try {
    const d = await api('/api/admin/admins');
    $('saList').innerHTML = (d.items || []).length ? d.items.map(x =>
      '<div style="display:flex;gap:10px;align-items:center;padding:3px 0">'
      + '<b>' + esc(x.name) + '</b><span>' + (x.role === 'owner' ? '站长' : '编辑') + '</span>'
      + '<span style="color:#9aa0aa">' + esc((x.created_at || '').slice(5, 16)) + '</span>'
      + '<button class="mini" data-sa="' + x.id + '" style="margin-left:auto">删除</button></div>').join('') : '还没有二级账号';
    document.querySelectorAll('#saList [data-sa]').forEach(b => b.onclick = async () => {
      if (!confirm('删除这个管理员账号？')) return;
      await api('/api/admin/admins/' + b.dataset.sa, { method: 'DELETE' }).catch(e => alert(e.message));
      loadSubAdmins();
    });
  } catch (e) { $('saList').textContent = '加载失败：' + e.message; }
}

async function loadAudit() {
  try {
    const d = await api('/api/admin/audit?limit=100');
    $('auList').innerHTML = (d.items || []).length ? d.items.map(x =>
      esc((x.created_at || '').slice(5, 16)) + '　' + esc(x.action) + '　' + esc(x.target) + '　<span style="color:#9aa0aa">' + esc(x.ip) + '</span>').join('<br>') : '暂无记录';
  } catch (e) { $('auList').textContent = '加载失败'; }
}

function bindTools() {
  if (toolsBound) return;
  toolsBound = true;
  loadSubAdmins(); loadAudit(); loadRuntime();
  if ($('rtRefresh')) $('rtRefresh').onclick = loadRuntime;
  const bw = $('badWords');
  if (bw) {
    api('/api/admin/settings').then(d => { bw.value = (d.values && d.values.comment_badwords) || ''; }).catch(() => { });
    $('badSave').onclick = async () => {
      try {
        await api('/api/admin/settings', json('PUT', { values: { comment_badwords: bw.value.trim() } }));
        $('badMsg').textContent = '已保存';
      } catch (e) { $('badMsg').textContent = '保存失败：' + e.message; }
    };
  }
  const saAdd = $('saAdd');
  if (saAdd) saAdd.onclick = async () => {
    const name = $('saName').value.trim(), pwd = $('saPwd').value;
    if (name.length < 2 || pwd.length < 8) return alert('账号至少 2 位、密码至少 8 位');
    try {
      await api('/api/admin/admins', json('POST', { name, password: pwd, role: $('saRole').value }));
      $('saName').value = ''; $('saPwd').value = '';
      loadSubAdmins(); loadAudit();
    } catch (e) { alert('新增失败：' + e.message); }
  };
  if ($('tlBackup')) $('tlBackup').onclick = async () => {
    try {
      const r = await fetch('/api/admin/backup', { headers: { 'X-Admin-Token': token } });
      if (!r.ok) throw new Error('导出失败');
      const b = await r.blob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(b);
      a.download = 'novelsite-backup-' + new Date().toISOString().slice(0, 10) + '.zip';
      a.click();
      $('tlRestoreMsg').textContent = '已导出，请妥善保存';
    } catch (e) { $('tlRestoreMsg').textContent = '导出失败：' + (e.message || ''); }
  };
  if ($('tlRestore')) $('tlRestore').onclick = () => $('tlRestoreFile').click();
  if ($('tlRestoreFile')) $('tlRestoreFile').onchange = async () => {
    const f = $('tlRestoreFile').files[0]; if (!f) return;
    if (!confirm('恢复会覆盖当前数据库，确定继续？')) { $('tlRestoreFile').value = ''; return; }
    const fd = new FormData(); fd.append('file', f);
    $('tlRestoreMsg').textContent = '恢复中…';
    try {
      const r = await fetch('/api/admin/restore', { method: 'POST', headers: { 'X-Admin-Token': token }, body: fd }).then(x => x.json());
      $('tlRestoreMsg').textContent = r.ok ? '已恢复：请刷新页面；若数据仍是旧的，重启星空书城应用后再看' : ('失败：' + (r.detail || ''));
    } catch (e) { $('tlRestoreMsg').textContent = '恢复失败：' + (e.message || ''); }
  };
}

function fmtSize(n) {
  n = Number(n) || 0;
  if (n >= 1073741824) return (n / 1073741824).toFixed(1) + ' GB';
  if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
  if (n >= 1024) return Math.round(n / 1024) + ' KB';
  return n + ' B';
}

function fmtUptime(sec) {
  sec = Number(sec) || 0;
  const d = Math.floor(sec / 86400), h = Math.floor(sec % 86400 / 3600), m = Math.floor(sec % 3600 / 60);
  return d ? d + '天' + h + '小时' : h ? h + '小时' + m + '分' : m + '分钟';
}

async function loadRuntime() {
  const grid = $('rtGrid'); if (!grid) return;
  try {
    const d = await api('/api/admin/runtime');
    const c = d.counts || {};
    const cards = [
      ['版本', 'v' + d.version],
      ['端口', String(d.port)],
      ['服务', d.ok ? '正常' : '异常'],
      ['运行时长', fmtUptime(d.uptime)],
      ['数据库', fmtSize(d.db_size)],
      ['数据目录', fmtSize(d.data && d.data.size)],
      ['语音缓存', (d.tts_cache && d.tts_cache.files || 0) + ' 个 / ' + fmtSize(d.tts_cache && d.tts_cache.size)],
      ['备份', (d.backup_dir && d.backup_dir.files || 0) + ' 个 / ' + fmtSize(d.backup_dir && d.backup_dir.size)],
      ['书籍', String(c.books || 0)],
      ['章节', String(c.chapters || 0)],
      ['用户', String(c.users || 0)],
      ['剩余空间', fmtSize(d.disk && d.disk.free)]
    ];
    grid.innerHTML = cards.map(([k, v]) => '<div style="background:#fafafa;border-radius:12px;padding:12px;text-align:center">'
      + '<div style="font-size:18px;font-weight:700;color:' + (k === '服务' && !d.ok ? '#d4380d' : '#ff5a2c') + '">' + esc(v) + '</div>'
      + '<div class="hint" style="margin:4px 0 0">' + k + '</div></div>').join('');
    const err = $('rtErr');
    if (err) err.textContent = (d.errors && d.errors.length) ? ('最近错误：' + d.errors.join(' / ')) : '';
    const log = $('rtLog');
    if (log) log.textContent = d.log_tail || '（没有找到 app.log，可能不是 FPK 安装或日志路径不同）';
  } catch (e) {
    grid.innerHTML = '<div class="hint">读取失败：' + esc(e.message || '') + '</div>';
  }
}

async function checkServerOutdated() {
  try {
    const d = await api('/api/about');
    if (!d || d.is_latest) return;
    const main = $('main'); if (!main) return;
    if (document.getElementById('verWarn')) { document.getElementById('verWarn').remove(); }
    const div = document.createElement('div');
    div.id = 'verWarn';
    div.className = 'panel';
    div.style.cssText = 'border-left:4px solid #fa8c16;background:#fff7e6;font-size:13px;color:#ad6800;line-height:1.8';
    div.innerHTML = '服务端当前 v' + esc(d.version) + '，GitHub 上已有 v' + esc(d.latest) + '。'
      + '<a href="https://github.com/xyy592403989/StarryRead/releases/latest" target="_blank" rel="noopener" style="color:#d46b08;margin-left:6px">去下载新版 FPK / APK</a>';
    main.insertBefore(div, main.firstChild);
  } catch (e) { }
}

// ---------- 关于 ----------
let aboutData = null;
async function loadAbout(force) {
  const log = $('abLog'); if (!log) return;
  if (!aboutData || force) {
    log.innerHTML = '<div class="hint">读取中…</div>';
    try { aboutData = await api('/api/about'); } catch (e) { aboutData = null; }
  }
  const d = aboutData;
  if (!d) { log.innerHTML = '<div class="hint">读取失败，请检查服务器能否访问 GitHub</div>'; return; }
  $('abVer').textContent = 'v' + d.version;
  const badge = $('abBadge');
  badge.textContent = d.is_latest ? '已是最新版本' : '有新版本 v' + d.latest;
  badge.style.background = d.is_latest ? '#eaf7e8' : '#fff2e8';
  badge.style.color = d.is_latest ? '#389e0d' : '#d46b08';
  const checked = new Date().toLocaleString('zh-CN', { hour12: false }).slice(0, 16);
  try { localStorage.setItem('admin:abChecked', checked); } catch (e) { }
  $('abMsg').textContent = (d.is_latest ? ('最新发布：v' + d.latest) : ('最新发布：v' + d.latest + '，可到 GitHub Release 下载 FPK / APK')) + ' · 检查于 ' + checked;
  const rows = (d.recent || []).map((r, i) => {
    const body = esc(r.body || '（暂无说明）').replace(/\n/g, '<br>');
    return `<div style="border-bottom:1px solid #f0f2f5;padding:8px 0">
      <div class="abrow" data-i="${i}" style="display:flex;align-items:center;gap:10px;cursor:pointer">
        <b style="font-size:14px">v${esc(r.tag)}</b>
        <span class="hint" style="margin:0">${esc(r.published || '')}</span>
        <span style="margin-left:auto;font-size:12px;color:#8a8f99">展开</span>
      </div>
      <div class="abbody" data-i="${i}" style="display:none;font-size:13px;color:#555;line-height:1.8;margin-top:6px">${body}</div>
    </div>`;
  }).join('');
  log.innerHTML = rows || '<div class="hint">暂无更新日志</div>';
  log.querySelectorAll('.abrow').forEach(row => {
    row.onclick = () => {
      const b = log.querySelector('.abbody[data-i="' + row.dataset.i + '"]');
      const on = b.style.display === 'none';
      b.style.display = on ? 'block' : 'none';
      row.lastElementChild.textContent = on ? '收起' : '展开';
    };
  });
  const btn = $('abCheck');
  if (btn && !btn.dataset.bound) {
    btn.dataset.bound = '1';
    btn.onclick = async () => {
      btn.textContent = '检查中…';
      await loadAbout(true);
      btn.textContent = '检查更新';
      const d2 = aboutData || {};
      $('abMsg').textContent = d2.is_latest ? ('当前 v' + d2.version + ' 已是最新版本') : ('发现新版本 v' + d2.latest + '，请到 GitHub Release 下载');
    };
  }
}

async function uploadFile(file) {
  const fd = new FormData();
  fd.append('file', file);
  const d = await api('/api/admin/upload', { method: 'POST', body: fd });
  return d.url;
}

// ---------- 封面 ----------
function showCover(url) {
  $('coverPreview').innerHTML = url
    ? `<div style="margin-top:8px;display:flex;gap:10px;align-items:center">
        <img src="${esc(url)}" style="width:56px;height:74px;object-fit:cover;border-radius:6px;background:#ffefe8">
        <span class="hint" style="margin:0">${esc(url)}</span></div>`
    : '';
}

async function findCover() {
  const title = $('b_title').value.trim();
  if (!title) { $('bookMsg').textContent = '先填书名再找封面'; return; }
  $('bookMsg').textContent = '正在网上找封面…';
  try {
    const d = await api(`/api/admin/cover/search?title=${encodeURIComponent(title)}&author=${encodeURIComponent($('b_author').value.trim())}`);
    if (d.url) {
      $('b_cover').value = d.url;
      showCover(d.url);
      $('bookMsg').textContent = '已自动配好封面，可保存；不满意可点下面其他候选';
    } else {
      $('bookMsg').textContent = '没找到合适的竖版封面，可以手动上传';
    }
    const cands = (d.candidates || []).filter(u => u);
    if (cands.length) {
      $('coverPreview').innerHTML += `<div class="hint" style="margin:10px 0 4px">其他候选（点一下就用它，会自动下载）</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap">${cands.map((u, i) =>
          `<img src="${esc(u)}" data-url="${esc(u)}" title="候选${i + 1}"
            style="width:52px;height:70px;object-fit:cover;border-radius:6px;border:1px solid #e6e6e6;cursor:pointer;background:#fff"
            onerror="this.style.display='none'" onclick="useCandidate(this.dataset.url)">`).join('')}</div>`;
    }
  } catch (e) { $('bookMsg').textContent = '找封面失败：' + e.message; }
}

async function useCandidate(url) {
  if (!url) return;
  $('bookMsg').textContent = '正在下载这张…';
  try {
    const d = await api('/api/admin/cover/search?title=' + encodeURIComponent($('b_title').value.trim()) +
      '&author=' + encodeURIComponent($('b_author').value.trim()) + '&pick=' + encodeURIComponent(url));
    if (d.url) {
      $('b_cover').value = d.url;
      showCover(d.url);
      $('bookMsg').textContent = '已换成这张，可保存';
    } else { $('bookMsg').textContent = '这张下载失败，换一张试试'; }
  } catch (e) { $('bookMsg').textContent = '下载失败：' + e.message; }
}
window.useCandidate = useCandidate;

$('findCover').onclick = findCover;

$('fillCovers').onclick = async () => {
  $('bookMsg').textContent = '正在给没封面的书补图，可能要几十秒…';
  try {
    const d = await api('/api/admin/covers/fill?limit=5', { method: 'POST' });
    $('bookMsg').textContent = `本次补了 ${d.filled} 本${d.remain ? '，还剩 ' + d.remain + ' 本，可再点一次' : ''}`;
    await loadBooks();
  } catch (e) { $('bookMsg').textContent = '补封面失败：' + e.message; }
};

// ---------- 书籍 ----------
let catCache = [];
let bookCache = [];
let catDrag = null;

async function loadCats() {
  catCache = await api('/api/admin/categories');
  const opts = '<option value="0">未分类</option>' + catCache.map(c => `<option value="${c.id}">${esc(c.name)}</option>`).join('');
  $('b_cat').innerHTML = opts;
  $('catsTable').innerHTML = `<table><tr><th style="width:40px"></th><th>名称</th><th style="width:90px"></th></tr>${
    catCache.map(c => `<tr data-cid="${c.id}"><td><span class="cat-drag" title="按住拖动排序">≡</span></td><td>${esc(c.name)}</td>
      <td><button class="mini" onclick="delCat(${c.id})">删除</button></td></tr>`).join('')}</table>`;
  bindCatDrag();
}

function bindCatDrag() {
  const rows = [...document.querySelectorAll('#catsTable tr[data-cid]')];
  rows.forEach(row => {
    const handle = row.querySelector('.cat-drag');
    if (!handle) return;
    const end = async () => {
      if (!catDrag || catDrag.row !== row) return;
      catDrag = null;
      row.classList.remove('dragging');
      const ids = [...document.querySelectorAll('#catsTable tr[data-cid]')].map(r => Number(r.dataset.cid));
      try {
        await api('/api/admin/categories/reorder', json('POST', { ids }));
        $('catMsg').textContent = '分类顺序已保存';
        await loadCats();
      } catch (e) { $('catMsg').textContent = '排序保存失败：' + e.message; }
    };
    handle.onpointerdown = e => {
      if (e.button !== 0) return;
      e.preventDefault();
      catDrag = { row };
      row.classList.add('dragging');
      try { handle.setPointerCapture(e.pointerId); } catch (err) { }
    };
    handle.onpointermove = e => {
      if (!catDrag || catDrag.row !== row) return;
      const y = e.clientY;
      const others = [...document.querySelectorAll('#catsTable tr[data-cid]')];
      const target = others.find(r => { const b = r.getBoundingClientRect(); return y >= b.top && y <= b.bottom; });
      if (!target || target === row) return;
      const rect = target.getBoundingClientRect();
      if (y < rect.top + rect.height / 2) target.before(row); else target.after(row);
    };
    handle.onpointerup = end;
    handle.onpointercancel = end;
  });
}

async function loadReviewBooks() {
  try {
    const d = await api('/api/admin/books/review?status=pending');
    const items = d.items || [];
    if (!items.length) { $('reviewList').innerHTML = '<div class="hint">暂无待审核的书</div>'; return; }
    $('reviewList').innerHTML = '<table style="width:100%;border-collapse:collapse;font-size:13px">'
      + '<tr style="text-align:left;color:#888"><th>ID</th><th>书名</th><th>作者</th><th>投稿人</th><th>章节</th><th>状态</th><th>操作</th></tr>'
      + items.map(b => '<tr style="border-top:1px solid #eee">'
        + '<td style="padding:6px">' + b.id + '</td>'
        + '<td>' + esc(b.title || '') + '</td>'
        + '<td>' + esc(b.author || '') + '</td>'
        + '<td>' + esc(b.owner_name || b.owner_nick || '') + '</td>'
        + '<td>' + Number(b.chapter_count || 0) + '</td>'
        + '<td>' + esc(b.review_status || '') + '</td>'
        + '<td><button class="mini" data-rv="' + b.id + '" data-ok="1" style="color:#12a150">通过</button> '
        + '<button class="mini" data-rv="' + b.id + '" data-ok="0" style="color:#d4380d">驳回</button></td></tr>').join('')
      + '</table>';
    document.querySelectorAll('#reviewList [data-rv]').forEach(btn => btn.onclick = async () => {
      const id = Number(btn.dataset.rv), ok = btn.dataset.ok === '1';
      if (!confirm((ok ? '通过' : '驳回') + '这本书？')) return;
      try {
        await api('/api/admin/books/' + id + '/review', json('POST', { approve: ok }));
        alert(ok ? '已通过并上架' : '已驳回'); loadReviewBooks();
      } catch (e) { alert('操作失败：' + e.message); }
    });
  } catch (e) { $('reviewList').innerHTML = '<div class="hint">加载失败：' + esc(e.message) + '</div>'; }
}
async function loadBooks() {
  const d = await api('/api/admin/books?size=100');
  const catName = id => {
    if (!id) return '未分类';
    const c = catCache.find(x => x.id === id);
    return c ? c.name : ('分类' + id);
  };
  bookCache = d.items || [];
  $('booksTable').innerHTML = d.items.length ? `<div class="batchbar">
      <select id="bcatSel">${catCache.map(c => '<option value="' + c.id + '">' + esc(c.name) + '</option>').join('')}</select>
      <button class="mini" id="bcatGo">批量改分类</button>
      <select id="bstSel"><option>连载</option><option>完结</option></select>
      <button class="mini" id="bstGo">批量改状态</button>
      <button class="mini" id="bstPub">批量上架</button>
      <button class="mini" id="bstDown">批量下架</button>
      <button class="mini" id="bstDel" style="color:#e23b3b;border-color:#f3c6c6">批量删除</button>
      <span class="hint" id="bkPickInfo">先勾选左侧书名</span>
    </div><table>
    <tr><th><input type="checkbox" id="bkAll" title="全选本页"></th><th>封面</th><th>书名</th><th>作者</th><th>分类</th><th>章节</th><th>操作</th></tr>
    ${d.items.map(b => `<tr>
      <td><input type="checkbox" class="bkck" value="${b.id}"></td>
      <td><img src="${esc(b.cover || '')}" onerror="this.style.visibility='hidden'"></td>
      <td>${esc(b.title)}</td><td>${esc(b.author || '-')}</td>
      <td>${esc(catName(b.category_id))}</td><td>${b.chapter_count}</td>
      <td>
        <button class="mini" data-ed="${b.id}">编辑</button>
        <button class="mini" data-cov="${b.id}">封面</button>
        <button class="mini" data-st="${b.id}">数据</button>
        <button class="mini" onclick="delBook(${b.id})">删除</button>
      </td></tr>`).join('')}</table>` : '<div class="hint">还没有书</div>';
  document.querySelectorAll('#booksTable [data-cov]').forEach(btn => btn.onclick = () => {
    const inp = $('bkCoverFile');
    if (!inp) return;
    inp.dataset.bookId = btn.dataset.cov;
    inp.value = '';
    inp.click();
  });
  document.querySelectorAll('#booksTable [data-st]').forEach(b => b.onclick = () => showBookStats(Number(b.dataset.st)));
  document.querySelectorAll('#booksTable [data-ed]').forEach(btn => btn.onclick = () => {
    const b = d.items.find(x => Number(x.id) === Number(btn.dataset.ed));
    if (b) editBook(b);
  });
  const pick = () => [...document.querySelectorAll('.bkck:checked')].map(x => Number(x.value));
  const syncPick = () => {
    const n = pick().length;
    const info = $('bkPickInfo');
    if (info) info.textContent = n ? ('已选 ' + n + ' 本') : '先勾选左侧书名';
    const all = $('bkAll');
    const total = document.querySelectorAll('.bkck').length;
    if (all) { all.checked = n > 0 && n === total; all.indeterminate = n > 0 && n < total; }
  };
  const allBox = $('bkAll');
  if (allBox) allBox.onchange = () => {
    document.querySelectorAll('.bkck').forEach(x => { x.checked = allBox.checked; });
    syncPick();
  };
  document.querySelectorAll('.bkck').forEach(x => x.onchange = syncPick);
  syncPick();
  const bst = async (body) => {
    try { const r = await api('/api/admin/books/batch-status', json('POST', body)); alert('已处理 ' + r.count + ' 本'); loadBooks(); }
    catch (e) { alert('失败：' + e.message); }
  };
  const go = $('bstGo');
  if (go) go.onclick = () => {
    const ids = pick(); if (!ids.length) return alert('先勾选书籍');
    bst({ ids, status: $('bstSel').value });
  };
  const pub = $('bstPub'), down = $('bstDown');
  if (pub) pub.onclick = () => {
    const ids = pick(); if (!ids.length) return alert('先勾选书籍');
    api('/api/admin/books/batch-public', json('POST', { ids, public: 1 })).then(r => { alert('已上架 ' + r.count + ' 本'); loadBooks(); }).catch(e => alert('失败：' + e.message));
  };
  if (down) down.onclick = () => {
    const ids = pick(); if (!ids.length) return alert('先勾选书籍');
    if (!confirm('下架后前台看不到，确定下架 ' + ids.length + ' 本？')) return;
    api('/api/admin/books/batch-public', json('POST', { ids, public: 0 })).then(r => { alert('已下架 ' + r.count + ' 本'); loadBooks(); }).catch(e => alert('失败：' + e.message));
  };
  const bdel = $('bstDel');
  if (bdel) bdel.onclick = async () => {
    const ids = pick(); if (!ids.length) return alert('先勾选要删除的书');
    if (!confirm('确定删除选中的 ' + ids.length + ' 本书及其全部章节？删除不可恢复。')) return;
    const pwd = askAdminPwd();
    if (!pwd) return;
    bdel.disabled = true; bdel.textContent = '删除中…';
    try {
      const r = await api('/api/admin/books/batch-del', { method: 'POST', headers: { 'X-Admin-Pwd': pwd, 'Content-Type': 'application/json' }, body: JSON.stringify({ ids }) });
      saveAdminPwd(pwd);
      alert('已删除 ' + r.count + ' 本');
      loadBooks();
    } catch (e) {
      if (/密码/.test(e.message || '')) clearAdminPwd();
      alert('删除失败：' + e.message);
    } finally { bdel.disabled = false; bdel.textContent = '批量删除'; }
  };
  const bg = $('bcatGo');
  if (bg) bg.onclick = async () => {
    const ids = [...document.querySelectorAll('.bkck:checked')].map(x => Number(x.value));
    if (!ids.length) return alert('先在左侧勾选要改分类的书');
    const cat = Number($('bcatSel').value);
    try {
      const r = await api('/api/admin/books/batch-cat', json('POST', { ids, category_id: cat }));
      alert('已修改 ' + r.count + ' 本'); loadBooks();
    } catch (e) { alert('失败：' + e.message); }
  };
}


// 定时上架：年/月/日/时/分下拉选择（年 1900–2099，时 0–24，分 0–60）
let __pubBound = false;
function pubatPad(n) { return String(n).padStart(2, '0'); }
function pubatDate() {
  const y = $('b_pubY');
  if (!y || !y.value) return null;
  const d = new Date(Number(y.value), Number($('b_pubM').value || 1) - 1,
    Number($('b_pubD').value || 1), Number($('b_pubH').value || 0), Number($('b_pubMi').value || 0), 0);
  return isNaN(d.getTime()) ? null : d;
}
function pubatValue() {
  const dt = pubatDate();
  if (!dt) return '';
  return dt.getFullYear() + '-' + pubatPad(dt.getMonth() + 1) + '-' + pubatPad(dt.getDate())
    + ' ' + pubatPad(dt.getHours()) + ':' + pubatPad(dt.getMinutes());
}
function initPubAt() {
  const y = $('b_pubY'), m = $('b_pubM'), d = $('b_pubD'), h = $('b_pubH'), mi = $('b_pubMi');
  if (!y || __pubBound) return;
  __pubBound = true;
  const now = new Date();
  y.innerHTML = '<option value="">立即上架</option>'
    + Array.from({ length: 200 }, (_, i) => 1900 + i).map(v => '<option value="' + v + '">' + v + ' 年</option>').join('');
  m.innerHTML = Array.from({ length: 12 }, (_, i) => '<option value="' + (i + 1) + '">' + (i + 1) + ' 月</option>').join('');
  d.innerHTML = Array.from({ length: 31 }, (_, i) => '<option value="' + (i + 1) + '">' + (i + 1) + ' 日</option>').join('');
  h.innerHTML = Array.from({ length: 25 }, (_, i) => '<option value="' + i + '">' + pubatPad(i) + ' 时</option>').join('');
  mi.innerHTML = Array.from({ length: 61 }, (_, i) => '<option value="' + i + '">' + pubatPad(i) + ' 分</option>').join('');
  const sync = () => {
    const on = !!y.value;
    [m, d, h, mi].forEach(el => { el.disabled = !on; });
    if (!on) { $('b_pubPreview').textContent = '立即上架'; return; }
    if (!m.value) m.value = '1';
    if (!d.value) d.value = '1';
    if (!h.value) h.value = '8';
    if (!mi.value) mi.value = '0';
    const v = pubatValue();
    $('b_pubPreview').textContent = v ? ('将于 ' + v + ' 上架') : '时间无效';
  };
  y.onchange = () => {
    if (y.value) {
      const same = Number(y.value) === now.getFullYear();
      m.value = String(same ? now.getMonth() + 1 : 1);
      d.value = String(same ? now.getDate() : 1);
      h.value = String(same ? now.getHours() : 8);
      mi.value = String(same ? now.getMinutes() : 0);
    }
    sync();
  };
  [m, d, h, mi].forEach(el => { el.onchange = sync; });
  sync();
}
function pubatSet(str) {
  initPubAt();
  const y = $('b_pubY');
  if (!y) return;
  const mt = String(str || '').match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/);
  if (!mt || Number(mt[1]) < 1900 || Number(mt[1]) > 2099) {
    y.value = '';
    y.onchange();
    return;
  }
  y.value = mt[1];
  y.onchange();
  $('b_pubM').value = String(Number(mt[2]));
  $('b_pubD').value = String(Number(mt[3]));
  $('b_pubH').value = String(Math.min(24, Number(mt[4])));
  $('b_pubMi').value = String(Math.min(60, Number(mt[5])));
  $('b_pubPreview').textContent = pubatValue() ? ('将于 ' + pubatValue() + ' 上架') : '时间无效';
}
initPubAt();

function editBook(raw) {
  const b = typeof raw === 'string' ? JSON.parse(raw) : raw;
  $('b_id').value = b.id; $('b_title').value = b.title; $('b_author').value = b.author || '';
  $('b_cat').value = b.category_id || 0; $('b_status').value = b.status || '连载';
  $('b_cover').value = b.cover || ''; $('b_intro').value = b.intro || '';
  $('b_tags').value = b.tags || '';
  pubatSet(b.publish_at || '');
  showCover(b.cover || '');
  const m = $('bookModal');
  if (m) m.classList.add('on');
}

async function saveBook() {
  const m = $('bookModal');
  if (!m || !m.classList.contains('on')) return;
  const body = {
    title: $('b_title').value.trim(), author: $('b_author').value.trim(),
    category_id: Number($('b_cat').value || 0), cover: $('b_cover').value.trim(),
    intro: $('b_intro').value.trim(), status: $('b_status').value, tags: $('b_tags').value.trim(),
    publish_at: pubatValue()
  };
  if (!body.title) { $('bookMsg').textContent = '书名不能为空'; return; }
  try {
    const id = $('b_id').value;
    $('bookMsg').textContent = body.cover ? '保存中…' : '保存中，没填封面会自动上网找…';
    const d = id ? await api('/api/admin/books/' + id, json('PUT', body))
                 : await api('/api/admin/books', json('POST', body));
    const catSel = $('b_cat').selectedOptions[0];
    const catName = catSel ? catSel.textContent : '未分类';
    $('bookMsg').textContent = d.cover && !body.cover ? `已保存（分类：${catName}），并自动配好了封面` : `已保存（分类：${catName}）`;
    await loadBooks();
  } catch (e) { $('bookMsg').textContent = '保存失败：' + e.message; }
}
function resetBook() {
  $('b_id').value = ''; $('b_title').value = ''; $('b_author').value = '';
  $('b_cover').value = ''; $('b_intro').value = ''; $('b_status').value = '连载'; $('b_tags').value = '';
  pubatSet('');
  $('b_cat').value = 0; showCover('');
}
async function delBook(id) {
  if (!confirm('确认删除这本书及其全部章节？删除不可恢复。')) return;
  const pwd = askAdminPwd();
  if (!pwd) return;
  try {
    await api('/api/admin/books/' + id, { method: 'DELETE', headers: { 'X-Admin-Pwd': pwd } });
    saveAdminPwd(pwd);
    await loadBooks();
  } catch (e) {
    if (/密码/.test(e.message || '')) clearAdminPwd();
    alert('删除失败：' + e.message);
  }
}

$('saveBook').onclick = saveBook;
$('bModalClose').onclick = () => { const m = $('bookModal'); if (m) m.classList.remove('on'); };
$('bookModal').onclick = e => { if (e.target === $('bookModal')) $('bookModal').classList.remove('on'); };
$('b_cover_file').onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  $('bookMsg').textContent = '上传中…';
  try {
    $('b_cover').value = await uploadFile(f);
    showCover($('b_cover').value);
    $('bookMsg').textContent = '封面已上传，记得保存书籍';
  } catch (err) { $('bookMsg').textContent = '上传失败：' + err.message; }
};
$('bkCoverFile').onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  const id = Number(e.target.dataset.bookId || 0);
  const b = bookCache.find(x => Number(x.id) === id);
  if (!b) return;
  try {
    const url = await uploadFile(f);
    await api('/api/admin/books/' + id, json('PUT', {
      title: b.title, author: b.author || '', category_id: b.category_id || 0,
      cover: url, intro: b.intro || '', status: b.status || '连载',
      tags: b.tags || '', publish_at: b.publish_at || ''
    }));
    alert('《' + b.title + '》封面已更新');
    await loadBooks();
  } catch (err) { alert('封面更新失败：' + err.message); }
};

// ---------- 书籍文件导入 ----------
async function loadDirs() {
  try {
    const d = await api('/api/admin/import/dirs');
    $('dirList').innerHTML = (d.items || []).map(it => `<option value="${esc(it.path)}">`).join('');
  } catch (e) { /* 忽略 */ }
}

function renderImport(items) {
    $('importResult').innerHTML = items.length ? `<table style="margin-top:10px">
    <tr><th>文件</th><th>书名</th><th>章节</th><th>分类</th><th>结果</th></tr>
    ${items.map(i => `<tr><td>${esc(i.file || '')}</td><td>${esc(i.title || '-')}</td>
      <td>${i.chapters || 0}</td><td>${esc(i.category || '-')}</td>
      <td>${i.ok ? '<span style="color:#389e0d">已导入</span>' : '<span style="color:#999">' + esc(i.reason || '跳过') + '</span>'}</td></tr>`).join('')}
  </table>` : '';
}

$('importUpload').onclick = async () => {
  const fl = $('book_files').files;
  if (!fl || !fl.length) { $('importMsg').textContent = '先选择 TXT / EPUB / PDF 文件'; return; }
  const kind = 'book';
  const fd = new FormData();
  fd.append('kind', kind);
  for (const f of fl) fd.append('files', f);
  $('importMsg').textContent = `正在导入 ${fl.length} 个文件到书城（自动配封面会慢一点）…`;
  try {
    const ow = $('importOver') && $('importOver').checked ? '?overwrite=1' : '';
    const d = await api('/api/admin/import/upload' + ow, { method: 'POST', body: fd });
    if (!d.job) {
      $('importMsg').textContent = `导入完成：成功 ${d.added || 0} / ${d.total || 0}`;
      renderImport(d.items || []);
    } else {
      let j = d;
      for (let i = 0; i < 600 && j.state !== 'done'; i++) {
        const bt = Number(j.bytes_total || 0), bd = Number(j.bytes_done || 0);
        const bp = bt > 0 ? Math.min(100, Math.round(bd * 100 / bt)) : 0;
        $('importMsg').textContent = `后台解析中：${j.done || 0}/${j.total || 0}`
          + (bt > 0 ? `，已处理 ${fmtSize(bd)} / ${fmtSize(bt)}（${bp}%）` : '') + '（大 PDF 会慢一点）…';
        await new Promise(r => setTimeout(r, 1200));
        j = await api('/api/admin/import/job?job=' + encodeURIComponent(d.job));
      }
      $('importMsg').textContent = `导入完成：成功 ${j.added || 0} / ${j.total || 0}`;
      renderImport(j.items || []);
    }
    $('book_files').value = '';
    await loadBooks(); await loadCats(); if (typeof loadLibrary === 'function') await loadLibrary();
  } catch (e) { $('importMsg').textContent = '导入失败：' + e.message; }
};

// ---------- 分类 ----------
$('addCat').onclick = async () => {
  const name = $('cat_name').value.trim();
  if (!name) { $('catMsg').textContent = '名称不能为空'; return; }
  const maxSort = catCache.length ? Math.max(...catCache.map(x => Number(x.sort) || 0)) + 1 : 0;
  await api('/api/admin/categories', json('POST', { name, sort: maxSort }));
  $('cat_name').value = ''; $('catMsg').textContent = '已添加';
  await loadCats();
};
async function delCat(id) {
  if (!confirm('删除这个分类？')) return;
  await api('/api/admin/categories/' + id, { method: 'DELETE' });
  await loadCats();
}

// ---------- 智能推荐 ----------
async function loadRec() {
  const s = await api('/api/admin/recommend/settings');
  $('rec_on').checked = !!s.enabled;
  $('rec_cat').value = s.cat_weight;
  $('rec_hot').value = s.hot_weight;
  $('rec_new').value = s.new_weight;
  await loadRecPreview();
}

async function loadRecPreview() {
  const d = await api('/api/admin/recommend/preview?size=6');
  $('recPreview').innerHTML = d.items.length ? `<table>
    <tr><th>封面</th><th>书名</th><th>推荐理由</th><th>阅读量</th><th>章节</th></tr>
    ${d.items.map(b => `<tr>
      <td><img src="${esc(b.cover || '')}" onerror="this.style.visibility='hidden'"></td>
      <td>${esc(b.title)}</td>
      <td><span style="background:#fff3ec;color:#e0824f;padding:2px 8px;border-radius:4px;font-size:12px">${esc(b.reason || '')}</span></td>
      <td>${b.views || 0}</td><td>${b.chapter_count || 0}</td></tr>`).join('')}</table>`
    : '<div class="hint">还没有书，先去「书籍」里添加</div>';
  if (d.stats) $('recStats').textContent = `书库共 ${d.stats.books} 本 / ${d.stats.chapters} 章 / 累计阅读 ${d.stats.views} 次`;
}

$('saveRec').onclick = async () => {
  try {
    await api('/api/admin/recommend/settings', json('PUT', {
      enabled: $('rec_on').checked,
      cat_weight: Number($('rec_cat').value || 0),
      hot_weight: Number($('rec_hot').value || 0),
      new_weight: Number($('rec_new').value || 0),
    }));
    $('recMsg').textContent = '已保存';
    await loadRecPreview();
  } catch (e) { $('recMsg').textContent = '保存失败：' + e.message; }
};

// ---------- 书单 ----------
async function loadCollections() {
  try {
    const d = await api('/api/admin/collections');
    $('clList').innerHTML = d.items.length ? d.items.map(c =>
      '<div class="panel" style="margin:0 0 10px"><div class="btnline" style="margin:0 0 8px">'
      + '<b>' + esc(c.title) + '</b><span class="hint" style="margin:0">' + (c.n || 0) + ' 本</span>'
      + '<input class="mini-in" data-bid="' + c.id + '" placeholder="输入书籍ID，逗号分隔" style="width:180px">'
      + '<button class="mini" data-addb="' + c.id + '">加书</button>'
      + '<button class="mini" data-delc="' + c.id + '">删除书单</button></div>'
      + '<div class="hint" style="margin:0">' + esc(c.intro || '') + '</div>'
      + '<div class="hint" style="margin:6px 0 0">' + ((c.books || []).map(b =>
          '<span style="display:inline-block;margin:2px 6px 2px 0">' + esc(b.title)
          + ' <b data-rm="' + c.id + ':' + b.id + '" style="color:#d4380d;cursor:pointer">×</b></span>').join('') || '还没加书')
      + '</div></div>').join('') : '<div class="hint">还没有书单</div>';
    document.querySelectorAll('[data-addb]').forEach(b => b.onclick = async () => {
      const cid = b.dataset.addb, inp = document.querySelector('[data-bid="' + cid + '"]');
      const ids = (inp.value || '').split(/[,\s]+/).map(x => Number(x)).filter(Boolean);
      if (!ids.length) { $('clMsg').textContent = '先填书籍 ID'; return; }
      await api('/api/admin/collections/' + cid + '/books', json('POST', { book_ids: ids }));
      inp.value = ''; $('clMsg').textContent = '已加入 ' + ids.length + ' 本'; loadCollections();
    });
    document.querySelectorAll('[data-rm]').forEach(b => b.onclick = async () => {
      const [cid, bid] = b.dataset.rm.split(':').map(Number);
      await api('/api/admin/collections/' + cid + '/books', json('POST', { book_ids: [bid], remove: true }));
      loadCollections();
    });
    document.querySelectorAll('[data-delc]').forEach(b => b.onclick = async () => {
      if (!confirm('删除这个书单？书不会删')) return;
      await api('/api/admin/collections/' + b.dataset.delc, { method: 'DELETE' }); loadCollections();
    });
  } catch (e) { $('clList').innerHTML = '<div class="err">' + esc(e.message) + '</div>'; }
}

// ---------- 评论 / 用户 ----------
let cmPage = 1, usPage = 1, cmStatus = -1;

async function loadCommentsAdmin(page, status) {
  cmPage = page || cmPage;
  if (status !== undefined) cmStatus = status;
  try {
    const d = await api('/api/admin/comments?page=' + cmPage + '&size=20&status=' + cmStatus);
    $('cmTotal').textContent = '共 ' + d.total + ' 条';
    $('cmTable').innerHTML = d.items.length ? ('<table><tr><th>书 / 位置 / 原段</th><th>昵称</th><th>内容</th><th>赞</th><th>时间</th><th>状态</th><th>操作</th></tr>'
      + d.items.map(c => {
        let loc = '<div>' + esc(c.book_title || ('#' + c.book_id)) + '</div>';
        if (c.chapter_id) loc += '<div class="hint">第 ' + ((c.chapter_idx || 0) + 1) + ' 章' + (c.chapter_title ? ' · ' + esc(c.chapter_title) : '') + (c.para ? ' · 第 ' + c.para + ' 段' : '') + '</div>';
        else loc += '<div class="hint">书评</div>';
        if (c.quote) loc += '<div class="hint" style="max-width:260px;color:#666">“' + esc(c.quote) + '”</div>';
        return '<tr><td>' + loc + '</td><td>' + esc(c.nickname || '')
        + '</td><td style="max-width:300px">' + esc(c.content) + (c.status ? '' : ' <b style="color:#d4380d">[已隐藏]</b>')
        + '</td><td>' + (c.likes || 0) + '</td><td>' + esc((c.created_at || '').slice(5, 16)) + '</td>'
        + '<td>' + (c.status ? '已显示' : '<b style="color:#d4380d">待审/隐藏</b>') + '</td>'
        + '<td><button class="mini" data-h="' + c.id + '">' + (c.status ? '隐藏' : '显示') + '</button> '
        + '<button class="mini" data-p="' + c.id + '">' + (c.pinned ? '取消置顶' : '置顶') + '</button> '
        + '<button class="mini" data-d="' + c.id + '">删除</button></td></tr>';
      }).join('') + '</table>')
      : '<div class="hint">还没有评论</div>';
    bindCommentsAdmin(d.total);
  } catch (e) { $('cmTable').innerHTML = '<div class="err">' + esc(e.message) + '</div>'; }
}

function bindCommentsAdmin(total) {
  document.querySelectorAll('#cmTable [data-h]').forEach(b => {
    b.onclick = async () => {
      try {
        await api('/api/admin/comments/' + b.dataset.h + '/status', json('POST', { status: b.textContent === '隐藏' ? 0 : 1 }));
        loadCommentsAdmin();
      } catch (e) { $('cmMsg').textContent = '操作失败：' + e.message; }
    };
  });
  document.querySelectorAll('#cmTable [data-p]').forEach(b => {
    b.onclick = async () => {
      try {
        await api('/api/admin/comments/' + b.dataset.p + '/pin', json('POST', { pinned: b.textContent === '置顶' ? 1 : 0 }));
        loadCommentsAdmin();
      } catch (e) { $('cmMsg').textContent = '操作失败：' + e.message; }
    };
  });
  document.querySelectorAll('#cmTable [data-d]').forEach(b => {
    b.onclick = async () => {
      if (!confirm('删除这条评论？')) return;
      try { await api('/api/admin/comments/' + b.dataset.d, { method: 'DELETE' }); loadCommentsAdmin(); }
      catch (e) { $('cmMsg').textContent = '删除失败：' + e.message; }
    };
  });
}

async function loadUsersAdmin(page) {
  usPage = page || usPage;
  try {
    const d = await api('/api/admin/users?page=' + usPage + '&size=20');
    $('usTotal').textContent = '共 ' + d.total + ' 个用户';
    $('usTable').innerHTML = d.items.length ? ('<table><tr><th>用户名</th><th>昵称</th><th>邮箱</th><th>角色</th><th>IP 地址</th><th>书</th><th>评论</th><th>注册</th><th>书库公开</th><th>账号</th></tr>'
      + d.items.map(u => '<tr><td>' + esc(u.username) + '</td><td>' + esc(u.nickname || '') + '</td><td>' + esc(u.email || '—') + '</td><td>' + (u.role === 'author' ? '作者' : '读者') + '</td><td style="font-family:monospace">' + esc(u.last_ip || '—') + '</td><td>' + (u.books || 0) + '</td>'
        + '<td>' + (u.comments || 0) + '</td><td>' + esc((u.created_at || '').slice(0, 10)) + '</td>'
        + '<td><button class="mini" data-p="' + u.id + '" data-v="' + (u.public ? 0 : 1) + '">' + (u.public ? '已公开·点此关闭' : '仅自己·点此公开') + '</button></td>'
        + '<td><button class="mini" data-e="' + u.id + '" data-v="' + (u.enabled ? 0 : 1) + '">' + (u.enabled ? '正常·点此停用' : '已停用·点此恢复') + '</button> '
        + ((localStorage.getItem('novel:adminRole') || 'owner') === 'owner' ? '<button class="mini" data-pw="' + u.id + '">重置密码</button> <button class="mini" data-del="' + u.id + '">删除</button>' : '') + '</td></tr>').join('') + '</table>')
      : '<div class="hint">还没有人注册</div>';
    document.querySelectorAll('#usTable [data-p]').forEach(b => {
      b.onclick = async () => {
        try { await api('/api/admin/users/' + b.dataset.p + '/public', json('POST', { on: Number(b.dataset.v) })); loadUsersAdmin(); }
        catch (e) { $('usMsg').textContent = '操作失败：' + e.message; }
      };
    });
    document.querySelectorAll('#usTable [data-pw]').forEach(b => {
      b.onclick = async () => {
        try {
          const r = await api('/api/admin/users/' + b.dataset.pw + '/pwd', { method: 'POST' });
          $('usMsg').textContent = '临时密码：' + r.password + '（发给对方，登录后请他自己改）';
        } catch (e) { $('usMsg').textContent = '操作失败：' + e.message; }
      };
    });
    document.querySelectorAll('#usTable [data-e]').forEach(b => {
      b.onclick = async () => {
        try { await api('/api/admin/users/' + b.dataset.e + '/enable', json('POST', { on: Number(b.dataset.v) })); loadUsersAdmin(); }
        catch (e) { $('usMsg').textContent = '操作失败：' + e.message; }
      };
    });
    document.querySelectorAll('#usTable [data-del]').forEach(b => {
      b.onclick = async () => {
        const name = (b.closest('tr') && b.closest('tr').children[0] ? b.closest('tr').children[0].textContent : '该用户');
        if (!confirm('删除用户「' + name + '」？其书籍、评论、书架和阅读记录会一起删除，且不可恢复。')) return;
        try { await api('/api/admin/users/' + b.dataset.del, { method: 'DELETE' }); $('usMsg').textContent = '已删除：' + name; loadUsersAdmin(); }
        catch (e) { $('usMsg').textContent = '删除失败：' + e.message; }
      };
    });
  } catch (e) { $('usTable').innerHTML = '<div class="err">' + esc(e.message) + '</div>'; }
}

async function loadMailAdmin() {
  if ((localStorage.getItem('novel:adminRole') || 'owner') !== 'owner') return;
  try {
    const d = await api('/api/admin/mail');
    $('mailSite').value = d.site_url || '';
    $('mailHost').value = d.host || '';
    $('mailPort').value = d.port || 465;
    $('mailSec').value = d.security || 'ssl';
    $('mailFrom').value = d.from_addr || '';
    $('mailUser').value = d.user || '';
    $('mailEnabled').checked = !!d.enabled;
    $('mailMsg').textContent = d.pass_set ? '已保存 SMTP 密码/授权码；改密码时再填新的。' : '还没有保存 SMTP 密码/授权码。';
  } catch (e) { $('mailMsg').textContent = '加载失败：' + e.message; }
}

async function saveMailAdmin() {
  try {
    await api('/api/admin/mail', json('PUT', {
      enabled: $('mailEnabled').checked ? 1 : 0,
      host: $('mailHost').value.trim(),
      port: Number($('mailPort').value || 465),
      security: $('mailSec').value,
      user: $('mailUser').value.trim(),
      from_addr: $('mailFrom').value.trim(),
      password: $('mailPass').value.trim(),
      site_url: $('mailSite').value.trim()
    }));
    $('mailPass').value = '';
    $('mailMsg').textContent = '邮件设置已保存';
    loadMailAdmin();
  } catch (e) { $('mailMsg').textContent = '保存失败：' + e.message; }
}

async function testMailAdmin() {
  try {
    await api('/api/admin/mail/test', json('POST', { to: $('mailTestTo').value.trim() }));
    $('mailMsg').textContent = '测试邮件已发送，请查收（也看看垃圾箱）';
  } catch (e) { $('mailMsg').textContent = '测试失败：' + e.message; }
}

document.addEventListener('DOMContentLoaded', () => {
  const r0 = document.getElementById('clAdd'); if (r0) r0.onclick = async () => {
    const t = document.getElementById('cl_title').value.trim();
    if (!t) { document.getElementById('clMsg').textContent = '先填书单名'; return; }
    const d = await api('/api/admin/collections', json('POST', { title: t, intro: document.getElementById('cl_intro').value.trim() }));
    document.getElementById('cl_title').value = ''; document.getElementById('cl_intro').value = '';
    document.getElementById('clMsg').textContent = '已新建书单 #' + d.id + '，可在下面加书';
    loadCollections();
  };
  const r0b = document.getElementById('clRefresh'); if (r0b) r0b.onclick = () => loadCollections();
  const r1 = document.getElementById('cmRefresh'); if (r1) r1.onclick = () => loadCommentsAdmin(1);
  const r1a = document.getElementById('cmPending'); if (r1a) r1a.onclick = () => loadCommentsAdmin(1, 0);
  const r1b = document.getElementById('cmAll'); if (r1b) r1b.onclick = () => loadCommentsAdmin(1, -1);
  const r2 = document.getElementById('usRefresh'); if (r2) r2.onclick = () => { loadUsersAdmin(1); loadMailAdmin(); };
  const ms = document.getElementById('mailSave'); if (ms) ms.onclick = saveMailAdmin;
  const mt = document.getElementById('mailTest'); if (mt) mt.onclick = testMailAdmin;
});

/* ---------- 本地书库（书城单目录） ---------- */
let libBound = false, libPoll = 0;
function libPct(j) {
  const t = Number(j.total || 0), d = Number(j.done || 0);
  return t ? Math.min(100, Math.round(d * 100 / t)) : 0;
}
function libKindName(k) { return '书城'; }
function paintLibraryJob(j) {
  const box = $('libProgress');
  if (!box) return;
  const pct = libPct(j);
  box.innerHTML = `<div class="hint">${libKindName(j.kind)}${j.state === 'running' ? '扫描中' : (j.state === 'failed' ? '扫描失败' : '扫描完成')}：${j.done || 0}/${j.total || 0}，新增 ${j.added || 0}，更新 ${j.updated || 0}，跳过 ${j.skipped || 0}，失败 ${j.failed || 0}</div>
    <div style="height:6px;background:#eef0f3;border-radius:999px;overflow:hidden;margin-top:6px"><i style="display:block;height:100%;width:${pct}%;background:#ff5a2c;transition:width .2s"></i></div>`;
  const fail = $('libFailures');
  if (fail) fail.innerHTML = (j.failures && j.failures.length)
    ? '<table><tr><th>文件</th><th>原因</th></tr>' + j.failures.map(x => `<tr><td>${esc(x.file || '')}</td><td>${esc(x.reason || '')}</td></tr>`).join('') + '</table>'
    : '暂无失败';
  if (j.state === 'done' || j.state === 'failed') {
    $('libMsg').textContent = j.state === 'done' ? (libKindName(j.kind) + '扫描完成，可以刷新列表查看。') : ('扫描失败：' + (j.error || ''));
    clearInterval(libPoll); libPoll = 0;
    loadLibrary(); loadBooks(); loadCats();
  }
}
async function loadLibrary() {
  if ((localStorage.getItem('novel:adminRole') || 'owner') !== 'owner') return;
  try {
    const d = await api('/api/admin/library');
    const c = d.config || {};
    const bd = $('libBookDir'); if (bd && !libPoll) bd.value = c.book_dir || c.dir || '';
    const rec = $('libRec'); if (rec) rec.checked = c.recursive !== false;
    const inc = $('libInc'); if (inc) inc.checked = c.incremental !== false;
    const au = $('libAuto'); if (au) au.checked = c.auto !== false;
    const okBook = d.book_exists !== false;
    $('libMsg').textContent = (okBook ? '书城目录可访问' : '书城目录不存在（先去应用设置授权）')
      + (c.last_scan_at ? '；上次扫描：' + c.last_scan_at : '')
      + (c.auto ? '；自动扫描已开启' : '；自动扫描已关闭');
    $('libStats').innerHTML = `书城 <b>${d.stats.books_text || 0}</b> 本（文件 ${d.stats.files_text || 0} 个）`
      + (d.last && d.last.finished_at ? `；上次扫描新增 ${d.last.added || 0}、更新 ${d.last.updated || 0}、跳过 ${d.last.skipped || 0}、失败 ${d.last.failed || 0}` : '');
    const fd = await api('/api/admin/library/files?limit=80&kind=book');
    $('libFiles').innerHTML = (fd.items && fd.items.length)
      ? '<table><tr><th>文件</th><th>书名</th><th>状态</th><th>更新时间</th></tr>' + fd.items.map(x => `<tr><td title="${esc(x.path)}">${esc(x.path.split('/').pop())}</td><td>${esc(x.title || '-')}</td><td>${x.status === 'ok' ? '已入库' : (x.status === 'ignored' ? '已删除' : esc(x.error || x.status))}</td><td>${esc(x.updated_at || '')}</td></tr>`).join('') + '</table>'
      : '还没有扫描记录';
  } catch (e) { $('libMsg').textContent = '加载失败：' + e.message; }
}
async function saveLibraryDirs() {
  try {
    const d = await api('/api/admin/library/config', json('POST', {
      book_dir: $('libBookDir').value.trim(),
      recursive: $('libRec').checked,
      incremental: $('libInc').checked,
      auto: $('libAuto') ? $('libAuto').checked : true
    }));
    $('libMsg').textContent = '已保存书城目录：' + d.config.book_dir + (d.book_exists ? '' : '（不可访问）');
  } catch (e) { $('libMsg').textContent = '保存失败：' + e.message; }
}
async function scanLibrary(kind) {
  const dir = $('libBookDir').value.trim();
  if (!dir) { $('libMsg').textContent = '先填写书城目录'; return; }
  clearInterval(libPoll); libPoll = 0;
  const btn = $('libScanBook');
  if (btn) btn.disabled = true;
  $('libMsg').textContent = '正在启动书城扫描…';
  try {
    // 扫描前先把两个目录都保存，避免下次打开又被旧值覆盖
    await saveLibraryDirs();
    const j = await api('/api/admin/library/scan', json('POST', {
      kind, dir, recursive: $('libRec').checked, incremental: $('libInc').checked
    }));
    paintLibraryJob(j);
    libPoll = setInterval(async () => {
      try {
        const cur = await api('/api/admin/library/scan/status?job=' + encodeURIComponent(j.job));
        paintLibraryJob(cur);
      } catch (e) { /* 单次轮询失败继续 */ }
    }, 1200);
  } catch (e) { $('libMsg').textContent = '启动失败：' + e.message; }
  finally { if (btn) btn.disabled = false; }
}
function bindLibrary() {
  if (libBound) return; libBound = true;
  $('libSaveBook').onclick = saveLibraryDirs;
  $('libScanBook').onclick = () => scanLibrary('book');
  $('libRefresh').onclick = () => loadLibrary();
}

async function boot() {
  const who = $('admWho');
  const role = localStorage.getItem('novel:adminRole') || 'owner';
  if (who) who.textContent = ({ owner: '站长', editor: '编辑' }[role] || '站长');
  const wrapMain = $('main'); if (wrapMain) wrapMain.style.display = 'block';
  // 站长拥有全部权限：书籍/章节/审核/工具都保留；编辑账号只隐藏站长级入口
  document.querySelectorAll('.tabs button').forEach(b => {
    if (role !== 'owner' && (b.dataset.tab === 'review' || b.dataset.tab === 'tools')) b.style.display = 'none';
    if (role === 'owner' && b.dataset.tab === 'chapters') b.style.display = 'none';
  });
  const chPane = document.getElementById('tab-chapters');
  if (role === 'owner' && chPane) chPane.style.display = 'none';
  // 书库对编辑也开放，因为上传书籍入口在这里；目录配置/扫描/统计仍只给站长
  document.querySelectorAll('#tab-library .owner-only').forEach(el => { el.style.display = role === 'owner' ? '' : 'none'; });
  api('/api/about').then(d => {
    const v = $('admVer'); if (v) v.textContent = 'v' + (d.version || '--');
  }).catch(() => { });

  $('loginPanel').style.display = 'none';
  $('main').style.display = 'block';
  try {
    await loadCats();
    await Promise.all([loadBooks(), loadRec(), loadCommentsAdmin(1), loadUsersAdmin(1), loadMailAdmin()]);
    loadCoverLib();
    loadTagOps();
    await loadDirs();
    checkServerOutdated();
  } catch (e) { console.warn(e); }
}

if (token) boot();

/* ---------- 1.11.0 章节草稿/定时发布 ---------- */
let chBookId = 0, chBound = false;
async function initChapters() {
  try {
    const d = await api('/api/admin/books?size=500');
    const sel = $('chBook');
    if (sel && !sel.options.length) {
      sel.innerHTML = d.items.map(b => `<option value="${b.id}">${esc(b.title)}（${b.chapter_count}章）</option>`).join('');
    }
    if (!chBound) {
      chBound = true;
      sel.onchange = () => { chBookId = Number(sel.value); loadChapterList(); };
      $('chNew').onclick = () => openChapter(null);
      $('chSave').onclick = saveChapter;
      $('chCancel').onclick = () => { $('chEditPanel').style.display = 'none'; };
      $('chDelSel').onclick = async () => {
        const ids = [...document.querySelectorAll('.chck:checked')].map(x => Number(x.value));
        if (!ids.length) return alert('先勾选章节');
        if (!confirm('删除 ' + ids.length + ' 章？不可恢复')) return;
        try { const r = await api('/api/admin/chapters/batch-del', json('POST', { ids })); alert('已删除 ' + r.count + ' 章'); loadChapterList(); }
        catch (e) { alert('失败：' + e.message); }
      };
    }
    if (sel.value) { chBookId = Number(sel.value); loadChapterList(); }
  } catch (e) { alert('读取书籍失败：' + e.message); }
}
function openChapter(ch) {
  $('chEditTitle').textContent = ch ? '编辑章节「' + ch.title + '」' : '新增章节';
  $('chId').value = ch ? ch.id : '';
  $('chTitle').value = ch ? ch.title : '';
  $('chContent').value = ch ? (ch.content || '') : '';
  $('chStatus').value = ch && Number(ch.status) === 0 ? '0' : '1';
  $('chPublish').value = ch ? (ch.publish_at || '') : '';
  $('chMsg').textContent = '';
  $('chEditPanel').style.display = 'block';
  window.scrollTo({ top: 0, behavior: 'smooth' });
}
async function loadChapterList() {
  if (!chBookId) return;
  try {
    const d = await api('/api/admin/books/' + chBookId + '/chapters');
    const items = Array.isArray(d) ? d : (d.items || []);
    $('chList').innerHTML = items.length ? `<table>
      <tr><th>选</th><th>序</th><th>标题</th><th>字数</th><th>状态</th><th>定时</th><th>操作</th></tr>
      ${items.map(c => {
        const draft = Number(c.status) === 0;
        const future = c.publish_at && c.publish_at > new Date().toISOString().slice(0, 16).replace('T', ' ');
        const tag = draft ? '草稿' : (future ? '待发布' : '已上线');
        return `<tr>
          <td><input type="checkbox" class="chck" value="${c.id}"></td>
          <td>${c.idx}</td><td>${esc(c.title)}</td><td>${c.len}</td>
          <td><span class="tag ${draft ? 'warn' : ''}">${tag}</span></td>
          <td>${esc(c.publish_at || '-')}</td>
          <td><button class="mini" data-edit="${c.id}">编辑</button>
          <button class="mini" data-del="${c.id}">删除</button></td></tr>`;
      }).join('')}</table>` : '<div class="hint">这本书还没有章节</div>';
    document.querySelectorAll('[data-edit]').forEach(b => b.onclick = () => editChapter(Number(b.dataset.edit)));
    document.querySelectorAll('[data-del]').forEach(b => b.onclick = async () => {
      if (!confirm('删除这一章？不可恢复')) return;
      try { await api('/api/admin/chapters/' + Number(b.dataset.del), { method: 'DELETE' }); loadChapterList(); }
      catch (e) { alert('失败：' + e.message); }
    });
  } catch (e) { $('chList').innerHTML = '<div class="hint">读取失败：' + esc(e.message) + '</div>'; }
}
async function editChapter(id) {
  try { const ch = await api('/api/admin/chapters/' + id); openChapter(ch); }
  catch (e) { alert('读取失败：' + e.message); }
}
async function saveChapter() {
  const t = $('chTitle').value.trim();
  if (!t) { $('chMsg').textContent = '章节标题不能为空'; return; }
  const body = { title: t, content: $('chContent').value, status: Number($('chStatus').value),
                 publish_at: $('chPublish').value.trim() };
  const id = $('chId').value;
  try {
    $('chMsg').textContent = '保存中…';
    if (id) await api('/api/admin/chapters/' + id, json('PUT', body));
    else await api('/api/admin/books/' + chBookId + '/chapters', json('POST', body));
    $('chMsg').textContent = '已保存';
    $('chEditPanel').style.display = 'none';
    loadChapterList(); loadBooks();
  } catch (e) { $('chMsg').textContent = '保存失败：' + e.message; }
}

/* ---------- 1.11.0 CSV 导出 ---------- */
async function exportCsv(kind) {
  try {
    const r = await fetch('/api/admin/export/' + kind + '.csv', { headers: { 'X-Admin-Token': token } });
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const blob = await r.blob();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = kind + '-' + new Date().toISOString().slice(0, 10) + '.csv';
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 3000);
  } catch (e) { alert('导出失败：' + e.message); }
}

/* ---------- 1.11.0 后台快捷键 ---------- */
document.addEventListener('keydown', e => {
  if (e.ctrlKey && e.key === 's') { e.preventDefault(); if ($('main').style.display !== 'none') saveBook(); }
  if (e.ctrlKey && e.key === 'k') { e.preventDefault(); const q = document.querySelector('#tab-books input,#searchBook,.search'); if (q) q.focus(); }
});

/* ---------- 1.12.0 封面库 / 备份 / 留存 / 章节流失 ---------- */
async function loadCoverLib() {
  const box = $('coverLib');
  if (!box) return;
  try {
    const d = await api('/api/admin/covers');
    box.innerHTML = (d.items || []).length ? d.items.map(it => `
      <div style="position:relative;border:1px solid #eee;border-radius:8px;overflow:hidden;background:#fafafa">
        <img src="${esc(it.url)}" style="width:100%;height:140px;object-fit:cover;display:block;cursor:pointer" data-cv="${esc(it.url)}">
        <div style="font-size:11px;color:#999;padding:4px 6px">${(it.size / 1024).toFixed(0)}KB · 用 ${it.used} 本</div>
        <button class="mini" data-cd="${esc(it.url)}" style="position:absolute;right:4px;top:4px;background:#ff5a24;color:#fff;border:0">删</button>
      </div>`).join('') : '<div class="hint">还没有封面，点上面「封面图片」上传就会进这里</div>';
    box.querySelectorAll('[data-cv]').forEach(img => img.onclick = () => {
      $('b_cover').value = img.getAttribute('data-cv');
      showCover(img.getAttribute('data-cv'));
      window.scrollTo({ top: 0, behavior: 'smooth' });
      alert('已填入封面，记得点「保存书籍」');
    });
    box.querySelectorAll('[data-cd]').forEach(b => b.onclick = async () => {
      if (!confirm('删除这张封面文件？用它的书会变成没封面')) return;
      try { await api('/api/admin/covers/' + encodeURIComponent(b.getAttribute('data-cd').replace('/uploads/', '')), { method: 'DELETE' }); loadCoverLib(); }
      catch (e) { alert('删除失败：' + e.message); }
    });
  } catch (e) { box.innerHTML = '<div class="hint">读取失败：' + esc(e.message) + '</div>'; }
}

async function loadBackups() {
  const box = $('bkList');
  if (!box) return;
  const btn = $('bkNow');
  if (btn && !btn.__b) {
    btn.__b = 1;
    btn.onclick = async () => {
      btn.disabled = true; btn.textContent = '备份中…';
      try {
        const enc = $('bkEnc') && $('bkEnc').checked ? '?encrypt=1' : '?encrypt=0';
        const d = await api('/api/admin/backups' + enc, { method: 'POST' }); alert('备份完成：' + d.name); loadBackups();
      }
      catch (e) { alert('备份失败：' + e.message); }
      btn.disabled = false; btn.textContent = '立即备份';
    };
  }
  const dbtn = $('bkDelta');
  if (dbtn && !dbtn.__b) {
    dbtn.__b = 1;
    dbtn.onclick = async () => {
      dbtn.disabled = true; dbtn.textContent = '导出中…';
      try { const d = await api('/api/admin/backups/delta', { method: 'POST' }); alert('增量备份完成：' + d.name + '（' + d.rows + ' 行）'); loadBackups(); }
      catch (e) { alert('增量备份失败：' + e.message); }
      dbtn.disabled = false; dbtn.textContent = '增量备份';
    };
  }
  try {
    const d = await api('/api/admin/backups');
    box.innerHTML = (d.items || []).length ? `<table>
      <tr><th>文件</th><th>类型</th><th>大小</th><th>时间</th><th>操作</th></tr>
      ${d.items.map(x => `<tr><td>${esc(x.name)}</td><td>${x.kind === 'delta' ? '增量' : (x.kind === 'enc' ? '整库·加密' : (x.kind === 'legacy' ? '旧整库' : '整库'))}</td>
        <td>${(x.size / 1024).toFixed(0)}KB</td><td>${esc(x.at)}</td>
        <td><button class="mini" data-bd="${esc(x.name)}">下载</button>
        <button class="mini" data-bl="${esc(x.name)}">外链</button>
        <button class="mini" data-br="${esc(x.name)}">恢复</button>
        <button class="mini gray" data-bx="${esc(x.name)}">删除</button></td></tr>`).join('')}</table>
      <div class="hint" style="margin-top:8px">下载接口需要后台令牌，直接点浏览器链接会 401；这里的「下载」已带令牌。</div>`
      : '<div class="hint">还没有备份</div>';
    box.querySelectorAll('[data-bl]').forEach(b => b.onclick = async () => {
      try {
        const d0 = await api('/api/admin/backups/' + encodeURIComponent(b.getAttribute('data-bl')) + '/link');
        prompt('30 分钟有效，可在别的电脑/手机打开下载：', d0.url);
      } catch (e) { alert('生成外链失败：' + e.message); }
    });
    box.querySelectorAll('[data-bd]').forEach(b => b.onclick = async () => {
      try {
        const r = await fetch('/api/admin/backups/' + encodeURIComponent(b.getAttribute('data-bd')), { headers: { 'X-Admin-Token': token } });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        const blob = await r.blob(), a = document.createElement('a');
        a.href = URL.createObjectURL(blob); a.download = b.getAttribute('data-bd');
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 3000);
      } catch (e) { alert('下载失败：' + e.message); }
    });
    box.querySelectorAll('[data-br]').forEach(b => b.onclick = async () => {
      const name = b.getAttribute('data-br');
      const isDelta = name.endsWith('.sql');
      if (!confirm(isDelta ? '这是增量备份，会把它包含的变更回放到当前库，继续？' : '确定把整站数据恢复到「' + name + '」？当前数据会被覆盖。')) return;
      if (!isDelta && !confirm('再确认一次：恢复后当前新增的书/评论会丢失，继续？')) return;
      try { await api('/api/admin/backups/' + encodeURIComponent(name) + '/restore', { method: 'POST' }); alert('已恢复，请刷新页面'); }
      catch (e) { alert('恢复失败：' + e.message); }
    });
    box.querySelectorAll('[data-bx]').forEach(b => b.onclick = async () => {
      const name = b.getAttribute('data-bx');
      if (!confirm('删除备份「' + name + '」？删除后不能用于恢复，当前站点数据不受影响。')) return;
      try { await api('/api/admin/backups/' + encodeURIComponent(name), { method: 'DELETE' }); loadBackups(); }
      catch (e) { alert('删除失败：' + e.message); }
    });
  } catch (e) { box.innerHTML = '<div class="hint">读取失败：' + esc(e.message) + '</div>'; }
}

async function loadRetention() {
  try {
    const d = await api('/api/admin/retention');
    const cards = [['次日留存', d.retention.d1 + '%'], ['3日留存', d.retention.d3 + '%'], ['7日留存', d.retention.d7 + '%']];
    $('retCards').innerHTML = cards.map(c => `<div style="flex:1;min-width:110px;background:#fafafa;border-radius:10px;padding:12px">
      <div style="font-size:12px;color:#999">${c[0]}</div><div style="font-size:22px;font-weight:700;color:#ff5a24;margin-top:2px">${c[1]}</div></div>`).join('');
    $('retDays').innerHTML = (d.daily || []).map(x => `${x.day} · 读者 ${x.readers} 人 · ${Math.round((x.seconds || 0) / 60)} 分钟`).join('<br>') || '暂无数据';
  } catch (e) { $('retCards').innerHTML = '<div class="hint">留存读取失败：' + esc(e.message) + '</div>'; }
}

async function loadConversion() {
  const sel = $('convBook');
  if (sel && !sel.options.length) {
    const d = await api('/api/admin/books?size=500').catch(() => ({ items: [] }));
    sel.innerHTML = '<option value="0">全站</option>' + d.items.map(b => `<option value="${b.id}">${esc(b.title)}</option>`).join('');
    $('convGo').onclick = loadConversion;
    sel.onchange = loadConversion;
  }
  const id = Number((sel && sel.value) || 0);
  try {
    const d = await api('/api/admin/conversion?days=30&book=' + id);
    $('convBox').innerHTML = '<table><tr><th>阶段</th><th>人数</th><th>占浏览</th><th>上一步转化</th></tr>' +
      d.items.map((x, i) => `<tr><td>${esc(x.name)}</td><td>${x.n}</td><td>${x.rate}%</td><td>${i ? x.step + '%' : '—'}</td></tr>`).join('') +
      '</table><div class="hint">近 30 天，按设备去重；曝光取书籍累计浏览量。</div>';
  } catch (e) { $('convBox').innerHTML = '<div class="err">' + esc(e.message) + '</div>'; }
}

async function loadSearchWords() {
  try {
    const d = await api('/api/admin/search-words?days=90');
    const top = (d.top || []).map(x => `${esc(x.kw)} ×${x.n}${x.zero ? '（零结果 ' + x.zero + '）' : ''}`).join('　·　') || '暂无';
    const zero = (d.zero || []).map(x => `${esc(x.kw)} ×${x.n}`).join('　·　') || '无';
    $('swBox').innerHTML = `<div>总搜索 ${d.total} 次</div><div style="margin-top:6px">热门：${top}</div>
      <div style="margin-top:6px;color:#c0392b">零结果：${zero}</div>`;
    const b = $('swGo'); if (b) b.onclick = loadSearchWords;
  } catch (e) { $('swBox').innerHTML = '<div class="err">' + esc(e.message) + '</div>'; }
}

async function fillFunBooks() {
  const sel = $('funBook');
  if (!sel || sel.options.length) return;
  const d = await api('/api/admin/books?size=500').catch(() => ({ items: [] }));
  sel.innerHTML = d.items.map(b => `<option value="${b.id}">${esc(b.title)}（${b.chapter_count}章）</option>`).join('');
  $('funGo').onclick = showFunnel;
  if (d.items.length) showFunnel();
}

async function showFunnel() {
  const id = Number($('funBook').value || 0);
  if (!id) return;
  try {
    const d = await api('/api/admin/books/' + id + '/funnel');
    const worst = d.chapters.slice().sort((a, b) => b.drop - a.drop)[0];
    $('funList').innerHTML = `${worst && worst.drop ? `<div style="color:#ff5a24;margin-bottom:8px">掉人最多：${esc(worst.title)}，掉了 ${worst.drop} 人（留下 ${worst.keep}%）</div>` : ''}
      <table><tr><th>章</th><th>标题</th><th>还在读</th><th>本章流失</th><th>留存</th></tr>
      ${d.chapters.map(c => `<tr><td>${c.idx}</td><td>${esc(c.title)}</td><td>${c.readers}</td>
        <td style="color:${c.drop > 0 ? '#c0392b' : '#999'}">${c.drop ? '-' + c.drop : 0}</td><td>${c.keep}%</td></tr>`).join('')}</table>`;
  } catch (e) { $('funList').innerHTML = '<div class="hint">读取失败：' + esc(e.message) + '</div>'; }
}

async function showBookStats(id) {
  try {
    const d = await api('/api/admin/books/' + id + '/stats');
    const f = await api('/api/admin/books/' + id + '/funnel').catch(() => null);
    const worst = f && f.chapters && f.chapters.length ? f.chapters.slice().sort((a, b) => b.drop - a.drop)[0] : null;
    alert('《' + d.book.title + '》\n章节：' + d.chapters + '\n在读人数：' + d.readers +
      '\n评论：' + d.comments + '\n累计阅读：' + d.read_minutes + ' 分钟\n读完率：' + d.finish_rate + '%' +
      (worst && worst.drop ? '\n掉人最多：' + worst.title + '（-' + worst.drop + ' 人，留 ' + worst.keep + '%）' : ''));
  } catch (e) { alert('查询失败：' + e.message); }
}

/* ---------- 1.13.0 首页标签运营位 ---------- */
async function loadTagOps() {
  const box = $('tagOpsIn');
  if (!box) return;
  try {
    const d = await api('/api/admin/tag-ops');
    box.value = (d.items || []).map(x => (x.title || '') + '|' + (x.tags || []).join(',')).join('\n');
  } catch (e) { }
  const btn = $('tagOpsSave');
  if (btn && !btn.__b) {
    btn.__b = 1;
    btn.onclick = async () => {
      const items = box.value.split('\n').map(line => {
        const [t, tags] = line.split('|');
        return { title: (t || '').trim(), tags: (tags || '').split(/[,，\s]+/).filter(Boolean) };
      }).filter(x => x.tags.length).slice(0, 6);
      try {
        const r = await api('/api/admin/tag-ops', json('POST', { items }));
        $('tagOpsMsg').textContent = '已保存 ' + r.count + ' 个运营位（前台首页已生效）';
      } catch (e) { $('tagOpsMsg').textContent = '保存失败：' + e.message; }
    };
  }
}
