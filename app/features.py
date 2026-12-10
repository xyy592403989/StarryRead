"""1.12.0–1.14.x 的扩展接口：备份列表/恢复、封面库、留存漏斗、标签、运营位、行为事件、转化与搜索热度。

从 main.py 拆出来的独立路由模块；依赖项在模块导入时从 main 取，运行期不再反向引用业务逻辑。
"""
import io
import re
import sqlite3
import time
import zipfile
from pathlib import Path

from fastapi import APIRouter, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from main import (APP_VERSION, BACKUP_DIR, DATA_DIR, DB_PATH, PUB_BOOKS,
                  TTS_DIR, UPLOAD_DIR, _CACHE, admin_password, audit, cover_thumb,
                  cur_user, db, make_backup, now, require_admin, rows, settings_dict)

router = APIRouter()


@router.get("/api/admin/covers")
def admin_covers(x_admin_token: str = Header(default="")):
    """本地封面库：列出 uploads 里的图，标出被几本书用。"""
    require_admin(x_admin_token)
    with db() as c:
        used = {}
        for r in c.execute("SELECT cover FROM books WHERE COALESCE(cover,'') LIKE '/uploads/%'").fetchall():
            k = (r["cover"] or "").replace("/uploads/", "")
            used[k] = used.get(k, 0) + 1
    items = []
    for p in sorted(UPLOAD_DIR.glob("*"), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.suffix.lower() not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
            continue
        items.append({"url": "/uploads/" + p.name, "size": p.stat().st_size, "used": used.get(p.name, 0)})
    return {"items": items[:200]}


@router.post("/api/admin/covers/attach")
def admin_cover_attach(body: dict, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    book_id = int(body.get("book_id") or 0)
    url = str(body.get("url") or "")
    if not book_id or not url.startswith("/uploads/"):
        raise HTTPException(400, "参数不对")
    if not (UPLOAD_DIR / Path(url).name).exists():
        raise HTTPException(400, "封面文件不存在")
    with db() as c:
        c.execute("UPDATE books SET cover=? WHERE id=?", (url, book_id))
    _CACHE.clear()
    return {"ok": True}


@router.delete("/api/admin/covers/{name}")
def admin_cover_delete(name: str, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    p = UPLOAD_DIR / Path(name).name
    if p.exists():
        try: p.unlink()
        except Exception: pass
    return {"ok": True}


@router.get("/api/admin/retention")
def admin_retention(days: int = 14, x_admin_token: str = Header(default="")):
    """留存曲线：按设备首次阅读日，算次日/3日/7日回访率。"""
    require_admin(x_admin_token)
    days = min(60, max(7, days))
    with db() as c:
        rs = c.execute("SELECT device, day FROM read_time GROUP BY device, day").fetchall()
        draw = c.execute("SELECT day, COUNT(DISTINCT device) AS n, SUM(seconds) AS s FROM read_time "
                         "GROUP BY day ORDER BY day DESC LIMIT ?", (days,)).fetchall()
    first, dayset = {}, {}
    for r in rs:
        d, day = r["device"], r["day"]
        dayset.setdefault(d, set()).add(day)
        first[d] = min(first.get(d, day), day)
    def add(d0, n):
        import datetime
        dt = datetime.date.fromisoformat(d0) + datetime.timedelta(days=n)
        return dt.isoformat()
    out = {}
    for n in (1, 3, 7):
        denom = sum(1 for d0 in first.values() if add(d0, 0) and True)
        num = sum(1 for d, d0 in first.items() if add(d0, n) in dayset.get(d, set()))
        out["d%d" % n] = round((num / denom) * 100, 1) if denom else 0
    daily = [{"day": r["day"], "readers": r["n"], "seconds": r["s"]} for r in draw]
    return {"retention": out, "daily": daily}


@router.get("/api/admin/books/{book_id}/funnel")
def admin_book_funnel(book_id: int, x_admin_token: str = Header(default="")):
    """章节流失：每章还剩多少人在读（按最后阅读章节统计），掉人最多的一章一眼看到。"""
    require_admin(x_admin_token)
    with db() as c:
        chs = c.execute("SELECT id, idx, title FROM chapters WHERE book_id=? AND " + CH_PUB_PLAIN +
                        " ORDER BY idx, id", (book_id,)).fetchall()
        readers = c.execute("SELECT COUNT(DISTINCT device) FROM chapter_reads WHERE book_id=?", (book_id,)).fetchone()[0]
        if not readers:
            readers = c.execute("SELECT COUNT(DISTINCT device) FROM user_state WHERE book_id=?", (book_id,)).fetchone()[0]
        reach = []
        for ch in chs:
            n = c.execute("SELECT COUNT(DISTINCT device) FROM chapter_reads WHERE chapter_id=?",
                          (ch["id"],)).fetchone()[0]
            if not n:
                n = c.execute("SELECT COUNT(DISTINCT device) FROM user_state WHERE book_id=? AND last_ch>=?",
                              (book_id, ch["id"])).fetchone()[0]
            reach.append(n)
    items = []
    prev = readers
    for i, ch in enumerate(chs):
        n = reach[i]
        drop = max(0, prev - n)
        items.append({"id": ch["id"], "idx": ch["idx"], "title": ch["title"], "readers": n,
                      "drop": drop, "keep": round((n / prev) * 100, 1) if prev else 0})
        prev = n
    return {"readers": readers, "chapters": items}


@router.get("/api/admin/overview")
def admin_overview(x_admin_token: str = Header(default="")):
    """运营总览：新读者、活跃、平均时长、留存一屏看完。"""
    require_admin(x_admin_token)
    with db() as c:
        u = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        b = c.execute("SELECT COUNT(*) FROM books").fetchone()[0]
        ch = c.execute("SELECT COUNT(*) FROM chapters").fetchone()[0]
        cm = c.execute("SELECT COUNT(*) FROM comments WHERE status=1").fetchone()[0]
        rt = c.execute("SELECT COUNT(*), COALESCE(SUM(seconds),0) FROM read_time").fetchone()
        today = c.execute("SELECT COUNT(DISTINCT device) FROM read_time WHERE day=date('now','localtime')").fetchone()[0]
    return {"users": u, "books": b, "chapters": ch, "comments": cm, "reads": rt[0],
            "minutes": round((rt[1] or 0) / 60), "today_readers": today}


# ---------------- 1.13.0：增量备份/外链下载/运营标签位 ----------------

DELTA_TABLES = [("books", "id", "updated_at"), ("chapters", "id", "created_at"),
                ("categories", "id", None), ("comments", "id", "created_at"),
                ("users", "id", "created_at"), ("notices", "id", "created_at"),
                ("follows", "id", "created_at"), ("collections", "id", "created_at")]


@router.post("/api/admin/backups/delta")
def admin_backup_delta(request: Request, x_admin_token: str = Header(default="")):
    """增量备份：只导出上次整备之后新增/修改的行，生成可回放的 SQL。"""
    require_admin(x_admin_token, "owner")
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key='backup_last_at'").fetchone()
    since = (row["value"] if row else "") or "1970-01-01 00:00:00"
    name = "delta-%s.sql" % time.strftime("%Y%m%d-%H%M%S")
    path = BACKUP_DIR / name
    lines = ["-- 增量备份 自 %s 起，生成 %s" % (since, now())]
    total = 0
    with db() as c:
        for table, pk, tcol in DELTA_TABLES:
            try:
                cols = [r[1] for r in c.execute("PRAGMA table_info(%s)" % table).fetchall()]
            except Exception:
                continue
            if not cols:
                continue
            sql = "SELECT * FROM %s" % table
            params = ()
            if tcol and tcol in cols:
                sql += " WHERE COALESCE(%s,'') >= ?" % tcol
                params = (since,)
            try:
                items = c.execute(sql, params).fetchall()
            except Exception:
                continue
            for r in items:
                vals = []
                for k in cols:
                    v = r[k]
                    if v is None:
                        vals.append("NULL")
                    elif isinstance(v, (int, float)):
                        vals.append(str(v))
                    else:
                        vals.append("'" + str(v).replace("'", "''") + "'")
                lines.append("INSERT OR REPLACE INTO %s(%s) VALUES(%s);" % (table, ",".join(cols), ",".join(vals)))
                total += 1
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    audit(request, "增量备份", "%s（%d 行）" % (name, total))
    return {"ok": True, "name": name, "rows": total, "since": since}


@router.get("/api/admin/backups/{name}/link")
def admin_backup_link(name: str, request: Request, x_admin_token: str = Header(default="")):
    """生成 30 分钟有效的外链，方便在另一台机器/手机上下载备份。"""
    require_admin(x_admin_token)
    nm = Path(name).name
    exp = str(int(time.time()) + 1800)
    sig = hmac.new(admin_password().encode("utf-8"), ("%s|%s" % (nm, exp)).encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    base = str(request.base_url).rstrip("/")
    return {"url": "%s/api/backups/%s?e=%s&k=%s" % (base, urllib.parse.quote(nm), exp, sig), "expires": int(exp)}


@router.get("/api/backups/{name}")
def public_backup(name: str, e: str = "", k: str = ""):
    nm = Path(name).name
    try:
        exp = int(e or 0)
    except Exception:
        raise HTTPException(403, "链接无效")
    sig = hmac.new(admin_password().encode("utf-8"), ("%s|%s" % (nm, e)).encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    if not k or not hmac.compare_digest(sig, k) or exp < int(time.time()):
        raise HTTPException(403, "链接无效或已过期")
    p = BACKUP_DIR / nm
    if not p.exists():
        raise HTTPException(404, "备份不存在")
    return FileResponse(str(p), filename=nm)


@router.get("/api/tag-ops")
def tag_ops_public():
    try:
        raw = settings_dict().get("tag_ops") or "[]"
        items = json.loads(raw)
    except Exception:
        items = []
    out = []
    with db() as c:
        for it in items[:6]:
            tags = [t for t in (it.get("tags") or []) if t]
            if not tags:
                continue
            where = "(" + PUB_BOOKS + ")"
            params = []
            for t in tags[:4]:
                where += " AND (' '||replace(replace(b.tags,',',' '),'，',' ')||' ') LIKE ?"
                params.append("% " + t + " %")
            books = rows(c, "SELECT b.id, b.title, b.author, b.cover FROM books b WHERE " + where +
                         " ORDER BY b.views DESC LIMIT 6", params)
            if books:
                out.append({"title": it.get("title") or ("+".join(tags)), "tags": tags, "books": books})
    return {"items": out}


@router.post("/api/admin/tag-ops")
def admin_tag_ops_set(body: dict, request: Request, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    items = []
    for it in (body.get("items") or [])[:6]:
        title = str(it.get("title") or "").strip()[:20]
        tags = [str(t).strip()[:12] for t in (it.get("tags") or []) if str(t).strip()][:4]
        if tags:
            items.append({"title": title, "tags": tags})
    with db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('tag_ops',?)",
                  (json.dumps(items, ensure_ascii=False),))
    audit(request, "更新运营标签位", str(len(items)))
    return {"ok": True, "count": len(items)}


@router.get("/api/admin/tag-ops")
def admin_tag_ops_get(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    try:
        items = json.loads(settings_dict().get("tag_ops") or "[]")
    except Exception:
        items = []
    return {"items": items}


# ================= 1.14.0：行为事件 / 转化漏斗 / 搜索热度 =================
class EventIn(BaseModel):
    kind: str = ""
    book: int = 0
    chapter: int = 0
    device: str = ""


EVENT_KINDS = {"detail", "read", "shelf", "follow", "share", "comment"}


@router.post("/api/event")
def event_add(body: EventIn, request: Request, x_user_token: str = Header(default="")):
    """前端埋点：详情/进章/加书架/关注/分享/评论，按设备+天去重。"""
    kind = (body.kind or "").strip().lower()
    if kind not in EVENT_KINDS:
        return {"ok": False}
    dev = (request.headers.get("x-device") or body.device or "").strip()[:40]
    if not dev:
        return {"ok": False}
    u = cur_user(x_user_token)
    day = time.strftime("%Y-%m-%d")
    try:
        with db() as c:
            dup = c.execute("SELECT 1 FROM events WHERE kind=? AND book_id=? AND device=? AND day=? LIMIT 1",
                            (kind, int(body.book or 0), dev, day)).fetchone()
            if dup:
                return {"ok": True, "dup": True}
            c.execute("INSERT INTO events(kind,book_id,chapter_id,device,user_id,day,created_at) "
                      "VALUES(?,?,?,?,?,?,?)",
                      (kind, int(body.book or 0), int(body.chapter or 0), dev,
                       int(u["id"]) if u else 0, day, now()))
    except Exception:
        return {"ok": False}
    return {"ok": True}


@router.get("/api/admin/conversion")
def admin_conversion(book: int = 0, days: int = 30, x_admin_token: str = Header(default="")):
    """转化漏斗：浏览 → 详情 → 读正文 → 加书架 → 关注。"""
    require_admin(x_admin_token)
    days = max(1, min(180, days))
    since = time.strftime("%Y-%m-%d", time.localtime(time.time() - (days - 1) * 86400))
    with db() as c:
        flt = " AND book_id=?" if book else ""
        pms = ([book] if book else []) + [since]
        cnt = {}
        for k in ("detail", "read", "shelf", "follow"):
            if k == "follow":
                cnt[k] = c.execute("SELECT COUNT(DISTINCT user_id) FROM follows" +
                                   (" WHERE book_id=?" if book else ""), ([book] if book else [])).fetchone()[0]
            else:
                cnt[k] = c.execute("SELECT COUNT(DISTINCT device) FROM events WHERE kind=?" + flt + " AND day>=?",
                                   [k] + pms).fetchone()[0]
        if book:
            views = c.execute("SELECT views FROM books WHERE id=?", (book,)).fetchone()
            views = int(views["views"] or 0) if views else 0
        else:
            views = c.execute("SELECT COALESCE(SUM(views),0) FROM books").fetchone()[0]
        detail = max(cnt["detail"], cnt["read"])
        stages = [
            {"key": "view", "name": "曝光/浏览", "n": int(views)},
            {"key": "detail", "name": "进详情", "n": cnt["detail"]},
            {"key": "read", "name": "读正文", "n": cnt["read"]},
            {"key": "shelf", "name": "加书架", "n": cnt["shelf"]},
            {"key": "follow", "name": "关注", "n": cnt["follow"]},
        ]
        base = max(1, int(views))
        for i, st in enumerate(stages):
            st["rate"] = round(st["n"] * 100.0 / base, 1)
            if i:
                prev = max(1, stages[i - 1]["n"])
                st["step"] = round(st["n"] * 100.0 / prev, 1)
    return {"days": days, "items": stages}


@router.get("/api/admin/search-words")
def admin_search_words(days: int = 90, x_admin_token: str = Header(default="")):
    """搜索词热度 + 零结果词，用来补书/调标签。"""
    require_admin(x_admin_token)
    since = time.time() - max(1, min(365, days)) * 86400
    with db() as c:
        top = rows(c, "SELECT kw, COUNT(*) AS n, SUM(CASE WHEN hits=0 THEN 1 ELSE 0 END) AS zero "
                      "FROM search_log WHERE ts>? AND LENGTH(kw)>=1 GROUP BY kw ORDER BY n DESC LIMIT 40",
                   (since,))
        zero = rows(c, "SELECT kw, COUNT(*) AS n FROM search_log WHERE ts>? AND hits=0 AND LENGTH(kw)>=2 "
                       "GROUP BY kw ORDER BY n DESC LIMIT 30", (since,))
        total = c.execute("SELECT COUNT(*) FROM search_log WHERE ts>?", (since,)).fetchone()[0]
    return {"total": total, "top": top, "zero": zero}


