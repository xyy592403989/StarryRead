"""清爽风小说站 · 单容器后端
FastAPI + SQLite，自带后台管理（书籍/章节/分类/图片上传/站点设置）
"""
import asyncio
import base64
import hashlib
import hmac
import html as html_lib
import io
import ipaddress
import json
import socket
import math
import random
import secrets
import os
import re
import shutil
import smtplib
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time
import unicodedata
import wave
from email.message import EmailMessage
from email.utils import formataddr
import threading
import urllib.parse
import urllib.request
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from migrations import SCHEMA_VERSION, apply_migrations
from discover import start_responder as start_discovery_responder
from typing import Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response, StreamingResponse
from starlette.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
COMIC_UPLOAD_DIR = DATA_DIR / "comic_uploads"
COMIC_UPLOAD_DIR.mkdir(exist_ok=True)
LIBRARY_DEFAULT_DIR = (os.environ.get("LIBRARY_DIR") or str(DATA_DIR / "library")).strip()
COMIC_LIBRARY_DEFAULT_DIR = (os.environ.get("COMIC_LIBRARY_DIR") or str(DATA_DIR / "comic_library")).strip()
DB_PATH = DATA_DIR / "app.db"
ADMIN_ENV_PWD = (os.environ.get("ADMIN_PASSWORD") or "").strip()
TRUST_PROXY = (os.environ.get("TRUST_PROXY") or "0").strip().lower() in ("1", "true", "yes", "on")
TRUSTED_PROXY_IPS = [x.strip() for x in (os.environ.get("TRUSTED_PROXY_IPS") or "").split(",") if x.strip()]


def _is_trusted_proxy(host):
    """配置了 TRUSTED_PROXY_IPS 只接受列表内 IP/CIDR；为空时只信本机、内网和 Docker 网段。"""
    try:
        ip = ipaddress.ip_address((host or "").strip())
    except ValueError:
        return False
    if not TRUSTED_PROXY_IPS:
        return ip.is_private or ip.is_loopback or ip.is_link_local
    for item in TRUSTED_PROXY_IPS:
        try:
            if "/" in item:
                if ip in ipaddress.ip_network(item, strict=False):
                    return True
            elif ip == ipaddress.ip_address(item):
                return True
        except ValueError:
            continue
    return False

def admin_password():
    """后台密码：优先 settings 表里的加密值，其次老库明文/环境变量（迁移期兼容）。"""
    try:
        d = settings_dict()
        enc = (d.get("admin_password_enc") or "").strip()
        if enc:
            try:
                return _admin_unseal(enc)
            except Exception:
                pass
        return (d.get("admin_password") or "").strip() or os.environ.get("ADMIN_PASSWORD", "admin")
    except Exception:
        return os.environ.get("ADMIN_PASSWORD", "admin")


TOKEN_DAYS = 7


def weak_password_value(p):
    return len((p or "").strip()) < 8 or (p or "").strip().lower() in {
        "admin", "tomato123", "123456", "password", "admin123", "12345678", "qwerty123"
    }


def admin_password_weak():
    """默认/常见弱密码或不足 8 位时，登录后强制改密。"""
    return weak_password_value(admin_password())


def admin_token(pwd=None, day=None):
    """token 按天滚动，只保留最近 7 天有效，泄露了也不会长期可用。"""
    pwd = pwd or admin_password()
    day = day or time.strftime("%Y%m%d")
    return hmac.new(ADMIN_TOKEN_KEY, (pwd + "|" + day).encode("utf-8"), hashlib.sha256).hexdigest()


CH_PUB = "COALESCE(ch.status,1)=1 AND (COALESCE(ch.publish_at,'')='' OR ch.publish_at<=datetime('now','localtime'))"
CH_PUB_PLAIN = "COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))"

PY_INIT = {}
try:
    import json as _json
    PY_INIT = _json.loads((Path(__file__).parent / "data" / "py_initials.json").read_text(encoding="utf-8"))
except Exception:
    PY_INIT = {}


def py_initials(text):
    """取中文标题的拼音首字母（如「斗破苍穹」→dpcq），查表实现，不依赖第三方库。"""
    out = []
    for ch in (text or ""):
        if ch.isascii() and ch.isalnum():
            out.append(ch.lower())
        elif ch in PY_INIT:
            out.append(PY_INIT[ch])
    return "".join(out)


def token_valid(tok):
    if not tok:
        return False
    for i in range(TOKEN_DAYS):
        d = time.strftime("%Y%m%d", time.localtime(time.time() - i * 86400))
        if hmac.compare_digest(tok, admin_token(None, d)):
            return True
    return False

def _load_secret(name: str, env_name: str, fallback: bytes) -> bytes:
    """用户/子管理员 token 密钥：优先环境变量，否则落盘随机生成，源码里不再固定。"""
    env_value = (os.environ.get(env_name) or "").strip()
    if env_value:
        return env_value.encode("utf-8")
    path = DATA_DIR / ("." + name)
    try:
        if path.exists():
            return path.read_bytes()
        value = secrets.token_bytes(32)
        path.write_bytes(value)
        os.chmod(path, 0o600)
        return value
    except OSError:
        return fallback


USER_SECRET = _load_secret("user_secret", "USER_SECRET", b"novel-site-user-v2")
ADMIN_ENC_KEY = _load_secret("admin_secret", "ADMIN_SECRET", b"novel-site-admin-v1")
ADMIN_TOKEN_KEY = _load_secret("admin_token", "ADMIN_TOKEN", b"novel-site-v1")


def _admin_seal(plain: str) -> str:
    """后台密码加密存储：随机 nonce + HMAC-SHA256 计数器流 + HMAC 校验，不依赖第三方库。"""
    raw = (plain or "").encode("utf-8")
    nonce = secrets.token_bytes(16)
    ks = b"".join(hmac.new(ADMIN_ENC_KEY, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest()
                  for i in range((len(raw) + 31) // 32))
    ct = bytes(a ^ b for a, b in zip(raw, ks))
    mac = hmac.new(ADMIN_ENC_KEY, b"mac" + nonce + ct, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(nonce + ct + mac).decode("ascii")


def _admin_unseal(token: str) -> str:
    data = base64.urlsafe_b64decode((token or "").encode("ascii"))
    if len(data) < 48:
        raise ValueError("bad secret")
    nonce, ct, mac = data[:16], data[16:-32], data[-32:]
    want = hmac.new(ADMIN_ENC_KEY, b"mac" + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, want):
        raise ValueError("bad mac")
    ks = b"".join(hmac.new(ADMIN_ENC_KEY, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest()
                  for i in range((len(ct) + 31) // 32))
    return bytes(a ^ b for a, b in zip(ct, ks)).decode("utf-8")


def admin_hash(plain: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", (plain or "").encode("utf-8"), b"novel-admin", 200000).hex()


def verify_admin_password(plain: str) -> bool:
    try:
        h = (settings_dict().get("admin_pwd_hash") or "").strip()
        if h:
            return hmac.compare_digest(h, admin_hash(plain or ""))
    except Exception:
        pass
    return hmac.compare_digest((plain or ""), admin_password())


def set_admin_password(plain: str, conn=None) -> None:
    h, e = admin_hash(plain), _admin_seal(plain)
    c = conn
    own = c is None
    if own:
        c = sqlite3.connect(DB_PATH, timeout=15)
    try:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('admin_pwd_hash',?)", (h,))
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('admin_password_enc',?)", (e,))
        c.execute("DELETE FROM settings WHERE key='admin_password'")
        if own:
            c.commit()
    finally:
        if own:
            c.close()


def hash_pwd(username, pwd):
    return hashlib.pbkdf2_hmac("sha256", (pwd or "").encode("utf-8"),
                              ("u|" + (username or "")).encode("utf-8"), 100000).hex()


def norm_username(u):
    """统一全角/半角并去掉首尾空白，避免“看起来一样”的账号登录失败。"""
    return unicodedata.normalize("NFKC", (u or "").strip())


EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def norm_email(e):
    return unicodedata.normalize("NFKC", (e or "").strip()).lower()


def check_email(e):
    e = norm_email(e)
    if e and (len(e) > 120 or not EMAIL_RE.match(e)):
        raise HTTPException(400, "邮箱格式不对")
    return e


def public_base(request):
    u = (settings_dict().get("site_url") or "").strip().rstrip("/")
    if not u:
        u = str(request.base_url).rstrip("/")
    return u


def smtp_config():
    cfg = settings_dict()
    enc = (cfg.get("smtp_pass_enc") or "").strip()
    pwd = ""
    if enc:
        try:
            pwd = _admin_unseal(enc)
        except Exception:
            pwd = ""
    return {
        "enabled": (cfg.get("smtp_enabled") or "0") == "1",
        "host": (cfg.get("smtp_host") or "").strip(),
        "port": int((cfg.get("smtp_port") or "465").strip() or 465),
        "security": (cfg.get("smtp_security") or "ssl").strip().lower(),
        "user": (cfg.get("smtp_user") or "").strip(),
        "password": pwd,
        "from": (cfg.get("smtp_from") or "").strip() or (cfg.get("smtp_user") or "").strip(),
    }


def send_site_mail(to_addr, subject, text, html=""):
    to_addr = check_email(to_addr)
    if not to_addr:
        raise RuntimeError("收件邮箱为空")
    cfg = smtp_config()
    if not cfg["enabled"] or not cfg["host"] or not cfg["from"]:
        raise RuntimeError("站长还没配置邮件服务")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr(((settings_dict().get("site_name") or "星空书城"), cfg["from"]))
    msg["To"] = to_addr
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    host, port, sec = cfg["host"], cfg["port"], cfg["security"]
    timeout = 20
    if sec == "ssl":
        server = smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(host, port, timeout=timeout)
        server.ehlo()
        if sec == "starttls":
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
    try:
        if cfg["user"] and cfg["password"]:
            server.login(cfg["user"], cfg["password"])
        server.send_message(msg)
    finally:
        try:
            server.quit()
        except Exception:
            pass



def user_ver(uid):
    try:
        with db() as c:
            r = c.execute("SELECT COALESCE(token_ver,1) AS v FROM users WHERE id=?", (int(uid),)).fetchone()
        return int(r["v"]) if r else 0
    except Exception:
        return 0


def user_token(uid, ts=None, ver=None):
    ts = int(ts or time.time())
    ver = user_ver(uid) if ver is None else int(ver)
    sig = hmac.new(USER_SECRET, ("%d|%d|%d" % (uid, ts, ver)).encode("utf-8"), hashlib.sha256).hexdigest()[:24]
    return "u%d.%d.%d.%s" % (uid, ts, ver, sig)


def token_user_id(tok):
    """token 里带账号版本号，改密码后旧 token 立刻失效。"""
    try:
        parts = (tok or "").split(".")
        if len(parts) != 4 or not parts[0].startswith("u"):
            return 0
        uid, ts, ver = int(parts[0][1:]), int(parts[1]), int(parts[2])
        if uid <= 0 or ts > time.time() + 60 or time.time() - ts > 90 * 86400:
            return 0
        sig = hmac.new(USER_SECRET, ("%d|%d|%d" % (uid, ts, ver)).encode("utf-8"), hashlib.sha256).hexdigest()[:24]
        if not hmac.compare_digest(parts[3], sig):
            return 0
        if user_ver(uid) != ver:
            return 0
        return uid
    except Exception:
        return 0


def cur_user(tok=""):
    uid = token_user_id(tok)
    if not uid:
        return None
    with db() as c:
        r = c.execute("SELECT * FROM users WHERE id=? AND enabled=1", (uid,)).fetchone()
    return dict(r) if r else None


def author_user(tok=""):
    u = cur_user(tok)
    if not u:
        raise HTTPException(401, "未登录")
    if (u.get("role") or "reader") != "author":
        raise HTTPException(403, "请使用作者账号")
    return u


def user_public(user_id):
    with db() as c:
        r = c.execute("SELECT public FROM users WHERE id=?", (user_id,)).fetchone()
    return bool(r and r["public"])


def book_visible(book, tok=""):
    """书籍可见性统一入口。

    所有调用方必须把 public/review_status/publish_at 一起查出来；缺字段时按不可见处理，
    避免只查 id/title/owner_id 的接口把隐藏、待审、定时书当成公开书。
    """
    if not book:
        return False

    def g(key, default=None):
        if isinstance(book, dict):
            return book.get(key, default)
        try:
            return book[key] if key in book.keys() else default
        except Exception:
            return default

    owner = int(g("owner_id", 0) or 0)
    pv = g("public")
    if pv is None:
        return False
    inst = int(pv)
    rv = (g("review_status") or "approved")
    pa = (g("publish_at") or "").strip()
    u = cur_user(tok)
    is_owner = bool(u and int(u["id"]) == owner)
    if inst <= 0 and not is_owner:
        return False
    if rv != "approved" and not is_owner:
        return False
    if pa and pa > time.strftime("%Y-%m-%d %H:%M:%S") and not is_owner:
        return False
    return True


PUB_BOOKS = ("b.public=1 AND b.review_status='approved' AND (COALESCE(b.publish_at,'')='' OR b.publish_at<=datetime('now','localtime'))")
TEXT_BOOKS = PUB_BOOKS + " AND COALESCE(b.kind,'text')='text'"

SCHEMA = """
CREATE TABLE IF NOT EXISTS categories(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS books(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    author TEXT DEFAULT '',
    category_id INTEGER DEFAULT 0,
    cover TEXT DEFAULT '',
    intro TEXT DEFAULT '',
    status TEXT DEFAULT '连载',
    tags TEXT DEFAULT '',
    views INTEGER DEFAULT 0,
    created_at TEXT,
    updated_at TEXT,
    owner_id INTEGER DEFAULT 0,
    publish_at TEXT DEFAULT '',
    public INTEGER DEFAULT 1,
    review_status TEXT DEFAULT 'approved',
    kind TEXT DEFAULT 'text',
    file_path TEXT DEFAULT '',
    page_count INTEGER DEFAULT 0,
    content_hash TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS library_files(
    path TEXT PRIMARY KEY,
    book_id INTEGER DEFAULT 0,
    mtime REAL DEFAULT 0,
    size INTEGER DEFAULT 0,
    encoding TEXT DEFAULT '',
    status TEXT DEFAULT 'ok',
    error TEXT DEFAULT '',
    added_at TEXT,
    updated_at TEXT,
    content_hash TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_library_book ON library_files(book_id);
CREATE TABLE IF NOT EXISTS chapters(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    idx INTEGER NOT NULL,
    title TEXT NOT NULL,
    content TEXT DEFAULT '',
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_chapter_book ON chapters(book_id, idx);
CREATE TABLE IF NOT EXISTS chapter_reads(
    chapter_id INTEGER NOT NULL,
    book_id INTEGER NOT NULL,
    device TEXT NOT NULL,
    day TEXT DEFAULT '',
    PRIMARY KEY(chapter_id, device)
);
CREATE INDEX IF NOT EXISTS ix_chreads_book ON chapter_reads(book_id);
CREATE INDEX IF NOT EXISTS ix_chreads_ch ON chapter_reads(chapter_id);
CREATE TABLE IF NOT EXISTS settings(
    key TEXT PRIMARY KEY,
    value TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS user_state(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device TEXT NOT NULL,
    book_id INTEGER NOT NULL,
    score INTEGER DEFAULT 0,
    last_ch INTEGER DEFAULT 0,
    last_pct REAL DEFAULT 0,
    bookmarks TEXT DEFAULT '',
    updated_at TEXT,
    UNIQUE(device, book_id)
);
CREATE INDEX IF NOT EXISTS ix_state_book ON user_state(book_id);
CREATE TABLE IF NOT EXISTS user_bookmarks(
    user_id INTEGER NOT NULL,
    book_id INTEGER NOT NULL,
    chapter_id INTEGER NOT NULL,
    title TEXT DEFAULT '',
    pct INTEGER DEFAULT 0,
    pos INTEGER DEFAULT 0,
    updated_at TEXT DEFAULT '',
    PRIMARY KEY(user_id, book_id, chapter_id)
);
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    pwd TEXT NOT NULL,
    nickname TEXT DEFAULT '',
    email TEXT DEFAULT '',
    created_at TEXT,
    last_login TEXT,
    last_ip TEXT DEFAULT '',
    enabled INTEGER DEFAULT 1,
    public INTEGER DEFAULT 0,
    token_ver INTEGER DEFAULT 1,
    role TEXT DEFAULT 'reader'
);
CREATE TABLE IF NOT EXISTS comments(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    chapter_id INTEGER DEFAULT 0,
    user_id INTEGER DEFAULT 0,
    device TEXT DEFAULT '',
    nickname TEXT DEFAULT '',
    content TEXT NOT NULL,
    likes INTEGER DEFAULT 0,
    status INTEGER DEFAULT 1,
    reports INTEGER DEFAULT 0,
    parent_id INTEGER DEFAULT 0,
    para INTEGER DEFAULT 0,
    created_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_com_book ON comments(book_id, status);
CREATE TABLE IF NOT EXISTS reg_log(
    ip TEXT DEFAULT '',
    ts REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_reg_ip ON reg_log(ip, ts);
CREATE TABLE IF NOT EXISTS search_log(
    kw TEXT DEFAULT '',
    hits INTEGER DEFAULT -1,
    ts REAL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT DEFAULT '',
    book_id INTEGER DEFAULT 0,
    chapter_id INTEGER DEFAULT 0,
    device TEXT DEFAULT '',
    user_id INTEGER DEFAULT 0,
    day TEXT DEFAULT '',
    created_at TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_event_book ON events(book_id, kind);
CREATE INDEX IF NOT EXISTS ix_event_day ON events(day);
CREATE INDEX IF NOT EXISTS ix_search_kw ON search_log(kw);
CREATE TABLE IF NOT EXISTS collections(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    intro TEXT DEFAULT '',
    sort INTEGER DEFAULT 0,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS collection_books(
    collection_id INTEGER NOT NULL,
    book_id INTEGER NOT NULL,
    sort INTEGER DEFAULT 0,
    UNIQUE(collection_id, book_id)
);
CREATE INDEX IF NOT EXISTS ix_coll_book ON collection_books(collection_id, sort);
CREATE TABLE IF NOT EXISTS comment_likes(
    comment_id INTEGER NOT NULL,
    device TEXT NOT NULL,
    UNIQUE(comment_id, device)
);
CREATE INDEX IF NOT EXISTS ix_com_para ON comments(book_id, chapter_id, para, status);
CREATE INDEX IF NOT EXISTS ix_com_parent ON comments(parent_id, status);
CREATE TABLE IF NOT EXISTS read_time(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device TEXT DEFAULT '',
    user_id INTEGER DEFAULT 0,
    book_id INTEGER DEFAULT 0,
    day TEXT DEFAULT '',
    seconds INTEGER DEFAULT 0,
    UNIQUE(device, book_id, day)
);
CREATE INDEX IF NOT EXISTS ix_time_book_day ON read_time(book_id, day);
CREATE INDEX IF NOT EXISTS ix_time_day ON read_time(day);
CREATE TABLE IF NOT EXISTS chapter_notes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device TEXT DEFAULT '',
    user_id INTEGER DEFAULT 0,
    book_id INTEGER DEFAULT 0,
    chapter_id INTEGER DEFAULT 0,
    para INTEGER DEFAULT 0,
    text TEXT DEFAULT '',
    note TEXT DEFAULT '',
    color TEXT DEFAULT 'yellow',
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS login_fail(
    ip TEXT DEFAULT '',
    ts REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_login_fail ON login_fail(ip, ts);
CREATE TABLE IF NOT EXISTS pwd_reset(
    token_hash TEXT PRIMARY KEY,
    uid INTEGER NOT NULL,
    created_at REAL DEFAULT 0,
    used INTEGER DEFAULT 0,
    ip TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_pwd_reset_uid ON pwd_reset(uid, created_at);
CREATE TABLE IF NOT EXISTS pwd_reset_log(
    email TEXT DEFAULT '',
    ip TEXT DEFAULT '',
    ts REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_pwd_reset_log ON pwd_reset_log(email, ip, ts);
"""

DEFAULT_SETTINGS = {
    "site_name": "星空书城",
    "comment_badwords": "加微信,加QQ,代写,刷单,博彩,办证,色情,贷款,返利,私聊",
    "site_notice": "本站内容由站长自行上传，仅用于内部演示",
    "icp": "",
    "splash_enabled": "0",
    "rec_enabled": "1",
    "rec_cat_weight": "3",
    "rec_hot_weight": "9",
    "rec_new_weight": "2",
    "tts_local_url": "",
    "tts_local_method": "GET",
    "tts_local_token": "",
    "tts_engine": "auto",
    "tts_edge_voice": "zh-CN-XiaoxiaoNeural",
    "force_update": "0",
    "min_version": "1.0.0",
    "user_reg": "1",
    "author_reg": "1",
    "site_url": "",
    "smtp_enabled": "0",
    "smtp_host": "smtp.qq.com",
    "smtp_port": "465",
    "smtp_security": "ssl",
    "smtp_user": "",
    "smtp_from": "",
}


@contextmanager
def db():
    c = sqlite3.connect(DB_PATH, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA busy_timeout=8000")
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        yield c
        c.commit()
    finally:
        c.close()


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def fts_init(c):
    """章节全文索引（trigram 分词，中文也能命中）；老库/不支持的环境自动退化成 LIKE。"""
    try:
        c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chapter_fts USING fts5(title, content, tokenize='trigram')")
        c.execute("CREATE TRIGGER IF NOT EXISTS trg_ch_ins AFTER INSERT ON chapters BEGIN "
                  "INSERT INTO chapter_fts(rowid, title, content) VALUES(new.id, new.title, new.content); END")
        c.execute("CREATE TRIGGER IF NOT EXISTS trg_ch_upd AFTER UPDATE ON chapters BEGIN "
                  "DELETE FROM chapter_fts WHERE rowid = old.id; "
                  "INSERT INTO chapter_fts(rowid, title, content) VALUES(new.id, new.title, new.content); END")
        c.execute("CREATE TRIGGER IF NOT EXISTS trg_ch_del AFTER DELETE ON chapters BEGIN "
                  "DELETE FROM chapter_fts WHERE rowid = old.id; END")
        total = c.execute("SELECT COUNT(*) FROM chapters").fetchone()[0]
        idx = c.execute("SELECT COUNT(*) FROM chapter_fts").fetchone()[0]
        if total and idx != total:
            c.execute("DELETE FROM chapter_fts")
            c.execute("INSERT INTO chapter_fts(rowid, title, content) SELECT id, title, content FROM chapters")
    except Exception as e:
        print("FTS 不可用，搜索回退 LIKE：", e)


DEFAULT_CATEGORIES = ["玄幻", "都市", "仙侠", "恐怖", "科幻", "悬疑", "言情", "历史", "游戏"]


def init_db():
    with db() as c:
        c.executescript(SCHEMA)
        if c.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
            for i, name in enumerate(DEFAULT_CATEGORIES):
                c.execute("INSERT INTO categories(name, sort) VALUES(?,?)", (name, i))
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('cat_order_v217','1')")
        else:
            # 2.1.7 一次性把“恐怖”插到第 4 位；之后用户拖动排序不会被重启重置
            has_mark = c.execute("SELECT 1 FROM settings WHERE key='cat_order_v217'").fetchone()
            if not has_mark:
                have = {r["name"] for r in c.execute("SELECT name FROM categories")}
                for i, name in enumerate(DEFAULT_CATEGORIES):
                    if name in have:
                        c.execute("UPDATE categories SET sort=? WHERE name=?", (i, name))
                    else:
                        c.execute("INSERT INTO categories(name, sort) VALUES(?,?)", (name, i))
                c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('cat_order_v217','1')")
        existing = {r["key"] for r in c.execute("SELECT key FROM settings")}
        for k, v in DEFAULT_SETTINGS.items():
            if k not in existing:
                c.execute("INSERT INTO settings(key, value) VALUES(?,?)", (k, v))
        if not c.execute("SELECT 1 FROM settings WHERE key='library_auto_v217'").fetchone():
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_auto','1')")
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_auto_v217','1')")
        # 后台密码迁移：老库明文 admin_password → 加密值 + PBKDF2 哈希；新库直接用环境变量或 admin
        legacy_row = c.execute("SELECT value FROM settings WHERE key='admin_password'").fetchone()
        legacy = ((legacy_row["value"] if legacy_row else "") or "").strip()
        has_hash = c.execute("SELECT COUNT(*) FROM settings WHERE key='admin_pwd_hash'").fetchone()[0]
        if not has_hash:
            plain = ADMIN_ENV_PWD if (ADMIN_ENV_PWD and (not legacy or legacy == "admin")) else (legacy or ADMIN_ENV_PWD or "admin")
            set_admin_password(plain, c)
        elif legacy:
            c.execute("DELETE FROM settings WHERE key='admin_password'")
        # 数据目录换了/密钥文件丢失时，加密密码解不开：用环境变量或 admin 重建，避免后台永久锁死
        enc_row = c.execute("SELECT value FROM settings WHERE key='admin_password_enc'").fetchone()
        if has_hash:
            try:
                if not enc_row:
                    raise ValueError("missing encrypted password")
                _admin_unseal((enc_row["value"] or "").strip())
            except Exception:
                set_admin_password(ADMIN_ENV_PWD or "admin", c)
        c.execute("DELETE FROM settings WHERE key='fnos_login'")
        # 老库补字段：书籍归属用户（0=站长公共书库）
        cols = [r[1] for r in c.execute("PRAGMA table_info(books)").fetchall()]
        if "owner_id" not in cols:
            c.execute("ALTER TABLE books ADD COLUMN owner_id INTEGER DEFAULT 0")
        if "tags" not in cols:
            c.execute("ALTER TABLE books ADD COLUMN tags TEXT DEFAULT ''")
        ccols = [r[1] for r in c.execute("PRAGMA table_info(comments)").fetchall()]
        if "parent_id" not in ccols:
            c.execute("ALTER TABLE comments ADD COLUMN parent_id INTEGER DEFAULT 0")
        if "para" not in ccols:
            c.execute("ALTER TABLE comments ADD COLUMN para INTEGER DEFAULT 0")
        if "pinned" not in ccols:
            c.execute("ALTER TABLE comments ADD COLUMN pinned INTEGER DEFAULT 0")
        bcols = [r[1] for r in c.execute("PRAGMA table_info(books)").fetchall()]
        if "publish_at" not in bcols:
            c.execute("ALTER TABLE books ADD COLUMN publish_at TEXT DEFAULT ''")
        scols = [r[1] for r in c.execute("PRAGMA table_info(search_log)").fetchall()]
        if "hits" not in scols:
            c.execute("ALTER TABLE search_log ADD COLUMN hits INTEGER DEFAULT -1")
        if "public" not in bcols:
            c.execute("ALTER TABLE books ADD COLUMN public INTEGER DEFAULT 1")
        if "review_status" not in bcols:
            c.execute("ALTER TABLE books ADD COLUMN review_status TEXT DEFAULT 'approved'")
        if "kind" not in bcols:
            c.execute("ALTER TABLE books ADD COLUMN kind TEXT DEFAULT 'text'")
        if "file_path" not in bcols:
            c.execute("ALTER TABLE books ADD COLUMN file_path TEXT DEFAULT ''")
        if "page_count" not in bcols:
            c.execute("ALTER TABLE books ADD COLUMN page_count INTEGER DEFAULT 0")
        if "content_hash" not in bcols:
            c.execute("ALTER TABLE books ADD COLUMN content_hash TEXT DEFAULT ''")
        lcols = [r[1] for r in c.execute("PRAGMA table_info(library_files)").fetchall()]
        if "content_hash" not in lcols:
            c.execute("ALTER TABLE library_files ADD COLUMN content_hash TEXT DEFAULT ''")
        c.execute("CREATE INDEX IF NOT EXISTS ix_books_hash ON books(content_hash)")
        chcols = [r[1] for r in c.execute("PRAGMA table_info(chapters)").fetchall()]
        if "status" not in chcols:
            c.execute("ALTER TABLE chapters ADD COLUMN status INTEGER DEFAULT 1")
        if "publish_at" not in chcols:
            c.execute("ALTER TABLE chapters ADD COLUMN publish_at TEXT DEFAULT ''")
        scols = [r[1] for r in c.execute("PRAGMA table_info(user_state)").fetchall()]
        if scols and "last_para" not in scols:
            c.execute("ALTER TABLE user_state ADD COLUMN last_para INTEGER DEFAULT 0")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS notices(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            kind TEXT DEFAULT '',
            text TEXT DEFAULT '',
            book_id INTEGER DEFAULT 0,
            chapter_id INTEGER DEFAULT 0,
            created_at TEXT DEFAULT '',
            read_at TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS ix_notice_user ON notices(user_id, id);
        CREATE TABLE IF NOT EXISTS follows(
            user_id INTEGER NOT NULL,
            book_id INTEGER NOT NULL,
            last_ch INTEGER DEFAULT 0,
            updated_at TEXT DEFAULT '',
            PRIMARY KEY(user_id, book_id)
        );
        CREATE TABLE IF NOT EXISTS sub_admins(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            pwd_hash TEXT DEFAULT '',
            role TEXT DEFAULT 'editor',
            enabled INTEGER DEFAULT 1,
            created_at TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS shelf_cloud(
            user_id INTEGER NOT NULL,
            book_id INTEGER NOT NULL,
            title TEXT DEFAULT '',
            author TEXT DEFAULT '',
            cover TEXT DEFAULT '',
            chapter_count INTEGER DEFAULT 0,
            status TEXT DEFAULT '',
            updated_at TEXT DEFAULT '',
            PRIMARY KEY(user_id, book_id)
        );
        CREATE TABLE IF NOT EXISTS audit_log(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor TEXT DEFAULT '',
            action TEXT DEFAULT '',
            target TEXT DEFAULT '',
            ip TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS ix_audit_time ON audit_log(id DESC);
        """)
        ucols = [r[1] for r in c.execute("PRAGMA table_info(users)").fetchall()]
        if "token_ver" not in ucols:
            c.execute("ALTER TABLE users ADD COLUMN token_ver INTEGER DEFAULT 1")
        if "last_ip" not in ucols:
            c.execute("ALTER TABLE users ADD COLUMN last_ip TEXT DEFAULT ''")
        if "email" not in ucols:
            c.execute("ALTER TABLE users ADD COLUMN email TEXT DEFAULT ''")
        try:
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_users_email ON users(email) WHERE email<>''")
        except sqlite3.IntegrityError:
            print("邮箱唯一索引未建立：老数据里有重复邮箱")
        # 每天自动备份一份数据库（只留最近一份，出错能回退）
        try:
            bak = DATA_DIR / "app.db.bak"
            stamp = time.strftime("%Y%m%d")
            mark = DATA_DIR / "app.db.bak.date"
            old_day = mark.read_text(encoding="utf-8").strip() if mark.exists() else ""
            if old_day != stamp and DB_PATH.exists():
                src = sqlite3.connect(str(DB_PATH))
                dst = sqlite3.connect(str(bak))
                with dst:
                    src.backup(dst)
                dst.close(); src.close()
                mark.write_text(stamp, encoding="utf-8")
        except Exception as e:
            print("备份失败：", e)
        # 合并同名分类（历史原因可能重复），书统一指向保留的 id
        fts_init(c)
        dups = c.execute("SELECT name, COUNT(*) AS n, MIN(id) AS keep FROM categories "
                         "GROUP BY name HAVING n > 1").fetchall()
        for d in dups:
            keep = d["keep"]
            for r in c.execute("SELECT id FROM categories WHERE name=? AND id<>?", (d["name"], keep)).fetchall():
                c.execute("UPDATE books SET category_id=? WHERE category_id=?", (keep, r["id"]))
                c.execute("DELETE FROM categories WHERE id=?", (r["id"],))
        apply_migrations(c)


OWNER_SECRET = _load_secret("owner_secret", "OWNER_SECRET", b"novel-site-sub-admin")


def sub_admin_by_token(tok):
    """子管理员令牌形如 sub:<id>:<hmac>；校验通过返回账号行。"""
    try:
        parts = (tok or "").split(":")
        if len(parts) != 3 or parts[0] != "sub":
            return None
        sid = int(parts[1])
        with db() as c:
            r = c.execute("SELECT * FROM sub_admins WHERE id=?", (sid,)).fetchone()
        if not r or not r["enabled"]:
            return None
        want = hmac.new(OWNER_SECRET, ("sub|%d|%s" % (sid, hashlib.sha1((r["pwd_hash"] + r["role"]).encode()).hexdigest())).encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(want, parts[2]):
            return dict(r)
    except Exception:
        return None


def admin_role(tok):
    if token_valid(tok):
        return "owner"
    r = sub_admin_by_token(tok)
    return (r["role"] if r else None)


def require_admin(x_admin_token: str = Header(default=""), need: str = "editor"):
    role = admin_role(x_admin_token)
    if not role:
        raise HTTPException(status_code=401, detail="未授权，请先登录后台")
    if admin_password_weak():
        raise HTTPException(status_code=403, detail="当前后台密码过弱或仍是默认密码，请先修改后台密码")
    if need == "owner" and role != "owner":
        raise HTTPException(status_code=403, detail="该操作仅站长账号可执行")
    return role


def audit(request, action, target=""):
    try:
        with db() as c:
            c.execute("INSERT INTO audit_log(actor,action,target,ip,created_at) VALUES(?,?,?,?,?)",
                      ((request.headers.get("x-admin-token") or "")[:12], action, str(target)[:120],
                       (client_ip(request) or "")[:40], now()))
            c.execute("DELETE FROM audit_log WHERE id < (SELECT MAX(id)-2000 FROM audit_log)")
    except Exception:
        pass


def add_notice(uid, kind, text, book=0, chapter=0):
    """站内提醒：只对登录用户生效，未登录时无处可推（客户端仅本地红点）。"""
    try:
        uid = int(uid or 0)
        if not uid:
            return
        with db() as c:
            c.execute("INSERT INTO notices(user_id,kind,text,book_id,chapter_id,created_at) VALUES(?,?,?,?,?,?)",
                      (uid, kind, str(text)[:200], int(book or 0), int(chapter or 0), now()))
    except Exception:
        pass


def settings_dict():
    with db() as c:
        return {r["key"]: r["value"] for r in c.execute("SELECT key, value FROM settings")}


def rows(c, sql, params=()):
    return [dict(r) for r in c.execute(sql, params)]


_CACHE = {}
_RESTORING = False


def cache_get(key):
    v = _CACHE.get(key)
    if v and v[1] > time.time():
        return v[0]
    return None


def cache_set(key, val, ttl=60):
    _CACHE[key] = (val, time.time() + ttl)


def invalidate_book_cache():
    """书籍/章节写操作后统一失效书城、推荐、详情相关缓存。"""
    _CACHE.clear()


# ---------------- 自动找封面 ----------------
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


JUNK_WORDS = ("曲谱", "简谱", "歌谱", "歌词", "吉他", "钢琴", "ktvc8", "qupu",
              "jianpu", "geci", "lyric", "music", "song")

# 标题里带这些词的图基本不是书封（宣传图、壁纸、视频截图等）
BAD_TITLE_WORDS = ("简历", "模板", "壁纸", "表情包", "头像", "logo", "图标", "商标",
                   "视频", "解说", "漫画", "动漫", "电视剧", "电影", "综艺", "海报",
                   "素材", "背景图", "截图", "宣传", "招聘", "课程", "试卷",
                   "word", "ppt", "excel", "pdf")
GOOD_TITLE_WORDS = ("书籍", "图书", "封面", "小说", "正版", "实体书", "作品")


def _norm_txt(s):
    return re.sub(r"[\s·・\.\-—_《》()（）\[\]【】:：,，、!！?？\"“”'’]+", "", s or "").lower()


def _title_score(title, name, require_good=False):
    """图片标题里没出现书名直接淘汰；出现「书籍/封面」等词加权。"""
    n = _norm_txt(name)
    if not n or _norm_txt(title) not in n:
        return -1
    if any(w in n for w in BAD_TITLE_WORDS):
        return -1
    good = sum(2 for w in ("书籍", "图书", "封面", "实体书") if w in n) + \
        sum(1 for w in GOOD_TITLE_WORDS if w in n)
    if require_good and not any(w in n for w in ("书籍", "图书", "封面", "实体书", "正版")):
        return -1
    return good


def _get(url, timeout=6, ref=None):
    if ref is None:
        ref = "https://www.bing.com/"
        if "doubanio.com" in url:
            ref = "https://book.douban.com/"
        elif "qhimgs" in url or "so.com" in url:
            ref = "https://image.so.com/"
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": ref,
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _search_douban(title, author=""):
    """豆瓣图书建议接口，直接给同名书的封面大图，优先用。"""
    title = title.strip()
    queries = [q for q in ((title + " " + author).strip(), title, title + " 小说") if q]
    for q in queries:
        url = "https://book.douban.com/j/subject_suggest?q=" + urllib.parse.quote(q)
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": "https://book.douban.com/"})
            data = json.loads(urllib.request.urlopen(req, timeout=8).read().decode("utf-8", "ignore"))
        except Exception:
            data = []
        out = []
        for idx, it in enumerate(data or []):
            pic = it.get("pic") or ""
            t = (it.get("title") or "").strip()
            if not pic or _norm_txt(title) not in _norm_txt(t):
                continue
            out.append((len(t) - len(title), idx, pic.replace("/s/public/", "/l/public/")))
        if out:
            out.sort(key=lambda x: (x[0], x[1]))
            return [p for _, _, p in out]
    return []


def _search_bing(q, title=""):
    url = "https://cn.bing.com/images/search?q=" + urllib.parse.quote(q)
    html = _get(url, 8).decode("utf-8", "ignore")
    out = []
    for m in re.findall(r'\sm="(\{[^"]+?\})"', html):
        try:
            data = json.loads(m.replace("&quot;", '"'))
        except Exception:
            continue
        murl = data.get("murl")
        purl = (data.get("purl") or "").lower()
        if not murl:
            continue
        lowurl = murl.lower()
        if "logo" in lowurl or "icon" in lowurl or "avatar" in lowurl:
            continue
        if any(w in purl for w in JUNK_WORDS):
            continue
        if title and _title_score(title, data.get("t") or purl, True) < 0:
            continue
        out.append(murl)
    if not out and not title:
        out = re.findall(r'murl&quot;:&quot;(https?://[^&]+?)&quot;', html)
    return out


def _search_360(title, author=""):
    """360 图片搜索：只收标题里带书名的竖版图，返回 [(score, -query_i, -idx, url)] 降序。"""
    qs = [f"{title} {author} 小说 封面".strip(), f"{title} 小说 封面", f"{title} 封面"]
    best = {}
    for qi, q in enumerate(qs):
        try:
            raw = json.loads(_get(
                "https://image.so.com/j?q=" + urllib.parse.quote(q) + "&src=srp&sn=0&pn=30",
                8, "https://image.so.com/").decode("utf-8", "ignore"))
        except Exception:
            continue
        for idx, it in enumerate(raw.get("list") or []):
            name = it.get("title") or ""
            sc = _title_score(title, name, True)
            if sc < 0:
                continue
            try:
                w, h = int(it.get("width") or 0), int(it.get("height") or 0)
            except Exception:
                w = h = 0
            if w and h and not (1.1 <= h / w <= 2.0):
                continue
            for u in (it.get("img"), it.get("thumb"), it.get("thumb_bak")):
                if not (u and u.startswith("http")):
                    continue
                key = u.split("?")[0]
                val = (sc, -qi, -idx, u)
                if key not in best or val > best[key]:
                    best[key] = val
    return sorted(best.values(), reverse=True)


def _search_sogou(q):
    url = "https://pic.sogou.com/napi/pc/searchList?mode=1&start=0&xml_len=20&query=" + urllib.parse.quote(q)
    raw = _get(url, 8).decode("utf-8", "ignore")
    try:
        data = json.loads(raw)
        items = (data.get("data") or {}).get("items") or []
        return [it.get("picUrl") or it.get("thumbUrl") for it in items if (it.get("picUrl") or it.get("thumbUrl"))]
    except Exception:
        return re.findall(r'"picUrl":"(https?://[^"]+)"', raw)


def find_cover_urls(title, author=""):
    """豆瓣同名书优先，其次 360 搜图（标题命中书名 + 竖版），最后必应兜底。"""
    title = (title or "").strip()
    if not title:
        return []
    out = []
    try:
        out += _search_douban(title, author)
    except Exception:
        pass
    if len(out) < 6:
        try:
            out += [u for _, _, _, u in _search_360(title, author)[:8]]
        except Exception:
            pass
    if len(out) < 6:
        for q in (f"{title} 小说 封面", f"{title} 书籍 封面"):
            try:
                out += _search_bing(q, title)
            except Exception:
                pass
            if len(out) >= 10:
                break
    seen, res = set(), []
    for u in out:
        k = u.split("?")[0]
        if k in seen:
            continue
        seen.add(k)
        res.append(u)
    return res[:12]


def _img_size(raw):
    """只用标准库读 JPEG / PNG 宽高，读不到返回 (0,0)。"""
    try:
        if raw[:8] == b"\x89PNG\r\n\x1a\n":
            return (int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big"))
        if raw[:2] == b"\xff\xd8":
            i = 2
            while i < len(raw) - 9:
                if raw[i] != 0xFF:
                    i += 1
                    continue
                m = raw[i + 1]
                ln = int.from_bytes(raw[i + 2:i + 4], "big")
                if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h = int.from_bytes(raw[i + 5:i + 7], "big")
                    w = int.from_bytes(raw[i + 7:i + 9], "big")
                    return (w, h)
                i += 2 + ln
    except Exception:
        pass
    return (0, 0)


def download_cover(url):
    """下载并转存到 uploads，返回本地路径或 None。竖图优先（封面基本是 3:4）。"""
    try:
        raw = _get(url, 10)
    except Exception:
        return None
    if len(raw) < 5000 or len(raw) > 8 * 1024 * 1024:
        return None
    head = raw[:12]
    if head[:3] == b"\xff\xd8\xff":
        ext = ".jpg"
    elif head[:8] == b"\x89PNG\r\n\x1a\n":
        ext = ".png"
    else:
        return None
    w, h = _img_size(raw)
    if not w or not h or w < 200:
        return None
    ratio = h / w
    if ratio < 1.15 or ratio > 1.9:
        return None
    name = "auto_" + uuid.uuid4().hex + ext
    (UPLOAD_DIR / name).write_bytes(raw)
    return f"/uploads/{name}"


def local_cover(title, author=""):
    """本地生成一张渐变文字封面（毫秒级），扫描导入时不再逐本联网找图。"""
    title = (title or "未命名").strip()[:36]
    author = (author or "").strip()[:18]
    key = hashlib.md5((title + "|" + author).encode("utf-8", "ignore")).hexdigest()[:10]
    name = f"local_{key}.jpg"
    out = UPLOAD_DIR / name
    if out.is_file():
        return f"/uploads/{name}"
    try:
        import colorsys
        from PIL import Image, ImageDraw, ImageFont
    except Exception:
        return ""
    try:
        seed = int(key[:8], 16)
        h1 = (seed % 360) / 360.0
        h2 = ((seed // 360) % 360) / 360.0
        c1 = tuple(int(v * 255) for v in colorsys.hsv_to_rgb(h1, 0.52, 0.34))
        c2 = tuple(int(v * 255) for v in colorsys.hsv_to_rgb(h2, 0.58, 0.20))
        w, h = 600, 800
        im = Image.new("RGB", (w, h))
        px = im.load()
        for y in range(h):
            t = y / (h - 1)
            px_row = tuple(int(c1[i] * (1 - t) + c2[i] * t) for i in range(3))
            for x in range(w):
                px[x, y] = px_row
        d = ImageDraw.Draw(im, "RGBA")
        d.ellipse((w - 260, -100, w + 180, 340), fill=(255, 255, 255, 22))
        d.ellipse((-160, h - 280, 260, h + 140), fill=(255, 255, 255, 16))
        font_paths = [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        ]
        fp = next((x for x in font_paths if os.path.exists(x)), "")
        size = 66 if len(title) <= 18 else (56 if len(title) <= 30 else 46)
        try:
            ft = ImageFont.truetype(fp, size) if fp else ImageFont.load_default()
            fs = ImageFont.truetype(fp, 26) if fp else ImageFont.load_default()
        except Exception:
            ft, fs = ImageFont.load_default(), ImageFont.load_default()
        lines = [title[i:i + 6] for i in range(0, len(title), 6)][:5]
        if len(lines) == 5 and len(title) > 30:
            lines[-1] = lines[-1][:6] + "…"
        txt = "\n".join(lines)
        bbox = d.multiline_textbbox((0, 0), txt, font=ft, spacing=16, align="center")
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        d.multiline_text(((w - tw) / 2, 250 - th / 2), txt, font=ft, fill=(255, 255, 255, 245), spacing=16, align="center")
        if author:
            d.text((w / 2, 690), author, font=fs, fill=(255, 255, 255, 210), anchor="mm")
        d.text((w / 2, 742), "星空书城", font=fs, fill=(255, 255, 255, 120), anchor="mm")
        d.rectangle((0, h - 8, w, h), fill=(255, 255, 255, 30))
        im.save(out, "JPEG", quality=86, optimize=True)
        return f"/uploads/{name}"
    except Exception:
        return ""


def auto_cover(title, author=""):
    """找第一张能下载的图，成功返回 /uploads/xxx。"""
    for u in find_cover_urls(title, author):
        p = download_cover(u)
        if p:
            return p
    return ""


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    try:
        Path(_library_dir("book")).mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    migrate_internal_tts_dirs()
    cleanup_comic_legacy()
    try: start_backup_thread()
    except Exception: pass
    try: start_library_auto_thread()
    except Exception as e: print("自动扫描启动失败：", e)
    try:
        start_discovery_responder(
            lambda: {"name": settings_dict().get("site_name") or "星空书城", "version": APP_VERSION},
            http_port=int(os.environ.get("SERVICE_PORT", "8090")),
        )
    except Exception as e:
        print("局域网发现启动失败：", e)
    yield


app = FastAPI(title="Novel Site", docs_url=None, redoc_url=None, lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=600)

RATE_BUCKET = {}
RATE_LOCK = threading.Lock()


def rate_allow(key: str, limit: int) -> bool:
    """轻量限流：key 里带分钟，避免长时间运行字典无限增长。"""
    minute = int(time.time() // 60)
    k = (key, minute)
    with RATE_LOCK:
        n = RATE_BUCKET.get(k, 0) + 1
        RATE_BUCKET[k] = n
        if len(RATE_BUCKET) > 5000:
            for old in [x for x in RATE_BUCKET if x[1] != minute]:
                RATE_BUCKET.pop(old, None)
    return n <= limit


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    """简单反爬：同一 IP 每分钟最多 240 次 API 请求，超出返回 429。"""
    path = request.url.path
    if _RESTORING and request.method in ("POST", "PUT", "DELETE") and path != "/api/health":
        from starlette.responses import JSONResponse
        return JSONResponse({"detail": "正在恢复数据，请稍后再试"}, status_code=503,
                            headers={"Retry-After": "10"})
    if path.startswith("/api/") and path not in ("/api/health", "/api/tts"):
        ip = (client_ip(request) or (request.client.host if request.client else "?") or "?")[:40]
        minute = int(time.time() // 60)
        with RATE_LOCK:
            k = (ip, minute)
            n = RATE_BUCKET.get(k, 0) + 1
            RATE_BUCKET[k] = n
            if len(RATE_BUCKET) > 5000:
                for old in [x for x in RATE_BUCKET if x[1] != minute]:
                    RATE_BUCKET.pop(old, None)
        if n > 240:
            from starlette.responses import JSONResponse
            return JSONResponse({"detail": "请求过于频繁，请稍后再试"}, status_code=429,
                                headers={"Retry-After": "60"})
    return await call_next(request)


@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=()")
    return resp


@app.middleware("http")
async def no_cache_static(request, call_next):
    resp = await call_next(request)
    path = request.url.path
    if path.startswith("/static/"):
        # 带 ?v= 的资源视为指纹化，长缓存；其余每次校验
        if request.query_params.get("v"):
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    elif path in ("/", "/index.html"):
        resp.headers["Cache-Control"] = "no-store"
    # 基础安全头（CSP 允许内联脚本/样式，本站为单页内联架构）
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    if resp.headers.get("content-type", "").startswith("text/html"):
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob: https:; media-src 'self' blob: https:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
            "connect-src 'self' https:; font-src 'self' data:; frame-ancestors 'self'")
    return resp


# ---------------- 公共接口 ---------------------------

@app.get("/api/health")
def health():
    return {"ok": True, "time": now()}


@app.get("/api/site")
def site_info():
    d = settings_dict()
    # 后台密码、TTS 本地 token/地址、邮件服务凭据绝不能出现在公开接口里
    for k in ("admin_password", "admin_password_enc", "admin_pwd_hash", "tts_local_token", "tts_local_url"):
        d.pop(k, None)
    for k in [k for k in d if k.startswith("smtp_")]:
        d.pop(k, None)
    d["need_pwd_change"] = "1" if admin_password_weak() else "0"
    d.setdefault("user_reg", "1")
    return d


APP_VERSION = "2.1.11"
APP_STARTED_AT = time.time()
APK_PAGE = "https://github.com/xyy592403989/StarryRead/releases/latest"
APK_DIR = BASE / "apk"
APK_DL = ("https://github.com/xyy592403989/StarryRead/releases/download/v%s/"
          "StarryRead-%s-release.apk")


def _ver_key(ver):
    """1.6.10 要排在 1.6.9 之后，按数字段比较。"""
    return tuple(int(x) for x in re.findall(r"\d+", ver))


def latest_apk():
    """取 apk 目录里版本号最大的安装包，文件名形如 StarryRead-1.6.10-release.apk。"""
    best, best_ver = None, ""
    try:
        for p in APK_DIR.glob("StarryRead-*-release.apk"):
            m = re.search(r"StarryRead-([0-9.]+)-release\.apk$", p.name)
            if not m or p.stat().st_size < 10000:
                continue
            ver = m.group(1)
            if not best_ver or _ver_key(ver) > _ver_key(best_ver):
                best, best_ver = p, ver
    except OSError:
        return None, ""
    return best, best_ver


def notes_text():
    """更新说明：由打包脚本把 manifest 的 changelog 写进 notes.txt。"""
    for name in ("notes.txt", "NOTES.txt"):
        f = BASE / name
        if f.exists():
            try:
                return f.read_text(encoding="utf-8").strip()
            except Exception:
                return ""
    return ""


REPO_URL = "https://github.com/xyy592403989/StarryRead"
REPO_ISSUES = REPO_URL + "/issues"
REPO_RELEASES = REPO_URL + "/releases"
LICENSE_NAME = "MIT License"
# 本地兜底更新日志（GitHub 拉不到时用）
LOCAL_CHANGELOG = [
    ("2.1.4", "新增邮箱找回密码：注册/账号页可绑邮箱，忘记密码发一次性重置链接；新增用户名实时查重、注册确认密码、密码显示/隐藏；作者可在「我的账号」自行开关书库公开；后台新增 SMTP 邮件配置与测试。"),
    ("2.1.3", "修复听书返回首页即停止；新增全局听书迷你条；在线 mp3 改用原生播放器 + 前台服务，息屏后台连续播放；网络断线自动重试，连续失败才暂停。"),
    ("2.1.2", "修复从旧版本升级安装后，旧数据库缺少 content_hash 字段导致服务启动失败；初始化顺序改为先补字段再建索引。"),
    ("2.1.1", "修复飞牛桌面入口端口显示 ${wizard_port} 导致无法打开；固定使用 8090 端口，去掉自定义端口向导。"),
    ("2.1.0", "新增后台运行状态（端口/日志/容量）、听书 4 句预取、导入同内容去重与字节进度、书签云端同步、APK 断点续传+校验和。"),
    ("1.7.6", "点段评气泡只开段评不再翻页；阅读页下拉手势添加/取消书签；阅读页禁用下拉刷新；后台新增「关于」页。"),
    ("1.7.5", "阅读页真实像素测量分页，正文铺满整屏；顶部章节名+正文铺满+底部页码电量。"),
    ("1.7.4", "阅读页测量分页（初版），去掉废弃底栏留白。"),
    ("1.7.3", "去掉浮动听钮；仅点正文中间唤出底栏；长按段落打开全屏段评。"),
    ("1.7.2", "段评只在有评论时显示气泡；音色并入设置面板。"),
    ("1.7.1", "首次打开不再弹服务器地址，直接使用内置地址。"),
    ("1.7.0", "支持整本离线阅读与离线书库；修复 APK 更新包版本错配。"),
]
_releases_cache = {"ts": 0, "data": None}


def _fetch_releases(limit=15):
    """拉 GitHub Release 列表，带 30 分钟缓存与失败兜底。"""
    now = time.time()
    if _releases_cache["data"] is not None and now - _releases_cache["ts"] < 1800:
        return _releases_cache["data"]
    items = []
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/xyy592403989/StarryRead/releases?per_page=%d" % limit,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "novelsite/%s" % APP_VERSION},
        )
        with urllib.request.urlopen(req, timeout=6) as r:
            raw = json.loads(r.read().decode("utf-8"))
        if isinstance(raw, list):
            for it in raw:
                if not isinstance(it, dict):
                    continue
                items.append({
                    "tag": (it.get("tag_name") or "").lstrip("v"),
                    "name": it.get("name") or it.get("tag_name") or "",
                    "published": (it.get("published_at") or "")[:10],
                    "body": (it.get("body") or "").strip()[:1200],
                    "url": it.get("html_url") or REPO_RELEASES,
                })
    except Exception:
        items = []
    if items:
        try:
            (DATA_DIR / "releases_cache.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    if not items:
        try:
            items = json.loads((DATA_DIR / "releases_cache.json").read_text(encoding="utf-8")) or []
        except Exception:
            items = []
    if not items:
        items = [{"tag": v, "name": "v" + v, "published": "", "body": n, "url": REPO_RELEASES} for v, n in LOCAL_CHANGELOG]
    items.sort(key=lambda x: [int(p) if p.isdigit() else 0 for p in re.findall(r"\d+", x["tag"]) or [0]], reverse=True)
    _releases_cache["data"] = items
    _releases_cache["ts"] = now
    return items


@app.get("/api/about")
def api_about(request: Request, response: Response):
    """「关于星空书城」页数据：项目信息 + 版本信息 + 更新日志。"""
    rels = _fetch_releases()
    latest = rels[0]["tag"] if rels else APP_VERSION

    def vkey(v):
        return [int(p) if p.isdigit() else 0 for p in re.findall(r"\d+", v or "")] or [0]

    is_latest = vkey(APP_VERSION) >= vkey(latest)
    etag = 'W/"%s-%s"' % (APP_VERSION, latest or "")
    if (request.headers.get("if-none-match") or "") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "public, max-age=120"
    return {
        "name": "星空书城",
        "version": APP_VERSION,
        "latest": latest,
        "is_latest": bool(is_latest),
        "repo": REPO_URL,
        "issues": REPO_ISSUES,
        "releases": REPO_RELEASES,
        "license": LICENSE_NAME,
        "license_url": REPO_URL + "/blob/main/LICENSE",
        "desc": "自建小说阅读站：手机端阅读前台（清爽风）+ 单一后台，传书、自动配封面、段评、听书，支持整本离线。",
        "recent": rels[:5],
        "all": rels,
    }


_APK_SHA_CACHE = {}


def _apk_sha256(path: Path):
    """APK 校验和，按 mtime/size 缓存，供手机端下载后校验。"""
    try:
        st = path.stat()
        key = (str(path), int(st.st_mtime), int(st.st_size))
        if _APK_SHA_CACHE.get("key") != key:
            h = hashlib.sha256()
            with path.open("rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            _APK_SHA_CACHE.clear()
            _APK_SHA_CACHE.update({"key": key, "sha": h.hexdigest()})
        return _APK_SHA_CACHE.get("sha") or ""
    except Exception:
        return ""


@app.get("/api/app/version")
def app_version():
    """手机 APK 启动时查版本：永远给「当前版本对应」的安装包，绝不返回旧包。"""
    cfg = settings_dict()
    name = f"StarryRead-{APP_VERSION}-release.apk"
    local = APK_DIR / name
    has_local = local.exists() and local.stat().st_size > 10000
    return {"version": APP_VERSION, "apk_page": APK_PAGE,
            "min_supported": cfg.get("min_version") or "1.0.0",
            "apk_version": APP_VERSION,
            "apk_url": "/api/app/apk/" + name,
            "apk_size": local.stat().st_size if has_local else 0,
            "apk_sha256": _apk_sha256(local) if has_local else "",
            "notes": notes_text()[:600],
            "force": 1 if cfg.get("force_update") == "1" else 0}


@app.get("/api/app/apk/{name}")
def app_apk(name: str):
    """站内直出 APK；本地没有这个版本时重定向到 GitHub Release 的同名包，避免下到旧版。"""
    if not re.match(r"^StarryRead-[0-9.]+-release\.apk$", name):
        raise HTTPException(404, "文件不存在")
    p = APK_DIR / name
    if p.exists() and p.stat().st_size > 10000:
        return FileResponse(str(p), media_type="application/vnd.android.package-archive",
                            filename=name, headers={"Cache-Control": "no-store"})
    m = re.search(r"StarryRead-([0-9.]+)-release\.apk$", name)
    ver = m.group(1) if m else APP_VERSION
    mirror = (settings_dict().get("apk_mirror") or "").strip()
    target = mirror or (APK_DL % (ver, ver))
    return RedirectResponse(target, status_code=302)


TTS_DIR = DATA_DIR / "_tts"


def migrate_internal_tts_dirs():
    """1.19.10：TTS 缓存/引擎从公开 /uploads 迁到 DATA_DIR，避免脚本和模型被直接下载。"""
    for old, new in ((UPLOAD_DIR / "_tts", TTS_DIR), (UPLOAD_DIR / "_tts_engine", TTS_ENGINE_DIR)):
        try:
            if not old.exists():
                continue
            new.parent.mkdir(parents=True, exist_ok=True)
            if not new.exists():
                shutil.move(str(old), str(new))
                continue
            # 新目录已存在时合并旧目录，合并后删除旧目录，避免旧 /uploads 仍可被直接下载
            if old.is_dir():
                for item in old.iterdir():
                    target = new / item.name
                    if not target.exists():
                        shutil.move(str(item), str(target))
                shutil.rmtree(str(old), ignore_errors=True)
        except Exception:
            pass


EDGE_VOICES = [
    ("zh-CN-XiaoxiaoNeural", "晓晓 · 女声（标准）"),
    ("zh-CN-XiaoyiNeural", "晓伊 · 女声（活泼）"),
    ("zh-CN-XiaochenNeural", "晓辰 · 女声（自然）"),
    ("zh-CN-XiaohanNeural", "晓涵 · 女声（沉稳）"),
    ("zh-CN-YunxiNeural", "云希 · 男声（青年）"),
    ("zh-CN-YunjianNeural", "云健 · 男声（浑厚）"),
    ("zh-CN-YunyangNeural", "云扬 · 男声（播音）"),
    ("zh-CN-XiaobeiNeural", "晓北 · 女声（东北）"),
    ("zh-CN-XiaoniNeural", "晓妮 · 女声（陕西）"),
]


def edge_available():
    try:
        import edge_tts  # noqa: F401
        return True
    except Exception:
        return False


def _edge_tts(text, spd, voice=""):
    """微软 Edge 在线语音（edge-tts），返回 mp3 字节或 None。"""
    try:
        import edge_tts
    except Exception:
        return None
    voice = voice or "zh-CN-XiaoxiaoNeural"
    pct = int(round((spd / 5.0 - 1) * 100))
    pct = max(-60, min(200, pct))
    rate = "%+d%%" % pct

    async def go():
        comm = edge_tts.Communicate(text, voice, rate=rate)
        buf = bytearray()
        async for ch in comm.stream():
            if ch.get("type") == "audio":
                buf.extend(ch.get("data") or b"")
        return bytes(buf)

    try:
        data = asyncio.run(go())
    except Exception:
        return None
    if len(data) < 2000:
        return None
    return data, ".mp3"


def engine_models():
    """本地离线引擎里的模型清单（优先返回能直接跑的 VITS 包）。"""
    root = _tts_root()
    if not root.exists():
        return []
    out = []
    packs = _vits_packs()
    if packs:
        for m in packs:
            try:
                out.append(m["onnx"].relative_to(root).as_posix())
            except Exception:
                out.append(m["onnx"].name)
        return sorted(dict.fromkeys(out))
    for p in sorted(root.rglob("*.onnx")):
        if p.is_file():
            try:
                out.append(p.relative_to(root).as_posix())
            except Exception:
                out.append(p.name)
    return out


def _local_tts(text, spd):
    """调用站长自己配的本地/自建语音引擎（地址模板里用 {text} {spd} {speed} {lang} 占位）。"""
    cfg = settings_dict()
    tpl = (cfg.get("tts_local_url") or "").strip()
    if not tpl:
        return None
    rate = max(0.2, min(3.0, spd / 5.0))
    url = (tpl.replace("{text}", urllib.parse.quote(text))
              .replace("{spd}", str(spd))
              .replace("{speed}", "%.2f" % rate)
              .replace("{lang}", "zh"))
    method = (cfg.get("tts_local_method") or "GET").upper()
    headers = {"User-Agent": "novelsite-tts/1.0"}
    tok = (cfg.get("tts_local_token") or "").strip()
    if tok:
        headers["Authorization"] = tok if tok.lower().startswith("bearer") else "Bearer " + tok
    data = None
    if method == "POST":
        headers["Content-Type"] = "application/json"
        data = json.dumps({"input": text, "text": text, "voice": "", "speed": round(rate, 2)},
                          ensure_ascii=False).encode("utf-8")
    try:
        req = urllib.request.Request(url, data=data, headers=headers)
        with urllib.request.urlopen(req, timeout=25) as r:
            body = r.read()
            ctype = r.headers.get("Content-Type", "")
        if len(body) < 1000:
            return None
        ext = ".wav" if ("wav" in ctype or body[:4] == b"RIFF") else ".mp3"
        return body, ext
    except Exception:
        return None


TTS_ENGINE_DIR = DATA_DIR / "_tts_engine"


def _tts_root():
    """语音模型根目录：后台可授权 NAS 目录，留空则用应用数据目录里的模型。"""
    try:
        p = (settings_dict().get("tts_model_dir") or "").strip()
    except Exception:
        p = ""
    if p:
        return Path(os.path.expanduser(p))
    return TTS_ENGINE_DIR


def _engine_runner():
    """在本地引擎目录里找可执行入口：tts.sh > tts.py > piper 二进制。"""
    if not TTS_ENGINE_DIR.exists():
        return None
    for name in ("tts.sh", "run.sh"):
        p = TTS_ENGINE_DIR / name
        if p.exists():
            return ("sh", p)
    for name in ("tts.py", "main.py"):
        p = TTS_ENGINE_DIR / name
        if p.exists():
            return ("py", p)
    for p in sorted(TTS_ENGINE_DIR.glob("piper*")):
        if p.is_file():
            return ("piper", p)
    bins = [p for p in sorted(TTS_ENGINE_DIR.glob("*/piper*")) if p.is_file()]
    if bins:
        return ("piper", bins[0])
    return None


def _engine_model(name=""):
    if name:
        p = TTS_ENGINE_DIR / name
        if p.is_file():
            return p
        for q in TTS_ENGINE_DIR.rglob(name):
            if q.is_file():
                return q
    for pat in ("*.onnx", "*/*.onnx"):
        for p in sorted(TTS_ENGINE_DIR.glob(pat)):
            if p.is_file():
                return p
    return None


def _vits_packs():
    """找出授权目录/上传目录里的 sherpa-onnx VITS 模型包：同目录有 .onnx、tokens.txt、lexicon.txt。"""
    root = _tts_root()
    if not root.exists() or not root.is_dir():
        return []
    out = []
    for d in [root] + [p for p in root.rglob("*") if p.is_dir()]:
        if d.name in ("dict", "__pycache__"):
            continue
        onnx = [p for p in d.glob("*.onnx") if p.is_file()]
        if not onnx:
            continue
        if not (d / "tokens.txt").is_file():
            continue
        if not (d / "lexicon.txt").is_file():
            continue
        # 优先 model.onnx，其次最大的 onnx
        on = next((p for p in onnx if p.name.lower() == "model.onnx"), None)
        if on is None:
            on = max(onnx, key=lambda p: p.stat().st_size)
        out.append({"dir": d, "onnx": on})
    return out


def tts_engine_status():
    """本地离线引擎的安装情况，后台展示用。"""
    root = _tts_root()
    runner = _engine_runner()
    packs = _vits_packs()
    files = [p for p in root.rglob("*") if p.is_file()] if root.exists() and root.is_dir() else []
    size = sum(p.stat().st_size for p in files) if files else 0
    model = _engine_model()
    return {"installed": bool(runner) or bool(packs),
            "runner": "sherpa-onnx" if packs else (runner[0] if runner else ""),
            "files": len(files),
            "size": size,
            "models": len(packs),
            "dir": str(root),
            "external": str(root) != str(TTS_ENGINE_DIR),
            "model": (packs[0]["onnx"].name if packs else (model.name if model else ""))}


_VITS_CACHE = {}
_VITS_LOCK = threading.Lock()


def _vits_pick(name=""):
    packs = _vits_packs()
    if not packs:
        return None
    want = (name or "").strip()
    if want:
        root = _tts_root()
        for m in packs:
            d = m["dir"]
            try:
                rel = d.relative_to(root).as_posix()
            except Exception:
                rel = d.name
            on = m["onnx"]
            if want in (rel, on.name, on.stem, d.name, str(d)):
                return m
        base = Path(want).name
        for m in packs:
            if base in (m["onnx"].name, m["onnx"].stem, m["dir"].name):
                return m
    return packs[0]


def _vits_load(m):
    """加载/复用 VITS 模型；最多常驻 2 个，避免多个大模型占满内存。"""
    try:
        import sherpa_onnx
    except Exception:
        return None
    d, on = m["dir"], m["onnx"]
    key = (str(on), on.stat().st_mtime, str(d / "tokens.txt"), str(d / "lexicon.txt"))
    with _VITS_LOCK:
        tts = _VITS_CACHE.get(key)
        if tts is not None:
            return tts
        try:
            cfg = sherpa_onnx.OfflineTtsConfig(
                model=sherpa_onnx.OfflineTtsModelConfig(
                    vits=sherpa_onnx.OfflineTtsVitsModelConfig(
                        model=str(on),
                        lexicon=str(d / "lexicon.txt"),
                        tokens=str(d / "tokens.txt"),
                        dict_dir=str(d / "dict") if (d / "dict").is_dir() else "",
                        data_dir=str(d),
                    ),
                    num_threads=max(2, min(4, os.cpu_count() or 2)),
                    debug=False,
                    provider="cpu",
                ),
                max_num_sentences=1,
            )
            tts = sherpa_onnx.OfflineTts(cfg)
        except Exception:
            return None
        if len(_VITS_CACHE) >= 2:
            _VITS_CACHE.pop(next(iter(_VITS_CACHE)), None)
        _VITS_CACHE[key] = tts
        return tts


def _vits_speakers(model_name=""):
    """返回模型说话人数；单说话人返回 1。"""
    m = _vits_pick(model_name)
    if not m:
        return 0
    tts = _vits_load(m)
    if tts is None:
        return 0
    try:
        return max(1, int(tts.num_speakers or 1))
    except Exception:
        return 1


def _vits_tts(text, spd, model_name="", sid=0):
    """用 sherpa-onnx 直接跑 VITS 模型包（常驻内存，避免每句重新加载 100MB 模型）。"""
    m = _vits_pick(model_name)
    if not m:
        return None
    try:
        import numpy as np
    except Exception:
        return None
    tts = _vits_load(m)
    if tts is None:
        return None
    with _VITS_LOCK:
        try:
            n = max(1, int(tts.num_speakers or 1))
            sid = max(0, min(int(sid or 0), n - 1))
            audio = tts.generate(str(text), sid=sid, speed=max(0.5, min(2.0, float(spd) / 5.0)))
        except Exception:
            return None
    try:
        pcm = (np.clip(np.asarray(audio.samples, dtype=np.float32), -1.0, 1.0) * 32767).astype(np.int16).tobytes()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(int(audio.sample_rate))
            w.writeframes(pcm)
        return buf.getvalue(), ".wav"
    except Exception:
        return None


def _engine_tts(text, spd, model_name="", sid=0):
    """跑站内本地离线引擎（模型包由后台上传），返回音频字节或 None。"""
    got = _vits_tts(text, spd, model_name, sid)
    if got:
        return got
    runner = _engine_runner()
    if not runner:
        return None
    kind, path = runner
    out = Path(tempfile.mkdtemp(prefix="tts_")) / "out.wav"
    env = dict(os.environ, TTS_SPD=str(spd), TTS_OUT=str(out), TTS_MODEL=str(model_name or ""))
    try:
        if kind == "sh":
            cmd = ["sh", str(path), text, str(out), str(spd)]
            subprocess.run(cmd, cwd=str(TTS_ENGINE_DIR), env=env, timeout=40,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        elif kind == "py":
            cmd = [sys.executable or "python3", str(path), "--text", text, "--out", str(out), "--spd", str(spd)]
            subprocess.run(cmd, cwd=str(TTS_ENGINE_DIR), env=env, timeout=40,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        else:
            model = _engine_model(model_name)
            if not model:
                return None
            try:
                os.chmod(path, 0o755)
            except OSError:
                pass
            # 语速：spd 5 为常速，越小越慢；换算成 piper 的 length_scale（越大越慢）
            scale = "%.2f" % max(0.33, min(2.5, 5.0 / max(1, spd)))
            cmd = [str(path), "-m", str(model), "-f", str(out), "--length_scale", scale]
            subprocess.run(cmd, cwd=str(TTS_ENGINE_DIR), input=text.encode("utf-8"),
                           timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if out.exists() and out.stat().st_size > 1000:
            data = out.read_bytes()
            return data, ".wav"
    except Exception:
        return None
    finally:
        shutil.rmtree(str(out.parent), ignore_errors=True)
    return None


def _find_vits_pack_dir(root: Path):
    """在解包目录里找 sherpa-onnx VITS 模型目录。"""
    cands = []
    for d in [root] + [p for p in root.iterdir() if p.is_dir()]:
        if d.name in ("dict", "__pycache__", "__MACOSX"):
            continue
        onnx = [p for p in d.glob("*.onnx") if p.is_file()]
        if onnx and (d / "tokens.txt").is_file() and (d / "lexicon.txt").is_file():
            cands.append(d)
    if not cands:
        return None
    if root in cands:
        return root
    return max(cands, key=lambda d: max((p.stat().st_size for p in d.glob("*.onnx")), default=0))


def _store_engine_zip(data, filename: str = ""):
    """解包并安装本地引擎。

    - 普通引擎包（tts.sh/tts.py/piper）：沿用替换整个引擎目录。
    - sherpa-onnx VITS 模型包（.onnx + tokens.txt + lexicon.txt）：装到 models/<名字>/，
      多个模型包可以累加，不会互相覆盖。
    """
    tmp = TTS_ENGINE_DIR.parent / "_tts_engine_tmp"
    shutil.rmtree(str(tmp), ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        for name in zf.namelist():
            if name.startswith("/") or ".." in name:
                continue
            zf.extract(name, tmp)
    vits = _find_vits_pack_dir(tmp)
    if vits is not None:
        slug = Path(filename or "").stem.strip() or vits.name or "model"
        slug = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]+", "_", slug)[:60] or "model"
        models_dir = TTS_ENGINE_DIR / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        target = models_dir / slug
        if target.exists():
            shutil.rmtree(str(target), ignore_errors=True)
        shutil.move(str(vits), str(target))
        shutil.rmtree(str(tmp), ignore_errors=True)
        _VITS_CACHE.clear()
        _CACHE.clear()
        return tts_engine_status()
    entries = [p for p in tmp.iterdir()]
    if len(entries) == 1 and entries[0].is_dir():
        for p in entries[0].iterdir():
            shutil.move(str(p), str(tmp / p.name))
        entries[0].rmdir()
    shutil.rmtree(str(TTS_ENGINE_DIR), ignore_errors=True)
    shutil.move(str(tmp), str(TTS_ENGINE_DIR))
    for p in TTS_ENGINE_DIR.rglob("*"):
        if p.is_file() and (p.suffix in (".sh", ".py") or "piper" in p.name):
            try:
                os.chmod(p, 0o755)
            except OSError:
                pass
    return tts_engine_status()


@app.post("/api/admin/tts/engine")
async def admin_tts_engine_upload(file: UploadFile = File(...),
                                  x_admin_token: str = Header(default="")):
    """上传本地离线引擎模型包（ZIP）：内含 tts.sh / tts.py / piper 二进制 + onnx 模型。"""
    require_admin(x_admin_token, "owner")
    if tts_engine_status().get("external"):
        raise HTTPException(400, "当前已使用授权的语音模型目录，上传包不会生效；请先在上面把目录留空并保存")
    data = await file.read()
    if len(data) > 300 * 1024 * 1024:
        raise HTTPException(413, "模型包超过 300MB")
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise HTTPException(400, "请上传 ZIP 格式的模型包")
    st = _store_engine_zip(data, file.filename or "")
    if not st["installed"]:
        raise HTTPException(400, "包里没找到可识别入口：sherpa-onnx VITS（.onnx + tokens.txt + lexicon.txt）、tts.sh、tts.py 或 piper")
    return st


@app.get("/api/admin/tts/engine")
def admin_tts_engine_info(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    return tts_engine_status()


class TtsDirIn(BaseModel):
    path: str = ""


@app.post("/api/admin/tts/dir")
def admin_tts_dir(body: TtsDirIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    p = (body.path or "").strip()
    if p and (not os.path.isdir(p) or not os.access(p, os.R_OK | os.X_OK)):
        raise HTTPException(400, "语音模型目录不存在或应用没有读取权限：" + p)
    with db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('tts_model_dir',?)", (p,))
        c.commit()
    _VITS_CACHE.clear()
    _CACHE.clear()
    return tts_engine_status()


@app.delete("/api/admin/tts/engine")
def admin_tts_engine_remove(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    if tts_engine_status().get("external"):
        raise HTTPException(400, "当前用的是授权目录，不能从这里删除；请在上面把目录留空并保存")
    shutil.rmtree(str(TTS_ENGINE_DIR), ignore_errors=True)
    _VITS_CACHE.clear()
    _CACHE.clear()
    return tts_engine_status()


@app.get("/api/tts/speakers")
def tts_speakers(model: str = ""):
    """多说话人模型可选音色数（首次会加载模型，约 1~2 秒）。"""
    return {"model": model or "", "speakers": _vits_speakers(model)}


@app.get("/api/tts/options")
def tts_options():
    """手机端「语音配置」用：可选的本地模型库 + Edge 音色。"""
    st = tts_engine_status()
    cfg = settings_dict()
    return {
        "edge": {"available": edge_available(),
                 "voices": [{"id": i, "name": n} for i, n in EDGE_VOICES]},
        "local": {"installed": False, "runner": "", "models": [], "size": 0},
        "current": {"engine": cfg.get("tts_engine") or "auto",
                    "voice": cfg.get("tts_edge_voice") or EDGE_VOICES[0][0]},
    }


def _tts_prune(keep: Path = None, max_files: int = 3000, max_bytes: int = 200 * 1024 * 1024):
    """语音缓存只留最近 3000 句 / 200MB，防止长期听书把 NAS 磁盘写满。"""
    try:
        files = [p for p in TTS_DIR.glob("*") if p.is_file() and p != keep]
        total = sum(p.stat().st_size for p in files)
        if len(files) <= max_files and total <= max_bytes:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        left = len(files)
        for p in files:
            if left <= max_files and total <= max_bytes:
                break
            try:
                sz = p.stat().st_size
                p.unlink()
                total -= sz
                left -= 1
            except Exception:
                continue
    except Exception:
        pass


def _tts_response(data, ext, key):
    TTS_DIR.mkdir(parents=True, exist_ok=True)
    f = TTS_DIR / (key + ext)
    if not f.exists():
        f.write_bytes(data)
    _tts_prune(keep=f)
    return FileResponse(str(f),
                        media_type="audio/wav" if ext == ".wav" else "audio/mpeg",
                        headers={"Cache-Control": "public, max-age=604800"})


@app.get("/api/tts")
def api_tts(request: Request, t: str = "", spd: int = 5, engine: str = "", voice: str = "", model: str = "", sid: int = 0):
    """朗读音频。只走在线：edge（Edge 在线语音）| baidu。"""
    if not rate_allow("tts:" + (client_ip(request) or "?"), 30):
        raise HTTPException(429, "语音合成太频繁，请稍后再试")
    text = (t or "").strip()[:200]
    if not text:
        raise HTTPException(400, "文本为空")
    spd = max(1, min(15, int(spd)))
    cfg = settings_dict()
    want = (engine or cfg.get("tts_engine") or "auto").strip().lower()
    if want == "baidu":
        cands = ["baidu"]
    else:
        cands = ["edge", "baidu"]
    local_model = model or ""
    edge_voice = voice or (cfg.get("tts_edge_voice") or "")

    for kind in cands:
        got = None
        if kind == "edge":
            got = _edge_tts(text, spd, edge_voice)
        if got:
            data, ext = got
            key = hashlib.md5(("%s|%s|%d|%d|%s" % (kind, local_model or edge_voice, spd, sid, text)).encode("utf-8")).hexdigest()
            return _tts_response(data, ext, key)

    spd_b = min(7, spd)
    key = hashlib.md5(("baidu|%d|%s" % (spd_b, text)).encode("utf-8")).hexdigest()
    cache_file = TTS_DIR / (key + ".mp3")
    TTS_DIR.mkdir(parents=True, exist_ok=True)
    if not cache_file.exists():
        url = ("https://fanyi.baidu.com/gettts?lan=zh&text=%s&spd=%d&source=web"
               % (urllib.parse.quote(text), spd_b))
        req = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36",
            "Referer": "https://fanyi.baidu.com/",
        })
        try:
            with urllib.request.urlopen(req, timeout=12) as r:
                data = r.read()
        except Exception:
            raise HTTPException(502, "语音合成失败")
        if not data or len(data) < 2000:
            raise HTTPException(502, "语音合成失败")
        cache_file.write_bytes(data)
    _tts_prune(keep=cache_file)
    return FileResponse(str(cache_file), media_type="audio/mpeg",
                        headers={"Cache-Control": "public, max-age=604800"})

@app.get("/api/home")
def home():
    with db() as c:
        cats = rows(c, "SELECT id,name FROM categories ORDER BY sort, id")
        banners = []
        hot = rows(c, "SELECT b.*, (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count "
                      "FROM books b WHERE " + TEXT_BOOKS + " ORDER BY b.views DESC, b.id DESC LIMIT 12")
        fresh = rows(c, "SELECT b.*, (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count "
                       "FROM books b WHERE " + TEXT_BOOKS + " ORDER BY b.id DESC LIMIT 12")
        feed_ads = []
    return {"banners": banners, "categories": cats, "hot": hot, "fresh": fresh, "feed_ads": feed_ads}


@app.get("/api/books")
def book_list(category_id: int = 0, q: str = "", page: int = 1, size: int = 20, kind: str = "text"):
    page = max(1, page)
    size = min(50, max(1, size))
    kind = (kind or "text").strip().lower()
    if kind not in ("text", "comic", "all"):
        kind = "text"
    if kind == "comic":
        return {"items": [], "total": 0, "page": 1, "size": size, "pages": 0}
    ck = "books:%s:%s:%s:%s" % (category_id, page, size, kind)
    if not q.strip():
        hit = cache_get(ck)
        if hit is not None:
            return hit
    with db() as c:
        where = ["(" + (PUB_BOOKS if kind in ("comic", "all") else TEXT_BOOKS) + ")"]
        params = []
        if category_id:
            where.append("category_id=?")
            params.append(category_id)
        if q.strip():
            where.append("(title LIKE ? OR author LIKE ?)")
            params += [f"%{q.strip()}%", f"%{q.strip()}%"]
        if kind == "comic":
            where.append("(COALESCE(b.kind,'text')='comic')")
        elif kind == "all":
            pass
        w = (" WHERE " + " AND ".join(where)) if where else ""
        total = c.execute("SELECT COUNT(*) FROM books b" + w, params).fetchone()[0]
        order, extra = "b.created_at DESC, b.id DESC" if kind == "comic" else "b.views DESC, b.id DESC", []
        if q.strip():
            order = "CASE WHEN b.title=? THEN 0 WHEN b.title LIKE ? THEN 1 ELSE 2 END, b.views DESC, b.id DESC"
            extra = [q.strip(), q.strip() + "%"]
        if q.strip():
            try:
                c.execute("INSERT INTO search_log(kw, hits, ts) VALUES(?,?,?)", (q.strip()[:30], int(total), time.time()))
            except Exception:
                pass
        items = rows(c, "SELECT b.*, (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count "
                        "FROM books b" + w + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                     params + extra + [size, (page - 1) * size])
    out = {"total": total, "page": page, "size": size, "items": items}
    if not q.strip():
        cache_set(ck, out, 45)
    return out


def build_recommend(liked_ids=None, seen_ids=None, seed=0, page=1, size=8, dis_ids=None):
    """智能推荐：人气 + 同品类偏好 + 上新 + 随机探索，已读过的下沉，不感兴趣的强降权。"""
    liked_ids = [int(x) for x in (liked_ids or []) if str(x).isdigit()]
    dis = set(int(x) for x in (dis_ids or []) if str(x).isdigit())
    seen_ids = set(int(x) for x in (seen_ids or []) if str(x).isdigit())
    cfg = settings_dict()
    enabled = cfg.get("rec_enabled", "1") == "1"
    try:
        w_cat = float(cfg.get("rec_cat_weight", "3") or 3)
        w_hot = float(cfg.get("rec_hot_weight", "9") or 9)
        w_new = float(cfg.get("rec_new_weight", "2") or 2)
    except ValueError:
        w_cat, w_hot, w_new = 3.0, 9.0, 2.0

    with db() as c:
        books = rows(c, "SELECT b.*, (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count "
                        "FROM books b WHERE " + TEXT_BOOKS)
        liked_cats = set()
        if liked_ids:
            liked_cats = {r["category_id"] for r in c.execute(
                "SELECT DISTINCT category_id FROM books WHERE id IN (%s)" % ",".join("?" * len(liked_ids)),
                liked_ids) if r["category_id"]}
        cats = {r["id"]: r["name"] for r in c.execute("SELECT id, name FROM categories")}

    if not enabled:
        ordered = sorted(books, key=lambda b: (b["views"] or 0), reverse=True)
        out = []
        for b in ordered:
            b["reason"] = "站长精选"
            out.append(b)
        total = len(out)
        return {"total": total, "page": page, "size": size, "seed": seed,
                "mode": "manual", "items": out[(page - 1) * size: (page - 1) * size + size]}

    now_ts = time.time()
    scored = []
    for b in books:
        # 本页之前已经展示过的书直接不再出现，避免翻页/刷新后同一本重复
        if b["id"] in seen_ids:
            continue
        hot = math.log10((b["views"] or 0) + 1) * w_hot
        chap = min(b["chapter_count"] or 0, 60) * 0.12
        s = hot + chap
        reason = "人气榜"
        if liked_cats and b["category_id"] in liked_cats:
            s += w_cat * 8
            reason = "猜你喜欢·" + (cats.get(b["category_id"]) or "同类")
        if b["created_at"]:
            try:
                age = now_ts - time.mktime(time.strptime(b["created_at"][:19], "%Y-%m-%d %H:%M:%S"))
                if age < 15 * 86400:
                    s += w_new
                    if reason == "人气榜":
                        reason = "新书上架"
            except ValueError:
                pass
        if b["id"] in seen_ids:
            s -= 7
            reason = "看过"
        if b["id"] in seen_ids:
            s -= 7
            reason = "看过"
        if b["id"] in dis:
            s -= 12
            reason = "少推荐"
        s += (((b["id"] * 2654435761 + seed * 7919) % 1000) / 1000.0) * 2.2
        b["reason"] = reason
        b["_s"] = s
        scored.append(b)
    scored.sort(key=lambda x: (x["_s"], x["id"]), reverse=True)
    for b in scored:
        b.pop("_s", None)
    total = len(scored)
    return {"total": total, "page": page, "size": size, "seed": seed,
            "mode": "smart", "items": scored[(page - 1) * size: (page - 1) * size + size]}


@app.get("/api/recommend")
def recommend(page: int = 1, size: int = 8, seed: int = 0, liked: str = "", seen: str = "",
              dis: str = ""):
    """推荐流：liked=书架/历史书籍 id，seen=已展示 id，dis=不感兴趣 id（降权不剔除）。"""
    page = max(1, page)
    size = min(30, max(1, size))
    liked_list = [x for x in liked.split(",") if x.strip().isdigit()]
    seen_list = [x for x in seen.split(",") if x.strip().isdigit()]
    dis_list = [x for x in dis.split(",") if x.strip().isdigit()]
    ck = "rec:%s:%s:%s:%s:%s:%s" % (page, size, seed, ",".join(liked_list), len(seen_list), ",".join(dis_list))
    hit = cache_get(ck)
    if hit is not None:
        return hit
    out = build_recommend(liked_list, seen_list, seed, page, size, dis_list)
    cache_set(ck, out, 30)
    return out


@app.get("/api/books/{book_id}")
def book_detail(book_id: int, x_user_token: str = Header(default="")):
    with db() as c:
        b = c.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if not b:
            raise HTTPException(404, "书籍不存在")
        if not book_visible(dict(b), x_user_token):
            raise HTTPException(404, "书籍不存在")
        c.execute("UPDATE books SET views=views+1 WHERE id=?", (book_id,))
        ch = rows(c, "SELECT id, idx, title FROM chapters WHERE book_id=? AND " + CH_PUB_PLAIN + " ORDER BY idx, id", (book_id,))
    book = dict(b)
    book["views"] = (book.get("views") or 0) + 1
    with db() as c2:
        agg = c2.execute("SELECT COUNT(*) AS n, AVG(score) AS a FROM user_state "
                         "WHERE book_id=? AND score>0", (book_id,)).fetchone()
    book["rating"] = round(agg["a"] or 0, 1)
    book["rating_count"] = agg["n"] or 0
    with db() as c3:
        cc = c3.execute("SELECT COUNT(*) FROM comments WHERE book_id=? AND status=1", (book_id,)).fetchone()[0]
    book["comment_count"] = cc or 0
    book["tags"] = [t for t in re.split(r"[,,/、\s]+", book.get("tags") or "") if t][:6]
    return {"book": book, "chapters": ch, "chapter_total": len(ch)}


def _comic_source(book_id: int):
    with db() as c:
        b = c.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if not b or (b["kind"] or "text") != "comic":
            raise HTTPException(404, "漫画不存在")
        row = c.execute("SELECT path FROM library_files WHERE book_id=? AND status='ok' ORDER BY updated_at DESC LIMIT 1", (book_id,)).fetchone()
        path = (row["path"] if row else (b["file_path"] or ""))
    if not path or Path(path).suffix.lower() != ".pdf" or not Path(path).is_file():
        raise HTTPException(404, "漫画文件不存在")
    return dict(b), Path(path)


@app.get("/api/comics/{book_id}/info")
def comic_info(book_id: int, x_user_token: str = Header(default="")):
    b, path = _comic_source(book_id)
    if not book_visible(b, x_user_token):
        raise HTTPException(404, "漫画不存在")
    try:
        pages = int(b["page_count"] or 0) or _pdf_page_count(str(path))
    except Exception as e:
        raise HTTPException(500, "PDF 读取失败：" + str(e))
    book = dict(b)
    book["tags"] = [t for t in re.split(r"[,,/、\s]+", book.get("tags") or "") if t][:6]
    return {"book": book, "pages": pages}


@app.get("/api/comics/{book_id}/pages/{page}.jpg")
def comic_page(book_id: int, page: int, x_user_token: str = Header(default=""), t: str = ""):
    b, path = _comic_source(book_id)
    if not book_visible(b, x_user_token or t):
        raise HTTPException(404, "漫画不存在")
    pages = int(b["page_count"] or 0) or _pdf_page_count(str(path))
    if page < 1 or page > pages:
        raise HTTPException(404, "页码超出范围")
    out = COMIC_CACHE / str(book_id) / ("%04d.jpg" % page)
    if not out.exists():
        try:
            _pdf_render_to(str(path), page, out, 1400)
        except Exception as e:
            raise HTTPException(500, "PDF 渲染失败：" + str(e))
    if not out.exists() or out.stat().st_size <= 0:
        raise HTTPException(500, "PDF 渲染失败")
    return FileResponse(str(out), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/comics/{book_id}/download")
def comic_download(book_id: int, x_user_token: str = Header(default=""), t: str = ""):
    b, path = _comic_source(book_id)
    if not book_visible(b, x_user_token or t):
        raise HTTPException(404, "漫画不存在")
    return FileResponse(str(path), media_type="application/pdf", filename=(b["title"] or "漫画") + ".pdf")


@app.get("/api/books/{book_id}/toc")
def book_toc(book_id: int, offset: int = 0, limit: int = 80, x_user_token: str = Header(default="")):
    """阅读页目录弹层：按页返回章节，长书不用一次性拉完。"""
    limit = min(200, max(10, limit))
    offset = max(0, offset)
    with db() as c:
        b = c.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if not b or not book_visible(dict(b), x_user_token):
            raise HTTPException(404, "书籍不存在")
        total = c.execute("SELECT COUNT(*) FROM chapters WHERE book_id=? AND " + CH_PUB_PLAIN, (book_id,)).fetchone()[0]
        items = rows(c, "SELECT id, idx, title FROM chapters WHERE book_id=? AND " + CH_PUB_PLAIN + " ORDER BY idx, id LIMIT ? OFFSET ?",
                     (book_id, limit, offset))
    return {"total": total, "items": items, "has_more": offset + limit < total}


@app.get("/api/chapters/{chapter_id}")
def chapter_detail(chapter_id: int, request: Request, x_user_token: str = Header(default="")):
    with db() as c:
        ch = c.execute("SELECT * FROM chapters WHERE id=? AND " + CH_PUB_PLAIN, (chapter_id,)).fetchone()
        if not ch:
            raise HTTPException(404, "章节不存在")
        prev = c.execute("SELECT id FROM chapters WHERE book_id=? AND idx<? AND " + CH_PUB_PLAIN +
                         " ORDER BY idx DESC, id DESC LIMIT 1", (ch["book_id"], ch["idx"])).fetchone()
        nxt = c.execute("SELECT id FROM chapters WHERE book_id=? AND idx>? AND " + CH_PUB_PLAIN +
                        " ORDER BY idx, id LIMIT 1", (ch["book_id"], ch["idx"])).fetchone()
        book = c.execute("SELECT * FROM books WHERE id=?", (ch["book_id"],)).fetchone()
        if not book or not book_visible(dict(book), x_user_token):
            raise HTTPException(404, "章节不存在")
        dev = (request.headers.get("x-device") or "")[:60] or "anon"
        if dev != "anon":
            c.execute("INSERT OR IGNORE INTO chapter_reads(chapter_id,book_id,device,day) VALUES(?,?,?,?)",
                      (chapter_id, ch["book_id"], dev, time.strftime("%Y-%m-%d")))
    if book and not book_visible(dict(book), x_user_token):
        raise HTTPException(404, "章节不存在")
    return {"chapter": dict(ch), "book": dict(book) if book else None,
            "prev_id": prev["id"] if prev else None, "next_id": nxt["id"] if nxt else None}


@app.get("/api/books/{book_id}/search")
def book_search(book_id: int, q: str = "", limit: int = 20, offset: int = 0,
                x_user_token: str = Header(default="")):
    """全书搜索：优先走 FTS5 trigram 索引，命中后取章节 + 分页 + 精确字符位置（pos）。"""
    kw = (q or "").strip()
    if not kw:
        return {"q": kw, "total": 0, "items": [], "has_more": False}
    limit = min(50, max(1, limit))
    offset = max(0, offset)
    like = "%" + kw + "%"
    with db() as c:
        bb = c.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if not bb or not book_visible(dict(bb), x_user_token):
            raise HTTPException(404, "书籍不存在")
        ids = None
        if len(kw) >= 3:   # trigram 分词至少要 3 个字，短词直接扫正文
            try:
                ids = [r[0] for r in c.execute(
                    "SELECT f.rowid FROM chapter_fts f JOIN chapters ch ON ch.id=f.rowid "
                    "WHERE ch.book_id=? AND " + CH_PUB + " AND chapter_fts MATCH ? ORDER BY f.rowid",
                    (book_id, '"' + kw.replace('"', '""') + '"')).fetchall()]
            except Exception:
                ids = None
        if ids:
            chs = [c.execute("SELECT id, idx, title, content FROM chapters WHERE id=?", (i,)).fetchone() for i in ids]
            chs = [x for x in chs if x]
        else:
            chs = c.execute("SELECT id, idx, title, content FROM chapters WHERE book_id=? AND " + CH_PUB_PLAIN + " ORDER BY idx, id",
                            (book_id,)).fetchall()

    items, total = [], 0
    for ch in chs:
        text = ch["content"] or ""
        title = ch["title"] or ""
        hits = []
        pos = text.find(kw)
        while pos >= 0 and len(hits) < 4:
            hits.append((pos, text[max(0, pos - 18): pos + len(kw) + 22].replace("\n", " ")))
            pos = text.find(kw, pos + len(kw))
        if kw in title:
            hits.insert(0, (-1, "【标题】" + title))
        if not hits:
            continue
        total += 1
        for p, snip in hits:
            items.append({"chapter_id": ch["id"], "idx": ch["idx"], "title": title,
                          "snippet": snip.strip(), "pos": p})
    page_items = items[offset: offset + limit]
    return {"q": kw, "total": total, "items": page_items, "hits": len(items),
            "has_more": offset + limit < len(items)}

@app.get("/api/books/{book_id}/full")
def book_full(book_id: int, x_user_token: str = Header(default="")):
    """整本下载：返回全部章节正文，客户端可离线缓存。"""
    with db() as c:
        b = c.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if not b or not book_visible(dict(b), x_user_token):
            raise HTTPException(404, "书籍不存在")
        chs = c.execute("SELECT id, idx, title, content FROM chapters WHERE book_id=? AND " + CH_PUB_PLAIN + " ORDER BY idx, id", (book_id,)).fetchall()
    return {"book": dict(b), "chapters": [dict(x) for x in chs]}


class StateIn(BaseModel):
    device: str = ""
    book: int = 0
    score: int = -1
    last_ch: int = -1
    last_pct: float = -1
    bookmark: Optional[dict] = None
    mark_delete: int = 0


@app.get("/api/state")
def get_state(device: str = "", book: int = 0):
    """本机评分/书签/进度 + 这本书的平均分。"""
    if not device or not book:
        return {"score": 0, "avg": 0, "count": 0, "last_ch": 0, "last_pct": 0, "bookmarks": []}
    with db() as c:
        r = c.execute("SELECT * FROM user_state WHERE device=? AND book_id=?", (device, book)).fetchone()
        agg = c.execute("SELECT COUNT(*) AS n, AVG(score) AS a FROM user_state "
                        "WHERE book_id=? AND score>0", (book,)).fetchone()
    bms = []
    if r and r["bookmarks"]:
        try:
            bms = json.loads(r["bookmarks"]) or []
        except Exception:
            bms = []
    return {"score": (r["score"] if r else 0) or 0,
            "avg": round(agg["a"] or 0, 1), "count": agg["n"] or 0,
            "last_ch": (r["last_ch"] if r else 0) or 0,
            "last_pct": (r["last_pct"] if r else 0) or 0,
            "bookmarks": bms}


@app.post("/api/state")
def set_state(body: StateIn):
    """一次接口覆盖：打分、存进度、加/删书签。"""
    if not body.device or not body.book:
        raise HTTPException(400, "参数不全")
    with db() as c:
        r = c.execute("SELECT * FROM user_state WHERE device=? AND book_id=?",
                      (body.device, body.book)).fetchone()
        bms = []
        if r and r["bookmarks"]:
            try:
                bms = json.loads(r["bookmarks"]) or []
            except Exception:
                bms = []
        score = body.score if body.score >= 0 else ((r["score"] if r else 0) or 0)
        last_ch = body.last_ch if body.last_ch >= 0 else ((r["last_ch"] if r else 0) or 0)
        last_pct = body.last_pct if body.last_pct >= 0 else ((r["last_pct"] if r else 0) or 0)
        if body.mark_delete:
            bms = [x for x in bms if int(x.get("cid") or 0) != int(body.mark_delete)]
        if body.bookmark:
            bm = dict(body.bookmark)
            bm["t"] = int(time.time())
            bms = [x for x in bms if not (int(x.get("cid") or 0) == int(bm.get("cid") or 0)
                                         and int(x.get("pos") or 0) == int(bm.get("pos") or 0))]
            bms.insert(0, bm)
        bms = bms[:200]
        if r:
            c.execute("UPDATE user_state SET score=?, last_ch=?, last_pct=?, bookmarks=?, updated_at=? "
                      "WHERE id=?", (int(score), int(last_ch), float(last_pct),
                                     json.dumps(bms, ensure_ascii=False), now(), r["id"]))
        else:
            c.execute("INSERT INTO user_state(device, book_id, score, last_ch, last_pct, bookmarks, updated_at) "
                      "VALUES(?,?,?,?,?,?,?)", (body.device, body.book, int(score), int(last_ch),
                                                float(last_pct), json.dumps(bms, ensure_ascii=False), now()))
        agg = c.execute("SELECT COUNT(*) AS n, AVG(score) AS a FROM user_state "
                        "WHERE book_id=? AND score>0", (body.book,)).fetchone()
    return {"ok": True, "score": int(score), "avg": round(agg["a"] or 0, 1), "count": agg["n"] or 0,
            "bookmarks": bms}


@app.get("/api/ads")
def ads(position: str = "reader_bottom"):
    # 广告功能已关闭：保留兼容接口，但不再返回任何素材
    return []


@app.get("/api/ads/interstitial")
def ads_interstitial():
    # 广告功能已关闭：老客户端也会收到 enabled=false，不会再弹插屏
    return {"enabled": False, "every": 0, "image_seconds": 0, "image_free_minutes": 0,
            "video_seconds": 0, "video_free_minutes": 0, "items": []}


# ---------------- 后台 ---------------------------

class LoginIn(BaseModel):
    password: str
    username: str = ""


@app.post("/api/admin/login")
def admin_login(body: LoginIn, request: Request):
    ip = client_ip(request) or (request.client.host if request.client else "?") or "?"
    with db() as c:
        n = c.execute("SELECT COUNT(*) FROM login_fail WHERE ip=? AND ts>?", (ip, time.time() - 600)).fetchone()[0]
        if n >= 5:
            raise HTTPException(429, "密码错误次数过多，请 10 分钟后再试")
        if not verify_admin_password(body.password):
            c.execute("INSERT INTO login_fail(ip, ts) VALUES(?,?)", (ip, time.time()))
            c.execute("DELETE FROM login_fail WHERE ts<?", (time.time() - 86400 * 7,))
            c.commit()
            raise HTTPException(401, "密码错误")
        c.execute("DELETE FROM login_fail WHERE ip=?", (ip,))
    return {"token": admin_token(), "need_change": admin_password_weak(),
            "expires_in_days": TOKEN_DAYS}


class PasswordIn(BaseModel):
    old: str = ""
    new: str = ""


@app.post("/api/password")
def change_password(body: PasswordIn, request: Request):
    """手机端「用户管理」改登录密码：用原密码校验，改完返回新 token。"""
    ip = client_ip(request) or (request.client.host if request.client else "?") or "?"
    key = "pwd:" + ip
    with db() as c:
        n = c.execute("SELECT COUNT(*) FROM login_fail WHERE ip=? AND ts>?", (key, time.time() - 600)).fetchone()[0]
        if n >= 5:
            raise HTTPException(429, "密码错误次数过多，请 10 分钟后再试")
        if not verify_admin_password(body.old or ""):
            c.execute("INSERT INTO login_fail(ip, ts) VALUES(?,?)", (key, time.time()))
            c.commit()
            raise HTTPException(401, "原密码不正确")
        nw = (body.new or "").strip()
        if weak_password_value(nw):
            raise HTTPException(400, "新密码至少 8 位，且不能是常见弱密码")
        c.execute("DELETE FROM login_fail WHERE ip=?", (key,))
    set_admin_password(nw)
    return {"ok": True, "token": admin_token(nw)}


def norm_tags(raw: str) -> str:
    """标签统一成空格分隔、去重、最多 6 个。"""
    parts = [x.strip() for x in re.split(r"[,，、\s]+", raw or "") if x.strip()]
    out, seen = [], set()
    for x in parts:
        if x not in seen:
            seen.add(x); out.append(x[:10])
    return " ".join(out[:6])


class BookIn(BaseModel):
    title: str
    author: str = ""
    category_id: int = 0
    cover: str = ""
    intro: str = ""
    status: str = "连载"
    tags: str = ""
    publish_at: str = ""   # 定时上架，留空立即


@app.get("/api/admin/books")
def admin_books(q: str = "", page: int = 1, size: int = 20, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    page = max(1, page)
    with db() as c:
        w = " WHERE COALESCE(kind,'text')='text'"
        params = []
        if q.strip():
            w += " AND title LIKE ?"
            params = [f"%{q.strip()}%"]
        total = c.execute("SELECT COUNT(*) FROM books" + w, params).fetchone()[0]
        items = rows(c, "SELECT b.*, (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count FROM books b"
                        + w + " ORDER BY b.id DESC LIMIT ? OFFSET ?", params + [size, (page - 1) * size])
    return {"total": total, "items": items}


class ReviewIn(BaseModel):
    approve: bool = False
    note: str = ""


@app.get("/api/admin/books/review")
def admin_books_review(status: str = "pending", x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    status = status if status in ("pending", "rejected", "approved") else "pending"
    with db() as c:
        items = rows(c, "SELECT b.*, u.username AS owner_name, u.nickname AS owner_nick, "
                        "(SELECT COUNT(*) FROM chapters WHERE book_id=b.id) AS chapter_count "
                        "FROM books b LEFT JOIN users u ON u.id=b.owner_id "
                        "WHERE COALESCE(b.owner_id,0)>0 AND COALESCE(b.review_status,'approved')=? "
                        "ORDER BY b.id DESC LIMIT 200", (status,))
    return {"items": items}


@app.post("/api/admin/books/{book_id}/review")
def admin_book_review(book_id: int, body: ReviewIn, request: Request, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    with db() as c:
        r = c.execute("SELECT title, COALESCE(owner_id,0) AS owner_id FROM books WHERE id=?", (book_id,)).fetchone()
        if not r or int(r["owner_id"] or 0) <= 0:
            raise HTTPException(404, "不是作者投稿")
        if body.approve:
            c.execute("UPDATE books SET review_status='approved', public=1, updated_at=? WHERE id=?", (now(), book_id))
        else:
            c.execute("UPDATE books SET review_status='rejected', public=0, updated_at=? WHERE id=?", (now(), book_id))
    _CACHE.clear()
    audit(request, "审核通过书籍" if body.approve else "驳回书籍", (r["title"] or "") + "#%d" % book_id)
    return {"ok": True, "approved": bool(body.approve)}


@app.post("/api/admin/books")
def admin_book_create(body: BookIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    cover = (body.cover or "").strip()
    if not cover:
        cover = auto_cover(body.title, body.author)
    with db() as c:
        cur = c.execute("INSERT INTO books(title,author,category_id,cover,intro,status,tags,publish_at,created_at,updated_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?)",
                        (body.title, body.author, body.category_id, cover, body.intro, body.status,
                         norm_tags(body.tags), (body.publish_at or "").strip()[:19], now(), now()))
        bid = cur.lastrowid
    invalidate_book_cache()
    return {"id": bid, "cover": cover}


@app.put("/api/admin/books/{book_id}")
def admin_book_update(book_id: int, body: BookIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        cur = c.execute("SELECT cover FROM books WHERE id=?", (book_id,)).fetchone()
        if not cur:
            raise HTTPException(404, "书籍不存在")
        cover = (body.cover or "").strip() or (cur["cover"] or "")
        c.execute("UPDATE books SET title=?,author=?,category_id=?,cover=?,intro=?,status=?,tags=?,publish_at=?,updated_at=? WHERE id=?",
                  (body.title, body.author, body.category_id, cover, body.intro, body.status,
                   norm_tags(body.tags), (body.publish_at or "").strip()[:19], now(), book_id))
    invalidate_book_cache()
    return {"ok": True, "cover": cover}


@app.delete("/api/admin/books/{book_id}")
def admin_book_delete(book_id: int, request: Request, x_admin_token: str = Header(default=""),
                      x_admin_pwd: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    # 危险操作二次验证：必须再带一次后台密码
    if not verify_admin_password(x_admin_pwd or ""):
        raise HTTPException(403, "请再次输入后台密码确认删除")
    with db() as c:
        title = c.execute("SELECT title FROM books WHERE id=?", (book_id,)).fetchone()
        c.execute("DELETE FROM chapters WHERE book_id=?", (book_id,))
        c.execute("DELETE FROM comments WHERE book_id=?", (book_id,))
        c.execute("UPDATE library_files SET book_id=0,status='ignored',updated_at=? WHERE book_id=?", (now(), book_id))
        c.execute("DELETE FROM books WHERE id=?", (book_id,))
        _CACHE.clear()
    shutil.rmtree(COMIC_CACHE / str(book_id), ignore_errors=True)
    audit(request, "删除书籍", (title["title"] if title else "") + "#%d" % book_id)
    return {"ok": True}


class LibraryConfigIn(BaseModel):
    dir: str = ""
    book_dir: str = ""
    recursive: bool = True
    incremental: bool = True
    auto: bool = True


class LibraryScanIn(BaseModel):
    kind: str = "book"       # book=书城（TXT/EPUB）；comic=漫画（PDF）
    dir: str = ""
    recursive: bool = True
    incremental: bool = True
    limit: int = 10000


@app.get("/api/admin/library")
def admin_library(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    cfg = _library_config()
    with db() as c:
        files_text = c.execute("SELECT COUNT(*) FROM library_files l JOIN books b ON b.id=l.book_id WHERE l.status='ok' AND COALESCE(b.kind,'text')='text'").fetchone()[0]
        books_text = c.execute("SELECT COUNT(*) FROM books WHERE COALESCE(kind,'text')='text'").fetchone()[0]
        last_raw = c.execute("SELECT value FROM settings WHERE key='library_last_scan'").fetchone()
    try:
        last = json.loads(last_raw["value"]) if last_raw and last_raw["value"] else {}
    except Exception:
        last = {}
    return {"config": cfg,
            "stats": {"files": files_text, "books": books_text,
                      "files_text": files_text, "books_text": books_text},
            "exists": os.path.isdir(cfg["book_dir"]),
            "book_exists": os.path.isdir(cfg["book_dir"]),
            "last": last}


@app.post("/api/admin/library/config")
def admin_library_config(body: LibraryConfigIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    book = (body.book_dir or body.dir or "").strip()
    if not book:
        raise HTTPException(400, "书城目录不能为空")
    with db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_book_dir',?)", (book,))
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_dir',?)", (book,))
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_recursive',?)", ("1" if body.recursive else "0",))
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_incremental',?)", ("1" if body.incremental else "0",))
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_auto',?)", ("1" if body.auto else "0",))
        c.commit()
    return {"ok": True, "config": _library_config(),
            "book_exists": os.path.isdir(book)}


@app.post("/api/admin/library/scan")
def admin_library_scan(body: LibraryScanIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    global LIBRARY_ACTIVE_JOB
    kind = "book"
    old = LIBRARY_JOBS.get(LIBRARY_ACTIVE_JOB)
    if old and old.get("state") == "running":
        return {"job": LIBRARY_ACTIVE_JOB, "state": "running", "total": old.get("total", 0), "kind": old.get("kind", "book")}
    root = (body.dir or _library_dir(kind)).strip()
    if not os.path.isdir(root):
        raise HTTPException(400, "书城目录不存在或应用没有访问权限：" + root)
    with db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_book_dir',?)", (root,))
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_dir',?)", (root,))
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_recursive',?)", ("1" if body.recursive else "0",))
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_incremental',?)", ("1" if body.incremental else "0",))
        c.commit()
    job_id = _spawn_library_scan(root, bool(body.recursive), bool(body.incremental), "manual", kind)
    if not job_id:
        old = LIBRARY_JOBS.get(LIBRARY_ACTIVE_JOB)
        return {"job": LIBRARY_ACTIVE_JOB, "state": "running", "total": old.get("total", 0) if old else 0, "kind": kind}
    return {"job": job_id, "state": "running", "kind": kind, "dir": root}


@app.get("/api/admin/library/scan/status")
def admin_library_scan_status(job: str = "", x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    jid = job or LIBRARY_ACTIVE_JOB
    j = LIBRARY_JOBS.get(jid)
    if not j:
        raise HTTPException(404, "扫描任务不存在")
    return j


@app.get("/api/admin/library/files")
def admin_library_files(limit: int = 100, kind: str = "book", x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    limit = max(1, min(int(limit or 100), 500))
    where = " WHERE COALESCE(b.kind,'text')='text'" if kind != "all" else ""
    with db() as c:
        items = rows(c, "SELECT l.path,l.book_id,l.mtime,l.size,l.status,l.error,l.updated_at,b.title,COALESCE(b.kind,'text') AS book_kind "
                        "FROM library_files l LEFT JOIN books b ON b.id=l.book_id " + where +
                        " ORDER BY l.updated_at DESC LIMIT ?", (limit,))
    return {"items": items}


@app.get("/api/admin/books/{book_id}/chapters")
def admin_chapters(book_id: int, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        return rows(c, "SELECT id, idx, title, LENGTH(content) AS len, COALESCE(status,1) AS status, COALESCE(publish_at,'') AS publish_at FROM chapters WHERE book_id=? ORDER BY idx, id",
                    (book_id,))


class ChapterIn(BaseModel):
    title: str
    content: str = ""
    status: int = 1          # 0=草稿，1=已发布
    publish_at: str = ""     # 定时发布，格式 YYYY-MM-DD HH:MM，留空立即发布


@app.post("/api/admin/books/{book_id}/chapters")
def admin_chapter_add(book_id: int, body: ChapterIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        if not c.execute("SELECT 1 FROM books WHERE id=?", (book_id,)).fetchone():
            raise HTTPException(404, "书籍不存在")
        seq = c.execute("SELECT COALESCE(MAX(idx),0)+1 FROM chapters WHERE book_id=?", (book_id,)).fetchone()[0]
        cur = c.execute("INSERT INTO chapters(book_id,idx,title,content,created_at,status,publish_at) VALUES(?,?,?,?,?,?,?)",
                        (book_id, seq, body.title, body.content, now(),
                         1 if body.status else 0, (body.publish_at or "").strip()[:19]))
        c.execute("UPDATE books SET updated_at=? WHERE id=?", (now(), book_id))
    invalidate_book_cache()
    return {"id": cur.lastrowid, "idx": seq}


class BulkIn(BaseModel):
    text: str
    publish_at: str = ""
    status: int = 1


HEAD_RE = re.compile(r"^\s*第\s*[0-9一二三四五六七八九十百千万零两]+\s*[章节回卷].*$")


@app.post("/api/admin/books/{book_id}/chapters/bulk")
def admin_chapter_bulk(book_id: int, body: BulkIn, x_admin_token: str = Header(default="")):
    """按"第X章"标题切分整本书，没有标题则整段作为一章"""
    require_admin(x_admin_token)
    text = body.text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    heads = [i for i, l in enumerate(lines) if HEAD_RE.match(l) and len(l.strip()) <= 40]
    parts = []
    if heads:
        for n, start in enumerate(heads):
            end = heads[n + 1] if n + 1 < len(heads) else len(lines)
            title = lines[start].strip()
            content = "\n".join(lines[start + 1:end]).strip()
            parts.append((title, content))
    else:
        parts = [("第1章", text.strip())]
    with db() as c:
        seq = c.execute("SELECT COALESCE(MAX(idx),0) FROM chapters WHERE book_id=?", (book_id,)).fetchone()[0]
        for i, (title, content) in enumerate(parts, start=1):
            c.execute("INSERT INTO chapters(book_id,idx,title,content,created_at,status,publish_at) VALUES(?,?,?,?,?,?,?)",
                      (book_id, seq + i, title, content, now(),
                       1 if body.status else 0, (body.publish_at or "").strip()[:19]))
        c.execute("UPDATE books SET updated_at=? WHERE id=?", (now(), book_id))
    invalidate_book_cache()
    return {"ok": True, "count": len(parts)}


@app.put("/api/admin/chapters/{chapter_id}")
def admin_chapter_update(chapter_id: int, body: ChapterIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        if not c.execute("SELECT 1 FROM chapters WHERE id=?", (chapter_id,)).fetchone():
            raise HTTPException(404, "章节不存在")
        c.execute("UPDATE chapters SET title=?, content=?, status=?, publish_at=? WHERE id=?",
                  (body.title, body.content, 1 if body.status else 0, (body.publish_at or "").strip()[:19], chapter_id))
    invalidate_book_cache()
    return {"ok": True}


@app.get("/api/admin/chapters/{chapter_id}")
def admin_chapter_get(chapter_id: int, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        ch = c.execute("SELECT id, book_id, idx, title, content, COALESCE(status,1) AS status, "
                       "COALESCE(publish_at,'') AS publish_at FROM chapters WHERE id=?", (chapter_id,)).fetchone()
    if not ch:
        raise HTTPException(404, "章节不存在")
    return dict(ch)


@app.delete("/api/admin/chapters/{chapter_id}")
def admin_chapter_delete(chapter_id: int, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        c.execute("DELETE FROM chapters WHERE id=?", (chapter_id,))
    invalidate_book_cache()
    return {"ok": True}


class CatIn(BaseModel):
    name: str
    sort: int = 0


class CategoryOrderIn(BaseModel):
    ids: list[int] = []


@app.post("/api/admin/categories/reorder")
def admin_categories_reorder(body: CategoryOrderIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    ids = [int(x) for x in (body.ids or []) if int(x) > 0]
    if not ids:
        raise HTTPException(400, "分类顺序为空")
    with db() as c:
        for i, cid in enumerate(ids):
            c.execute("UPDATE categories SET sort=? WHERE id=?", (i, cid))
        c.commit()
    return {"ok": True, "ids": ids}


@app.get("/api/admin/categories")
def admin_cats(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        return rows(c, "SELECT id,name,sort FROM categories ORDER BY sort, id")


@app.post("/api/admin/categories")
def admin_cat_add(body: CatIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(400, "分类名不能为空")
    with db() as c:
        r = c.execute("SELECT id FROM categories WHERE name=?", (name,)).fetchone()
        if r:
            return {"id": r["id"], "existed": True}
        cur = c.execute("INSERT INTO categories(name, sort) VALUES(?,?)", (name, body.sort))
    return {"id": cur.lastrowid}


@app.put("/api/admin/categories/{cat_id}")
def admin_cat_update(cat_id: int, body: CatIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        c.execute("UPDATE categories SET name=?, sort=? WHERE id=?", (body.name, body.sort, cat_id))
    return {"ok": True}


@app.delete("/api/admin/categories/{cat_id}")
def admin_cat_delete(cat_id: int, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        c.execute("DELETE FROM categories WHERE id=?", (cat_id,))
    return {"ok": True}


class SettingsIn(BaseModel):
    values: dict


# 这些配置会让服务端访问本机文件/内网、修改更新策略或开放注册，只允许站长改
_OWNER_ONLY_SETTINGS = {
    "tts_local_url", "tts_local_method", "tts_local_token", "tts_engine", "tts_edge_voice",
    "force_update", "min_version", "splash_enabled", "user_reg", "author_reg",
    "site_url", "smtp_enabled", "smtp_host", "smtp_port", "smtp_security", "smtp_user", "smtp_from",
}


@app.get("/api/admin/settings")
def admin_settings_get(x_admin_token: str = Header(default="")):
    role = require_admin(x_admin_token)
    d = settings_dict()
    for k in ("admin_password", "admin_password_enc", "admin_pwd_hash", "smtp_pass_enc"):
        d.pop(k, None)
    # 广告模块已移除，老库里的 ad_* 配置不再对后台暴露
    for k in [k for k in d if k.startswith("ad_")]:
        d.pop(k, None)
    if role != "owner":
        for k in _OWNER_ONLY_SETTINGS:
            d.pop(k, None)
    return {"values": d}


@app.put("/api/admin/settings")
def admin_settings(body: SettingsIn, request: Request, x_admin_token: str = Header(default="")):
    role = require_admin(x_admin_token)
    if role != "owner":
        bad = [k for k in body.values if k in _OWNER_ONLY_SETTINGS]
        if bad:
            raise HTTPException(403, "该配置仅站长账号可修改")
    with db() as c:
        for k, v in body.values.items():
            if k in DEFAULT_SETTINGS:
                c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                          "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, str(v)))
    audit(request, "修改站点设置", ",".join(sorted(body.values.keys()))[:120])
    return {"ok": True}


@app.get("/api/admin/recommend/settings")
def admin_rec_get(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    cfg = settings_dict()
    return {
        "enabled": cfg.get("rec_enabled", "1") == "1",
        "cat_weight": float(cfg.get("rec_cat_weight", "3") or 3),
        "hot_weight": float(cfg.get("rec_hot_weight", "9") or 9),
        "new_weight": float(cfg.get("rec_new_weight", "2") or 2),
    }


class RecIn(BaseModel):
    enabled: bool = True
    cat_weight: float = 3
    hot_weight: float = 9
    new_weight: float = 2


@app.put("/api/admin/recommend/settings")
def admin_rec_put(body: RecIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        for k, v in {
            "rec_enabled": "1" if body.enabled else "0",
            "rec_cat_weight": str(body.cat_weight),
            "rec_hot_weight": str(body.hot_weight),
            "rec_new_weight": str(body.new_weight),
        }.items():
            c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
    return {"ok": True}


@app.get("/api/admin/recommend/preview")
def admin_rec_preview(size: int = 6, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    d = build_recommend([], [], 0, 1, min(20, max(1, size)))
    with db() as c:
        stats = {
            "books": c.execute("SELECT COUNT(*) FROM books").fetchone()[0],
            "chapters": c.execute("SELECT COUNT(*) FROM chapters").fetchone()[0],
            "views": c.execute("SELECT COALESCE(SUM(views),0) FROM books").fetchone()[0],
        }
    d["stats"] = stats
    return d


ALLOWED_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


@app.get("/api/admin/cover/search")
def admin_cover_search(title: str = "", author: str = "", pick: str = "",
                       x_admin_token: str = Header(default="")):
    """按书名去网上找封面，下载成功后返回本地 /uploads 地址。pick 时只下载指定那张。"""
    require_admin(x_admin_token, "owner")
    urls = find_cover_urls(title, author)
    if pick:
        if not pick.startswith(("http://", "https://")):
            raise HTTPException(400, "链接不对")
        p = download_cover(pick)
        return {"url": p or "", "candidates": urls[:6]}
    for u in urls:
        p = download_cover(u)
        if p:
            return {"url": p, "candidates": urls[:6]}
    return {"url": "", "candidates": urls[:6]}


@app.post("/api/admin/covers/fill")
def admin_covers_fill(limit: int = 5, x_admin_token: str = Header(default="")):
    """给所有没封面的书批量补图（一次最多 limit 本，避免超时）。"""
    require_admin(x_admin_token)
    limit = max(1, min(10, limit))
    done = []
    with db() as c:
        miss = rows(c, "SELECT id, title, author FROM books WHERE cover IS NULL OR cover='' ORDER BY id")
    for b in miss[:limit]:
        p = auto_cover(b["title"], b["author"] or "")
        if not p:
            continue
        with db() as c:
            c.execute("UPDATE books SET cover=? WHERE id=?", (p, b["id"]))
        done.append({"id": b["id"], "title": b["title"], "cover": p})
    return {"filled": len(done), "items": done, "remain": max(0, len(miss) - limit)}


@app.get("/api/admin/stats")
def admin_stats(x_admin_token: str = Header(default="")):
    """后台数据看板：总量 + 近 7 天 + 热门榜。"""
    require_admin(x_admin_token)
    out = {}
    with db() as c:
        out["books"] = c.execute("SELECT COUNT(*) FROM books").fetchone()[0]
        out["chapters"] = c.execute("SELECT COUNT(*) FROM chapters").fetchone()[0]
        out["users"] = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        out["comments"] = c.execute("SELECT COUNT(*) FROM comments WHERE status=1").fetchone()[0]
        out["reads"] = c.execute("SELECT COUNT(*) FROM user_state WHERE last_ch>0").fetchone()[0]
        days = []
        for i in range(6, -1, -1):
            d = time.strftime("%Y-%m-%d", time.localtime(time.time() - i * 86400))
            n = c.execute("SELECT COUNT(*) FROM comments WHERE substr(created_at,1,10)=?", (d,)).fetchone()[0]
            r = c.execute("SELECT COUNT(*) FROM user_state WHERE substr(updated_at,1,10)=?", (d,)).fetchone()[0]
            days.append({"d": d[5:], "comments": n, "reads": r})
        out["days"] = days
        out["hot"] = rows(c, "SELECT b.id, b.title, COUNT(s.id) AS n FROM user_state s "
                            "JOIN books b ON b.id=s.book_id WHERE s.last_ch>0 "
                            "GROUP BY s.book_id ORDER BY n DESC LIMIT 8")
    return out


def _dir_stats(path: Path):
    files = 0
    size = 0
    try:
        for p in path.rglob("*"):
            if p.is_file():
                files += 1
                size += p.stat().st_size
    except Exception:
        pass
    return {"files": files, "size": size}


def _tail_file(path: Path, lines: int = 60):
    try:
        if not path.exists():
            return ""
        raw = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(raw[-lines:])
    except Exception:
        return ""


@app.get("/api/admin/runtime")
def admin_runtime(x_admin_token: str = Header(default="")):
    """后台「运行状态」：版本、端口、服务健康、数据/缓存大小和最近错误。"""
    require_admin(x_admin_token)
    log_paths = []
    pkgvar = (os.environ.get("TRIM_PKGVAR") or "").strip()
    if pkgvar:
        log_paths.append(Path(pkgvar) / "app.log")
    log_paths.append(DATA_DIR / "app.log")
    log_text = ""
    used_log = ""
    for p in log_paths:
        if p.exists():
            log_text = _tail_file(p, 80)
            used_log = str(p)
            break
    err_lines = [x for x in log_text.splitlines() if ("ERROR" in x or "Traceback" in x or "Exception" in x)]
    with db() as c:
        counts = {
            "books": c.execute("SELECT COUNT(*) FROM books").fetchone()[0],
            "chapters": c.execute("SELECT COUNT(*) FROM chapters").fetchone()[0],
            "users": c.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "comments": c.execute("SELECT COUNT(*) FROM comments WHERE COALESCE(status,'ok')='ok'").fetchone()[0],
        }
        quick = c.execute("SELECT 1").fetchone()
    try:
        disk = shutil.disk_usage(str(DATA_DIR))
        disk_info = {"total": disk.total, "used": disk.used, "free": disk.free}
    except Exception:
        disk_info = {"total": 0, "used": 0, "free": 0}
    return {
        "ok": bool(quick),
        "version": APP_VERSION,
        "port": int(os.environ.get("SERVICE_PORT") or os.environ.get("PORT") or 8090),
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(APP_STARTED_AT)),
        "uptime": int(max(0, time.time() - APP_STARTED_AT)),
        "python": sys.version.split()[0],
        "pid": os.getpid(),
        "db_size": DB_PATH.stat().st_size if DB_PATH.exists() else 0,
        "data": _dir_stats(DATA_DIR),
        "tts_cache": _dir_stats(TTS_DIR),
        "backup_dir": _dir_stats(BACKUP_DIR),
        "counts": counts,
        "disk": disk_info,
        "log_path": used_log,
        "log_tail": log_text,
        "errors": err_lines[-8:],
    }


@app.get("/api/admin/backup")
def admin_backup(x_admin_token: str = Header(default="")):
    """导出数据包：数据库 + 上传的封面/图片，zip 下载。"""
    require_admin(x_admin_token, "owner")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        if DB_PATH.exists():
            z.write(DB_PATH, "app.db")
        for f in UPLOAD_DIR.glob("*"):
            if f.is_file():
                z.write(f, "uploads/" + f.name)
        z.writestr("VERSION", APP_VERSION)
    buf.seek(0)
    name = "novelsite-backup-%s.zip" % time.strftime("%Y%m%d-%H%M")
    return StreamingResponse(buf, media_type="application/zip",
                             headers={"Content-Disposition": "attachment; filename=%s" % name})


@app.post("/api/admin/restore")
async def admin_restore(file: UploadFile = File(...), x_admin_token: str = Header(default="")):
    """上传备份包恢复数据库与封面。恢复前会把当前库另存一份。"""
    require_admin(x_admin_token, "owner")
    if getattr(file, "size", None) and file.size > 600 * 1024 * 1024:
        raise HTTPException(413, "备份包不能超过 600MB")
    raw = await file.read()
    if len(raw) > 600 * 1024 * 1024:
        raise HTTPException(413, "备份包不能超过 600MB")
    if len(raw) < 1000:
        raise HTTPException(400, "备份包有问题")
    if raw[:16].startswith(b"Salted__") or (file.filename or "").endswith(".enc"):
        try:
            raw = _backup_crypt(raw, admin_password(), decrypt=True)
        except Exception:
            raise HTTPException(400, "解密失败：备份不是用当前后台密码加密的")
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except Exception:
        raise HTTPException(400, "不是有效的备份 zip")
    if "app.db" not in z.namelist():
        raise HTTPException(400, "备份包里没有 app.db")
    try:
        if sum(i.file_size for i in z.infolist()) > 2 * 1024 * 1024 * 1024:
            raise HTTPException(413, "备份包解压后超过 2GB")
        if z.getinfo("app.db").file_size > 600 * 1024 * 1024:
            raise HTTPException(413, "备份数据库超过 600MB")
    except KeyError:
        raise HTTPException(400, "备份包里没有 app.db")
    global _RESTORING
    _RESTORING = True
    try:
        try: make_backup("before-restore")
        except Exception: pass
        if DB_PATH.exists():
            (DATA_DIR / ("app.db.before-restore-%s" % time.strftime("%Y%m%d%H%M%S"))).write_bytes(DB_PATH.read_bytes())
        DB_PATH.write_bytes(z.read("app.db"))
        for n in z.namelist():
            if n.startswith("uploads/") and not n.endswith("/"):
                (UPLOAD_DIR / Path(n).name).write_bytes(z.read(n))
    finally:
        _RESTORING = False
    _CACHE.clear()
    return {"ok": True, "at": now()}


@app.post("/api/admin/upload")
async def admin_upload(file: UploadFile = File(...), x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, "只允许 jpg/jpeg/png/gif/webp")
    raw = await file.read()
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(400, "图片不能超过 10MB")
    # 1.12.0 上传即压缩；1.14.0 改到线程里跑，避免大图卡住事件循环
    name = await asyncio.to_thread(_compress_upload, raw, ext)
    return {"url": f"/uploads/{name}"}


def _compress_upload(raw: bytes, ext: str) -> str:
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw)).convert("RGB")
        im.thumbnail((800, 1200))
        name = uuid.uuid4().hex + ".webp"
        im.save(UPLOAD_DIR / name, "WEBP", quality=82, method=5)
    except Exception:
        name = uuid.uuid4().hex + ext
        (UPLOAD_DIR / name).write_bytes(raw)
    return name


# ---------------- 书籍文件导入（本地上传 / 扫描文件夹） ----------------

BOOK_EXTS = (".txt", ".md", ".text", ".epub", ".pdf")
COMIC_EXTS = (".pdf",)

CATEGORY_KEYWORDS = [
    ("玄幻", ("玄幻", "异世", "斗气", "神魔", "高武", "西幻", "魔法", "领主", "巨龙", "武魂", "血脉", "斗罗", "斗破", "苍穹", "异火", "神帝", "大帝", "万古", "命名术")),
    ("都市", ("都市", "重生", "校园", "职场", "总裁", "兵王", "赘婿", "神医", "神豪", "娱乐圈", "官场", "商战", "校花", "异能", "四合院", "上门女婿", "龙王")),
    ("仙侠", ("仙侠", "修真", "修仙", "飞升", "剑仙", "剑来", "洪荒", "蜀山", "宗门", "渡劫", "灵根", "丹药", "法宝", "道侣", "元婴", "金丹", "仙尊", "仙帝", "长生")),
    ("恐怖", ("恐怖", "惊悚", "灵异", "怪谈", "凶宅", "诅咒", "怨灵", "阴森", "诡异", "克苏鲁", "规则怪谈", "鬼故事", "见鬼", "招魂", "僵尸", "冥婚", "阴间")),
    ("科幻", ("科幻", "星际", "末世", "机甲", "未来", "赛博", "诸天", "无限流", "虫族", "飞船", "基因", "人工智能", "废土", "太空", "三体", "深空", "灵境", "宇宙", "机器人", "克隆", "维度")),
    ("悬疑", ("悬疑", "盗墓", "推理", "侦探", "谜案", "诡秘", "奇闻", "谋杀", "失踪", "案件", "真相", "法医", "鬼吹灯", "摸金", "刑侦", "罪案", "密室", "凶手", "打更")),
    ("言情", ("言情", "甜宠", "豪门", "宠文", "青梅", "虐恋", "婚恋", "暗恋", "替身", "白月光", "先婚后爱", "恋综")),
    ("历史", ("历史", "三国", "大唐", "大宋", "明朝", "架空", "春秋", "秦汉", "民国", "皇帝", "丞相", "科举", "朝堂", "抗战", "庆余年", "赘婿", "宰相", "边关")),
    ("游戏", ("游戏", "网游", "电竞", "副本", "全服", "公会", "玩家", "攻略", "竞技", "职业选手", "虚拟现实", "全息", "BOSS")),
]


def _decode_text(raw):
    for enc in ("utf-8", "utf-8-sig", "gb18030", "big5", "utf-16"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "ignore")


def _fix_name(name):
    """把上传文件名里的乱码/编码还原成中文。"""
    name = (name or "").strip()
    if not name:
        return name
    m = re.match(r"=\?utf-8\?B\?(.+?)\?=", name, re.I)
    if m:
        try:
            import base64
            return base64.b64decode(m.group(1)).decode("utf-8", "ignore")
        except Exception:
            pass
    m = re.match(r"=\?utf-8\?Q\?(.+?)\?=", name, re.I)
    if m:
        try:
            return urllib.parse.unquote(m.group(1).replace("_", " "))
        except Exception:
            pass
    try:
        fixed = name.encode("latin-1").decode("utf-8")
        return fixed
    except Exception:
        return name


def _epub_text(raw):
    """读 epub：优先取 OPF 里的书名/作者，正文按章节文件顺序拼起来。"""
    title = author = ""
    parts = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names = z.namelist()
            opf = next((n for n in names if n.lower().endswith(".opf")), "")
            if opf:
                head = z.read(opf).decode("utf-8", "ignore")
                m = re.search(r"<dc:title[^>]*>(.*?)</dc:title>", head, re.S | re.I)
                if m:
                    title = html_lib.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
                m = re.search(r"<dc:creator[^>]*>(.*?)</dc:creator>", head, re.S | re.I)
                if m:
                    author = html_lib.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
            pages = [n for n in names if n.lower().endswith((".xhtml", ".html", ".htm"))]
            pages.sort()
            for n in pages:
                body = z.read(n).decode("utf-8", "ignore")
                body = re.sub(r"(?is)<(script|style).*?</\1>", "", body)
                body = re.sub(r"(?i)<(br|/p|/div|/h\d)[^>]*>", "\n", body)
                txt = html_lib.unescape(re.sub(r"(?s)<[^>]+>", "", body))
                txt = re.sub(r"\n{3,}", "\n\n", txt).strip()
                if len(txt) > 20:
                    parts.append(txt)
    except Exception:
        return title, author, ""
    return title, author, "\n\n".join(parts)


def _split_book_text(text):
    """按「第X章」切分；切不出来就整本当一章。"""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    heads = [i for i, l in enumerate(lines) if HEAD_RE.match(l) and len(l.strip()) <= 40]
    if heads:
        parts = []
        for n, start in enumerate(heads):
            end = heads[n + 1] if n + 1 < len(heads) else len(lines)
            parts.append((lines[start].strip(), "\n".join(lines[start + 1:end]).strip()))
        return parts
    body = text.strip()
    return [("第1章", body)] if body else []


def _guess_category(title, intro="", folder="", sample=""):
    """按书名/文件夹/正文开头给分类打分；信号太弱就留空，交给人工处理。"""
    title = title or ""
    folder = folder or ""
    sample = (sample or intro or "")[:3000]
    scores = {}
    for name, kws in CATEGORY_KEYWORDS:
        score = 0
        for kw in kws:
            if kw and kw in title:
                score += 6
            if kw and kw in folder:
                score += 4
            if kw and kw in sample:
                score += 2
        if score:
            scores[name] = score
    if not scores:
        return ""
    best = max(scores.values())
    for name, kws in CATEGORY_KEYWORDS:
        if scores.get(name) == best:
            return name
    return ""


def _ensure_category(name):
    if not name:
        return 0
    with db() as c:
        r = c.execute("SELECT id FROM categories WHERE name=?", (name,)).fetchone()
        if r:
            return r["id"]
        nxt = c.execute("SELECT COALESCE(MAX(sort),-1)+1 FROM categories").fetchone()[0]
        cur = c.execute("INSERT INTO categories(name, sort) VALUES(?,?)", (name, nxt))
        return cur.lastrowid


_BAD_AUTHOR_TAGS = (
    "精校", "全本", "完结", "连载", "番外", "txt", "校对", "整理", "未删", "无删",
    "高清", "收藏", "典藏", "修订", "新版", "旧版", "全集", "合集", "作品", "小说",
    "文字版", "扫描版", "电子书", "epub", "pdf", "作者", "著者", "原著", "无限流",
    "系统", "重生", "穿越", "都市", "玄幻", "仙侠", "恐怖", "科幻", "悬疑", "言情",
    "历史", "游戏", "男频", "女频", "爽文", "甜文", "虐文", "上册", "下册", "中册",
)


def _author_candidate(raw):
    """从括号/书名后面的文字里判断是不是作者名，不是就返回空。"""
    s = (raw or "").strip(" -_—·:：")
    s = re.sub(r"^(?:作者|著者|原著|作\s*者)\s*[:：]\s*", "", s, flags=re.I).strip()
    s = re.sub(r"\s*(?:著|编著|原著|作品|写)\s*$", "", s, flags=re.I).strip()
    if not s or len(s) < 2 or len(s) > 24:
        return ""
    low = s.lower()
    if any(tag in low for tag in _BAD_AUTHOR_TAGS):
        return ""
    if re.search(r"[0-9０-９，,。；;、/\\|《》<>（）()【】\[\]]", s):
        return ""
    if re.search(r"(章|节|集|部|卷|册|话|期|版|篇|季|回|折)$", s):
        return ""
    return s


def _author_from_bracket(raw):
    m = re.match(r"^[（(【\[]\s*(.+?)\s*[）)】\]]$", (raw or "").strip())
    return _author_candidate(m.group(1)) if m else ""


def _clean_book_name(filename):
    """从文件名猜书名和作者：支持《书名》作者、书名 - 作者、书名（作者）。"""
    stem = Path(filename).stem.strip()
    # 去掉常见的版本/格式括号标签，但不要动作者括号
    tag_re = re.compile(r"[【\[（(](?:精校版?|全本|完结版?|连载|TXT|txt|番外|校对版?|整理|未删减版?|无删减版?|高清|收藏版|典藏版|电子版|文字版)[】\]）)]", re.I)
    range_re = re.compile(r"[【\[（(]\s*[0-9０-９]+(?:\s*[-~至—]\s*[0-9０-９]+)?\s*[章节集卷部册回]?\s*[】\]）)]")
    for _ in range(3):
        new = tag_re.sub("", stem).strip()
        new = range_re.sub("", new).strip()
        if new == stem:
            break
        stem = new
    stem = re.sub(r"[\s._-]*(?:TXT|txt|全本|精校版|完结版|校对版|未删减版|无删减版)\s*$", "", stem).strip()

    m = re.match(r"^《(.+?)》\s*(.*)$", stem)
    if m:
        title = m.group(1).strip()
        rest = m.group(2).strip(" -_—")
        author = _author_candidate(rest) or _author_from_bracket(rest)
        if author:
            return title, author
        return title, ""

    m = re.match(r"^(.+?)\s*[（(【\[]\s*([^（）()【】\[\]]{1,30})\s*[）)】\]]\s*$", stem)
    if m:
        title = m.group(1).strip(" -_—")
        author = _author_candidate(m.group(2))
        if author:
            return title, author

    m = re.match(r"^(.+?)\s*(?:作者|著者|原著)\s*[:：]\s*([^\s]{1,24})\s*$", stem, re.I)
    if m:
        title = m.group(1).strip(" -_—")
        author = _author_candidate(m.group(2))
        if author:
            return title, author

    for sep in (" - ", " — "):
        if sep in stem:
            a, b = stem.split(sep, 1)
            a, b = a.strip(), b.strip()
            if a and b and len(a) <= 20:
                author = _author_candidate(b)
                if author:
                    return a, author
    return stem, ""


def _content_hash(text):
    """正文指纹：忽略空白差异，用来识别改名/重复文件。"""
    norm = re.sub(r"\s+", "", text or "")
    if not norm:
        return ""
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()


def _dup_by_hash(c, h, exclude_id=0):
    if not h:
        return None
    return c.execute("SELECT id,title FROM books WHERE content_hash=? AND id<>? LIMIT 1",
                     (h, int(exclude_id or 0))).fetchone()


def _import_one_impl(title, author, text, folder="", overwrite=False):
    """建一本书并写章节，返回摘要；重名/同正文默认跳过，overwrite=True 时整本替换。"""
    title = (title or "").strip()
    if not title:
        return {"ok": False, "reason": "书名为空"}
    h = _content_hash(text)
    old_id = 0
    with db() as c:
        r = c.execute("SELECT id FROM books WHERE title=?", (title,)).fetchone()
        if r:
            if not overwrite:
                return {"ok": False, "dup": True, "id": r["id"], "reason": "书库里已有《%s》" % title}
            old_id = r["id"]
        d = _dup_by_hash(c, h, old_id)
        if d:
            return {"ok": False, "dup": True, "id": d["id"], "reason": "书库里已有同内容《%s》" % d["title"]}
        if old_id:
            c.execute("DELETE FROM chapters WHERE book_id=?", (old_id,))
            c.execute("DELETE FROM comments WHERE book_id=?", (old_id,))
            c.execute("DELETE FROM books WHERE id=?", (old_id,))
    parts = _split_book_text(text)
    if not parts:
        return {"ok": False, "reason": "正文为空"}
    cat_id = _ensure_category(_guess_category(title, "", folder, text))
    cover = local_cover(title, author)
    with db() as c:
        cur = c.execute("INSERT INTO books(title,author,category_id,cover,intro,status,created_at,updated_at,content_hash) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (title, author or "", cat_id, cover, "", "连载", now(), now(), h))
        bid = cur.lastrowid
        for i, (ct, cc) in enumerate(parts, start=1):
            c.execute("INSERT INTO chapters(book_id,idx,title,content,created_at) VALUES(?,?,?,?,?)",
                      (bid, i, ct, cc, now()))
    return {"ok": True, "id": bid, "title": title, "chapters": len(parts),
            "cover": cover, "category": _guess_category(title, "", folder, text) or "未分类"}


LIBRARY_JOBS = {}
LIBRARY_ACTIVE_JOB = ""
LIBRARY_AUTO_THREAD = None
LIBRARY_AUTO_SIG = None


IMPORT_LOCK = threading.Lock()


def _import_one(title, author, text, folder="", overwrite=False):
    # 多个上传任务/扫描任务可能同时跑，串行化「查重 + 写库」避免同名/同内容双插
    with IMPORT_LOCK:
        return _import_one_impl(title, author, text, folder, overwrite)


def _library_kind(kind: str = "") -> str:
    return "book"


def _library_dir(kind: str = "book") -> str:
    d = settings_dict()
    return (d.get("library_book_dir") or d.get("library_dir") or LIBRARY_DEFAULT_DIR).strip()


def _library_config() -> dict:
    d = settings_dict()
    book = _library_dir("book")
    return {
        "book_dir": book,
        "dir": book,
        "recursive": (d.get("library_recursive") or "1") == "1",
        "incremental": (d.get("library_incremental") or "1") == "1",
        "auto": (d.get("library_auto") or "1") == "1",
        "last_scan_at": d.get("library_last_scan_at") or "",
    }


def _library_decode(raw: bytes):
    for enc in ("utf-8", "utf-8-sig", "gb18030", "big5", "utf-16"):
        try:
            return raw.decode(enc), enc
        except Exception:
            continue
    return raw.decode("utf-8", "ignore"), "utf-8"


COMIC_CACHE = DATA_DIR / "comic_cache"


def cleanup_comic_legacy():
    """漫画功能已取消：清掉旧漫画书索引、旧漫画扫描记录和缓存，不改用户原文件。"""
    try:
        with db() as c:
            ids = [r["id"] for r in c.execute("SELECT id FROM books WHERE COALESCE(kind,'text')='comic'").fetchall()]
            if ids:
                qmarks = ",".join("?" * len(ids))
                c.execute("DELETE FROM chapters WHERE book_id IN (%s)" % qmarks, ids)
                c.execute("DELETE FROM comments WHERE book_id IN (%s)" % qmarks, ids)
                c.execute("DELETE FROM library_files WHERE book_id IN (%s)" % qmarks, ids)
                c.execute("DELETE FROM books WHERE id IN (%s)" % qmarks, ids)
            c.execute("DELETE FROM settings WHERE key='library_comic_dir'")
            c.commit()
        shutil.rmtree(COMIC_CACHE, ignore_errors=True)
        shutil.rmtree(COMIC_UPLOAD_DIR, ignore_errors=True)
        _CACHE.clear()
    except Exception:
        pass


def _pdf_page_count(path: str) -> int:
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(path))
    try:
        return len(doc)
    finally:
        doc.close()


def _pdf_extract_text(path: str) -> str:
    """提取文字版 PDF 的文字层；扫描版/图片版 PDF 会返回空。"""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(path))
    parts = []
    try:
        for i in range(len(doc)):
            page = doc[i]
            try:
                tp = page.get_textpage()
                try:
                    txt = tp.get_text_range() or ""
                finally:
                    tp.close()
                if txt.strip():
                    parts.append(txt.strip())
            finally:
                page.close()
    finally:
        doc.close()
    return "\n\n".join(parts)


def _pdf_render_to(path: str, page_no: int, out: Path, width_px: int = 1400) -> Path:
    """把 PDF 的一页渲染成 JPEG；page_no 从 1 开始。"""
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size > 0:
        return out
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(path))
    try:
        page = doc[page_no - 1]
        try:
            w = float(page.get_width()) or 1.0
            bitmap = page.render(scale=max(0.2, width_px / w))
            im = bitmap.to_pil().convert("RGB")
            im.save(out, "JPEG", quality=82, optimize=True)
        finally:
            page.close()
    finally:
        doc.close()
    return out


def _pdf_cover(path: str) -> str:
    """用第一页做封面，存到 uploads。"""
    try:
        out = UPLOAD_DIR / ("comic_cover_" + hashlib.md5((str(path) + "|" + str(Path(path).stat().st_mtime)).encode("utf-8")).hexdigest() + ".jpg")
        _pdf_render_to(path, 1, out, width_px=420)
        return "/uploads/" + out.name
    except Exception:
        return ""


def _library_import_pdf(p: Path, rel: str, folder: str, incremental: bool, row, display_name: str = "") -> dict:
    """PDF 漫画：只登记文件、页数和封面，正文由前端逐页按需渲染。"""
    title, author = _clean_book_name(display_name or p.name)
    title = (title or p.stem).strip()
    pages = _pdf_page_count(str(p))
    if pages < 1:
        raise ValueError("PDF 没有页面")
    cat_id = _ensure_category(_guess_category(title, "", folder, text))
    pdf_cover = _pdf_cover(str(p))
    old_id = int(row["book_id"] or 0) if row else 0
    with db() as c:
        old_book = c.execute("SELECT cover FROM books WHERE id=?", (old_id,)).fetchone() if old_id else None
        cover = (old_book["cover"] if old_book and old_book["cover"] else "") or pdf_cover
        d = _dup_by_hash(c, h, old_id)
        if d:
            return {"ok": False, "dup": True, "book_id": d["id"], "file": p.name,
                    "reason": "书库里已有同内容《%s》" % d["title"]}
        if old_id and c.execute("SELECT 1 FROM books WHERE id=?", (old_id,)).fetchone():
            c.execute("DELETE FROM chapters WHERE book_id=?", (old_id,))
            c.execute("DELETE FROM comments WHERE book_id=?", (old_id,))
            c.execute(
                "UPDATE books SET title=?,author=?,category_id=?,cover=?,intro=?,status=?,tags=?,public=1,review_status='approved',"
                "kind='comic',file_path=?,page_count=?,updated_at=? WHERE id=?",
                (title, author or "", cat_id, cover, "", "连载", "漫画", str(p), pages, now(), old_id),
            )
            bid = old_id
            shutil.rmtree(COMIC_CACHE / str(bid), ignore_errors=True)
        else:
            cur = c.execute(
                "INSERT INTO books(title,author,category_id,cover,intro,status,tags,public,review_status,kind,file_path,page_count,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (title, author or "", cat_id, cover, "", "连载", "漫画", 1, "approved", "comic", str(p), pages, now(), now()),
            )
            bid = cur.lastrowid
        c.execute(
            "INSERT INTO library_files(path,book_id,mtime,size,encoding,status,error,added_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(path) DO UPDATE SET book_id=excluded.book_id,mtime=excluded.mtime,size=excluded.size,"
            "encoding=excluded.encoding,status=excluded.status,error=excluded.error,updated_at=excluded.updated_at",
            (rel, bid, float(p.stat().st_mtime), int(p.stat().st_size), "pdf", "ok", "", now(), now()),
        )
    _CACHE.clear()
    return {"ok": True, "book_id": bid, "file": p.name, "title": title,
            "chapters": 0, "pages": pages, "updated": bool(old_id), "skipped": False}


def _library_import_pdf_text(p: Path, rel: str, folder: str, incremental: bool, row, display_name: str = "") -> dict:
    """书城目录里的文字版 PDF：提取文字层后按 TXT 一样分章入库。"""
    title, author = _clean_book_name(display_name or p.name)
    title = (title or p.stem).strip()
    text = _pdf_extract_text(str(p))
    if len(re.sub(r"\s+", "", text)) < 20:
        raise ValueError("这个 PDF 没有文字层（可能是扫描版/图片版），请放到漫画目录")
    h = _content_hash(text)
    parts = _split_book_text(text)
    if not parts:
        raise ValueError("PDF 没有可提取的正文")
    cat_id = _ensure_category(_guess_category(title, "", folder, text))
    cover = _pdf_cover(str(p))
    old_id = int(row["book_id"] or 0) if row else 0
    with db() as c:
        d = _dup_by_hash(c, h, old_id)
        if d:
            return {"ok": False, "dup": True, "book_id": d["id"], "file": p.name,
                    "reason": "书库里已有同内容《%s》" % d["title"]}
        if old_id and c.execute("SELECT 1 FROM books WHERE id=?", (old_id,)).fetchone():
            c.execute("DELETE FROM chapters WHERE book_id=?", (old_id,))
            c.execute("DELETE FROM comments WHERE book_id=?", (old_id,))
            c.execute(
                "UPDATE books SET title=?,author=?,category_id=?,cover=?,intro=?,status=?,tags=?,public=1,review_status='approved',"
                "kind='text',file_path=?,page_count=0,content_hash=?,updated_at=? WHERE id=?",
                (title, author or "", cat_id, cover, "", "连载", "本地", rel, h, now(), old_id),
            )
            bid = old_id
        else:
            cur = c.execute(
                "INSERT INTO books(title,author,category_id,cover,intro,status,tags,public,review_status,kind,file_path,page_count,created_at,updated_at,content_hash) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (title, author or "", cat_id, cover, "", "连载", "本地", 1, "approved", "text", rel, 0, now(), now(), h),
            )
            bid = cur.lastrowid
        for i, (ct, cc) in enumerate(parts, start=1):
            c.execute("INSERT INTO chapters(book_id,idx,title,content,created_at) VALUES(?,?,?,?,?)",
                      (bid, i, ct, cc, now()))
        c.execute(
            "INSERT INTO library_files(path,book_id,mtime,size,encoding,status,error,added_at,updated_at,content_hash) "
            "VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(path) DO UPDATE SET book_id=excluded.book_id,mtime=excluded.mtime,size=excluded.size,"
            "encoding=excluded.encoding,status=excluded.status,error=excluded.error,updated_at=excluded.updated_at,"
            "content_hash=excluded.content_hash",
            (rel, bid, float(p.stat().st_mtime), int(p.stat().st_size), "pdf-text", "ok", "", now(), now(), h),
        )
    _CACHE.clear()
    return {"ok": True, "book_id": bid, "file": p.name, "title": title,
            "chapters": len(parts), "updated": bool(old_id), "skipped": False}


def _library_delete_book(c, book_id: int):
    c.execute("DELETE FROM chapters WHERE book_id=?", (book_id,))
    c.execute("DELETE FROM comments WHERE book_id=?", (book_id,))
    c.execute("DELETE FROM books WHERE id=?", (book_id,))


def _library_import_file_impl(path: str, folder: str = "", incremental: bool = True, kind: str = "book") -> dict:
    """导入单个本地文件；同一路径文件没变时跳过，变了就替换它自己的旧书。"""
    kind = _library_kind(kind)
    p = Path(path)
    st = p.stat()
    mtime = float(st.st_mtime)
    size = int(st.st_size)
    rel = str(p)
    with db() as c:
        row = c.execute("SELECT * FROM library_files WHERE path=?", (rel,)).fetchone()
        old_id = int(row["book_id"] or 0) if row else 0
        if old_id and not c.execute("SELECT 1 FROM books WHERE id=?", (old_id,)).fetchone():
            old_id = 0
        if row and (row["status"] or "") == "ignored":
            return {"ok": True, "skipped": True, "book_id": 0, "file": p.name,
                    "title": "", "chapters": 0, "reason": "已手动删除，跳过"}
    if incremental and row and old_id and abs(float(row["mtime"] or 0) - mtime) < 1.5:
        return {"ok": True, "skipped": True, "book_id": old_id, "file": p.name,
                "title": "", "chapters": 0, "reason": "文件未变化"}
    ext = p.suffix.lower()
    if kind == "comic" and ext not in COMIC_EXTS:
        raise ValueError("漫画目录只支持 PDF 文件")
    if ext == ".pdf":
        if kind == "comic":
            return _library_import_pdf(p, rel, folder, incremental, row)
        return _library_import_pdf_text(p, rel, folder, incremental, row)
    raw = p.read_bytes()
    if ext == ".epub":
        title, author, text = _epub_text(raw)
        enc = "epub"
        if not title:
            title, author = _clean_book_name(p.name)
    else:
        text, enc = _library_decode(raw)
        title, author = _clean_book_name(p.name)
    title = (title or p.stem).strip()
    h = _content_hash(text)
    parts = _split_book_text(text)
    if not parts:
        raise ValueError("正文为空")
    cat_id = _ensure_category(_guess_category(title, "", folder, text))
    with db() as c:
        old_book = c.execute("SELECT cover FROM books WHERE id=?", (old_id,)).fetchone() if old_id else None
        cover = (old_book["cover"] if old_book and old_book["cover"] else "") or local_cover(title, author)
        d = _dup_by_hash(c, h, old_id)
        if d:
            return {"ok": False, "dup": True, "book_id": d["id"], "file": p.name,
                    "reason": "书库里已有同内容《%s》" % d["title"]}
        if old_id:
            # 更新时保留原书 id，书架/阅读进度/评论链接不会断
            c.execute("DELETE FROM chapters WHERE book_id=?", (old_id,))
            c.execute("DELETE FROM comments WHERE book_id=?", (old_id,))
            c.execute(
                "UPDATE books SET title=?,author=?,category_id=?,cover=?,intro=?,status=?,tags=?,public=1,review_status='approved',"
                "kind='text',file_path=?,page_count=0,content_hash=?,updated_at=? WHERE id=?",
                (title, author or "", cat_id, cover, "", "连载", "本地", rel, h, now(), old_id),
            )
            bid = old_id
        else:
            cur = c.execute(
                "INSERT INTO books(title,author,category_id,cover,intro,status,tags,public,review_status,kind,file_path,page_count,created_at,updated_at,content_hash) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (title, author or "", cat_id, cover, "", "连载", "本地", 1, "approved", "text", rel, 0, now(), now(), h),
            )
            bid = cur.lastrowid
        for i, (ct, cc) in enumerate(parts, start=1):
            c.execute("INSERT INTO chapters(book_id,idx,title,content,created_at) VALUES(?,?,?,?,?)",
                      (bid, i, ct, cc, now()))
        c.execute(
            "INSERT INTO library_files(path,book_id,mtime,size,encoding,status,error,added_at,updated_at,content_hash) "
            "VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(path) DO UPDATE SET book_id=excluded.book_id,mtime=excluded.mtime,size=excluded.size,"
            "encoding=excluded.encoding,status=excluded.status,error=excluded.error,updated_at=excluded.updated_at,"
            "content_hash=excluded.content_hash",
            (rel, bid, mtime, size, enc, "ok", "", now(), now(), h),
        )
    _CACHE.clear()
    return {"ok": True, "book_id": bid, "file": p.name, "title": title,
            "chapters": len(parts), "updated": bool(old_id), "skipped": False}


def _library_import_file(path: str, folder: str = "", incremental: bool = True, kind: str = "book") -> dict:
    with IMPORT_LOCK:
        return _library_import_file_impl(path, folder, incremental, kind)


def _library_scan_worker(job_id: str, root: str, recursive: bool, incremental: bool, kind: str = "book"):
    job = LIBRARY_JOBS[job_id]
    kind = _library_kind(kind)
    exts = COMIC_EXTS if kind == "comic" else BOOK_EXTS
    files = []
    try:
        if recursive:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "@eaDir"]
                for fn in sorted(filenames):
                    if Path(fn).suffix.lower() in exts:
                        files.append((os.path.join(dirpath, fn), os.path.basename(dirpath) if dirpath != root else ""))
        else:
            for fn in sorted(os.listdir(root)):
                fp = os.path.join(root, fn)
                if os.path.isfile(fp) and Path(fn).suffix.lower() in exts:
                    files.append((fp, ""))
    except Exception as e:
        job.update({"state": "failed", "error": "扫描目录失败：" + str(e), "finished_at": now()})
        return
    job["total"] = len(files)
    for path, folder in files:
        job["done"] += 1
        try:
            r = _library_import_file(path, folder, incremental=incremental, kind=kind)
            if not r.get("ok"):
                job["failed"] += 1
                if len(job["items"]) < 300:
                    job["items"].append(r)
                if len(job["failures"]) < 300:
                    job["failures"].append(r)
                continue
            if r.get("skipped") or r.get("dup"):
                job["skipped"] += 1
            elif r.get("updated"):
                job["updated"] += 1
            else:
                job["added"] += 1
            if len(job["items"]) < 300:
                job["items"].append(r)
        except Exception as e:
            job["failed"] += 1
            err = {"ok": False, "file": os.path.basename(path), "reason": str(e)[:200]}
            job["items"].append(err)
            job["failures"].append(err)
    job["state"] = "done"
    job["finished_at"] = now()
    try:
        with db() as c:
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_last_scan_at',?)", (now(),))
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('library_last_scan',?)",
                      (json.dumps({k: job[k] for k in ("kind", "total", "added", "updated", "skipped", "failed", "finished_at")}, ensure_ascii=False),))
            c.commit()
    except Exception:
        pass


IMPORT_JOBS = {}


def _library_scan_signature(root: str, recursive: bool):
    """目录快照：文件名 + 修改时间 + 大小；用来判断是否有新文件/改动。"""
    sig = []
    try:
        if recursive:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "@eaDir"]
                for fn in filenames:
                    if Path(fn).suffix.lower() not in BOOK_EXTS:
                        continue
                    fp = os.path.join(dirpath, fn)
                    try:
                        st = os.stat(fp)
                        sig.append((fp, int(st.st_mtime), int(st.st_size)))
                    except Exception:
                        pass
        else:
            for fn in os.listdir(root):
                fp = os.path.join(root, fn)
                if not os.path.isfile(fp) or Path(fn).suffix.lower() not in BOOK_EXTS:
                    continue
                try:
                    st = os.stat(fp)
                    sig.append((fp, int(st.st_mtime), int(st.st_size)))
                except Exception:
                    pass
    except Exception:
        return None
    return tuple(sorted(sig))


def _spawn_library_scan(root: str, recursive: bool, incremental: bool, source: str = "manual", kind: str = "book"):
    global LIBRARY_ACTIVE_JOB
    old = LIBRARY_JOBS.get(LIBRARY_ACTIVE_JOB)
    if old and old.get("state") == "running":
        return None
    job_id = uuid.uuid4().hex[:12]
    LIBRARY_ACTIVE_JOB = job_id
    LIBRARY_JOBS[job_id] = {"job": job_id, "state": "running", "kind": kind, "dir": root,
                            "source": source, "total": 0, "done": 0, "added": 0, "updated": 0,
                            "skipped": 0, "failed": 0, "items": [], "failures": [],
                            "started_at": now(), "finished_at": ""}
    threading.Thread(target=_library_scan_worker,
                     args=(job_id, root, bool(recursive), bool(incremental), kind), daemon=True).start()
    return job_id


def _library_auto_loop():
    """后台轮询授权目录：有新增/改动就自动扫描入库。"""
    global LIBRARY_AUTO_SIG
    while True:
        try:
            cfg = _library_config()
            root = cfg.get("book_dir") or ""
            if cfg.get("auto") and root and os.path.isdir(root):
                sig = _library_scan_signature(root, bool(cfg.get("recursive")))
                if sig and sig != LIBRARY_AUTO_SIG:
                    jid = _spawn_library_scan(root, bool(cfg.get("recursive")), bool(cfg.get("incremental")), "auto")
                    if jid:
                        LIBRARY_AUTO_SIG = sig
            else:
                LIBRARY_AUTO_SIG = None
        except Exception as e:
            print("自动扫描异常：", e)
        time.sleep(20)


def start_library_auto_thread():
    global LIBRARY_AUTO_THREAD
    if LIBRARY_AUTO_THREAD and LIBRARY_AUTO_THREAD.is_alive():
        return
    LIBRARY_AUTO_THREAD = threading.Thread(target=_library_auto_loop, daemon=True)
    LIBRARY_AUTO_THREAD.start()


def _import_worker(job_id, files, overwrite):
    job = IMPORT_JOBS[job_id]
    for item in files:
        vals = list(item) + ["", "", "book", 0]
        name, raw, path, kind, nbytes = vals[:5]
        nbytes = int(nbytes or 0)
        kind = _library_kind(kind)
        try:
            ext = Path(name).suffix.lower()
            if ext == ".pdf" and path:
                if kind == "comic":
                    r = _library_import_pdf(Path(path), str(path), "", False, None, name)
                else:
                    r = _library_import_pdf_text(Path(path), str(path), "", False, None, name)
            elif ext == ".epub":
                t, a, text = _epub_text(raw)
                if not t:
                    t, a = _clean_book_name(name)
                r = _import_one(t, a, text, overwrite=bool(overwrite))
            else:
                text = _decode_text(raw)
                t, a = _clean_book_name(name)
                r = _import_one(t, a, text, overwrite=bool(overwrite))
            r["file"] = name
        except Exception as e:
            r = {"ok": False, "file": name, "reason": "解析失败：" + str(e)}
        job["items"].append(r)
        job["done"] += 1
        job["bytes_done"] = int(job.get("bytes_done") or 0) + nbytes
        if r.get("ok"):
            job["added"] += 1
    job["state"] = "done"
    _CACHE.clear()


@app.post("/api/admin/import/upload")
async def admin_import_upload(files: list[UploadFile] = File(...), overwrite: int = 0,
                              kind: str = Form("book"), x_admin_token: str = Header(default="")):
    """上传 txt / epub / pdf：大文件丢后台线程解析，前端拿 job id 轮询，不再卡住请求。
    kind=book 进书城（文字版 PDF 提取文字分章）；漫画功能已取消。"""
    require_admin(x_admin_token)
    kind = _library_kind(kind)
    if kind == "comic":
        raise HTTPException(400, "漫画功能已取消，只支持导入书城")
    payload = []
    total_bytes = 0
    for f in files:
        name = _fix_name(f.filename or "未命名.txt")
        ext = Path(name).suffix.lower()
        if ext not in (".txt", ".md", ".text", ".epub", ".pdf"):
            continue
        max_one = 300 * 1024 * 1024 if ext == ".pdf" else 100 * 1024 * 1024
        if getattr(f, "size", None) and f.size > max_one:
            raise HTTPException(413, "单个文件太大：" + name)
        raw = await f.read()
        if len(raw) > max_one:
            raise HTTPException(413, "单个文件太大：" + name)
        total_bytes += len(raw)
        if total_bytes > 800 * 1024 * 1024:
            raise HTTPException(413, "一次上传总大小不能超过 800MB")
        if not raw:
            continue
        if ext == ".pdf":
            dst = COMIC_UPLOAD_DIR / (uuid.uuid4().hex + ".pdf")
            dst.write_bytes(raw)
            payload.append((name, b"", str(dst), kind, len(raw)))
        else:
            payload.append((name, raw, "", kind, len(raw)))
    if not payload:
        return {"job": "", "total": 0, "added": 0, "items": [{"ok": False, "reason": "文件为空"}]}
    job_id = uuid.uuid4().hex[:12]
    IMPORT_JOBS[job_id] = {"job": job_id, "state": "running", "total": len(payload),
                           "done": 0, "added": 0, "bytes_total": total_bytes, "bytes_done": 0,
                           "items": []}
    threading.Thread(target=_import_worker, args=(job_id, payload, overwrite), daemon=True).start()
    return {"job": job_id, "state": "running", "total": len(payload)}


class ScanIn(BaseModel):
    dir: str = ""
    recursive: bool = True
    limit: int = 300


@app.post("/api/admin/import/scan")
def admin_import_scan(body: ScanIn, overwrite: int = 0, x_admin_token: str = Header(default="")):
    """扫描 NAS 上已授权的书籍文件夹，自动导入里面的 txt / epub。"""
    require_admin(x_admin_token, "owner")
    root = (body.dir or "").strip()
    if not root:
        raise HTTPException(400, "请填写文件夹路径")
    if not os.path.isdir(root):
        raise HTTPException(400, "路径不存在或应用没有访问权限：" + root)
    limit = max(1, min(body.limit or 300, 2000))
    files = []
    if body.recursive:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "@eaDir"]
            for fn in sorted(filenames):
                if Path(fn).suffix.lower() in BOOK_EXTS:
                    files.append((os.path.join(dirpath, fn), os.path.basename(dirpath) if dirpath != root else ""))
    else:
        for fn in sorted(os.listdir(root)):
            p = os.path.join(root, fn)
            if os.path.isfile(p) and Path(fn).suffix.lower() in BOOK_EXTS:
                files.append((p, ""))
    items = []
    for path, folder in files[:limit]:
        ext = Path(path).suffix.lower()
        if ext == ".pdf":
            try:
                with db() as c:
                    row = c.execute("SELECT * FROM library_files WHERE path=?", (path,)).fetchone()
                r = _library_import_pdf(Path(path), path, folder, False, row)
            except Exception as e:
                r = {"ok": False, "file": os.path.basename(path), "reason": "PDF 导入失败：" + str(e)}
            r["file"] = os.path.basename(path)
            items.append(r)
            continue
        try:
            raw = Path(path).read_bytes()
        except Exception as e:
            items.append({"ok": False, "file": os.path.basename(path), "reason": "读取失败：" + str(e)})
            continue
        if ext == ".epub":
            t, a, text = _epub_text(raw)
            if not t:
                t, a = _clean_book_name(path)
        else:
            text = _decode_text(raw)
            t, a = _clean_book_name(path)
        r = _import_one(t, a, text, folder, overwrite=bool(overwrite))
        r["file"] = os.path.basename(path)
        items.append(r)
    return {"scanned": len(files), "processed": len(items),
            "added": len([i for i in items if i.get("ok")]), "items": items}


@app.get("/api/admin/import/dirs")
def admin_import_dirs(x_admin_token: str = Header(default="")):
    """给后台一个可选文件夹列表（存储空间根目录 + 一级子文件夹）。"""
    require_admin(x_admin_token, "owner")
    out = []
    for root in ("/vol1", "/vol2", "/vol3", str(DATA_DIR)):
        if not os.path.isdir(root):
            continue
        out.append({"path": root, "name": os.path.basename(root) or root})
        try:
            for d in sorted(os.listdir(root))[:80]:
                p = os.path.join(root, d)
                if os.path.isdir(p) and not d.startswith(".") and not d.startswith("@") and not d.startswith("."):
                    out.append({"path": p, "name": d})
        except Exception:
            pass
    return {"items": out}


# ---------------- 用户账号 + 私有书库 ----------------

class RegIn(BaseModel):
    username: str = ""
    password: str = ""
    nickname: str = ""
    email: str = ""


def _check_name(u):
    u = norm_username(u)
    if not re.fullmatch(r"[\w\u4e00-\u9fa5]{2,20}", u):
        raise HTTPException(400, "用户名 2-20 位，只能中文、字母、数字、下划线")
    return u


def _forwarded_for_ip(request):
    """兼容常见反代：Fonu/Lucky/Nginx/NPM/Caddy 都能命中其中一种。"""
    for name in ("x-forwarded-for", "x-real-ip", "cf-connecting-ip"):
        raw = (request.headers.get(name) or "").strip()
        if raw:
            return raw.split(",")[0].strip().strip('"')
    # 标准 Forwarded: for=1.2.3.4;proto=https
    m = re.search(r'(?:^|[;,\s])for\s*=\s*"?\[?([0-9a-fA-F:.]+)\]?"?', request.headers.get("forwarded") or "")
    return m.group(1) if m else ""


def client_ip(request):
    remote = (request.client.host if request.client else "") or "?"
    # 只有开启 TRUST_PROXY 且来源在可信反代列表内，才读取转发头，避免直连伪造
    if not TRUST_PROXY or not _is_trusted_proxy(remote):
        return remote
    return _forwarded_for_ip(request) or remote


@app.get("/api/user/check_name")
def user_check_name(u: str = ""):
    """注册前实时检查用户名是否可用；不暴露密码等信息。"""
    try:
        n = _check_name(u)
    except HTTPException as e:
        return {"ok": True, "available": False, "reason": str(e.detail)}
    with db() as c:
        exists = c.execute("SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (n,)).fetchone()
    return {"ok": True, "available": not bool(exists),
            "reason": "" if not exists else "这个用户名已经被注册了，请换一个"}


def _do_register(body: RegIn, request: Request, role: str):
    u = _check_name(body.username)
    p = (body.password or "").strip()
    if len(p) < 8:
        raise HTTPException(400, "密码至少 8 位")
    nick = ((body.nickname or u).strip() or u)[:20]
    email = check_email(getattr(body, "email", ""))
    ip = client_ip(request)[:40]
    with db() as c:
        # 同一 IP 每小时最多 3 个、每天最多 6 个账号，防止批量注册灌评论
        hour = [r[0] for r in c.execute("SELECT ts FROM reg_log WHERE ip=? AND ts>?", (ip, time.time() - 3600))]
        day = [r[0] for r in c.execute("SELECT ts FROM reg_log WHERE ip=? AND ts>?", (ip, time.time() - 86400))]
        if len(hour) >= 3:
            raise HTTPException(429, "注册太频繁，请 1 小时后再试")
        if len(day) >= 6:
            raise HTTPException(429, "今天注册次数已用完，明天再试")
        c.execute("INSERT INTO reg_log(ip, ts) VALUES(?,?)", (ip, time.time()))
        if c.execute("SELECT 1 FROM users WHERE username=? COLLATE NOCASE", (u,)).fetchone():
            raise HTTPException(400, "用户名已被注册")
        if email and c.execute("SELECT 1 FROM users WHERE lower(email)=?", (email,)).fetchone():
            raise HTTPException(400, "这个邮箱已绑定其他账号")
        cur = c.execute("INSERT INTO users(username,pwd,nickname,email,created_at,last_login,last_ip,enabled,public,token_ver,role) "
                        "VALUES(?,?,?,?,?,?,?,1,0,1,?)", (u, hash_pwd(u, p), nick, email, now(), now(), ip[:64], role))
        uid = cur.lastrowid
    return {"ok": True, "token": user_token(uid),
            "user": {"id": uid, "username": u, "nickname": nick, "email": email, "public": 0, "role": role}}


@app.post("/api/user/register")
def user_register(body: RegIn, request: Request):
    """读者注册：只能看书、评论，不能上传书籍。"""
    if (settings_dict().get("user_reg") or "1") != "1":
        raise HTTPException(403, "站长已关闭注册")
    return _do_register(body, request, "reader")


@app.post("/api/user/author/register")
def author_register(body: RegIn, request: Request):
    """作者注册：单独入口，登录后多一个书籍/章节上传模块。"""
    cfg = settings_dict()
    if (cfg.get("user_reg") or "1") != "1" or (cfg.get("author_reg") or "1") != "1":
        raise HTTPException(403, "站长已关闭作者注册")
    return _do_register(body, request, "author")


@app.post("/api/user/login")
def user_login(body: RegIn, request: Request):
    u = norm_username(body.username)
    p = (body.password or "").strip()
    ip = client_ip(request) or (request.client.host if request.client else "?") or "?"
    key = "user:%s|%s" % (u[:40], ip)
    with db() as c:
        n = c.execute("SELECT COUNT(*) FROM login_fail WHERE ip=? AND ts>?", (key, time.time() - 600)).fetchone()[0]
        if n >= 5:
            raise HTTPException(429, "密码错误次数过多，请 10 分钟后再试")
        r = c.execute("SELECT * FROM users WHERE username=? COLLATE NOCASE", (u,)).fetchone()
        if not r or not hmac.compare_digest(r["pwd"], hash_pwd(r["username"], p)):
            c.execute("INSERT INTO login_fail(ip, ts) VALUES(?,?)", (key, time.time()))
            c.execute("DELETE FROM login_fail WHERE ts<?", (time.time() - 86400 * 7,))
            c.commit()
            raise HTTPException(401, "用户名或密码不对")
        if not r["enabled"]:
            raise HTTPException(403, "账号已被停用")
        c.execute("DELETE FROM login_fail WHERE ip=?", (key,))
        c.execute("UPDATE users SET last_login=?, last_ip=? WHERE id=?", (now(), ip[:64], r["id"]))
    return {"ok": True, "token": user_token(r["id"], ver=int(r["token_ver"] or 1)),
            "user": {"id": r["id"], "username": r["username"], "nickname": r["nickname"],
                     "email": r["email"] if "email" in r.keys() else "",
                     "public": r["public"], "role": (r["role"] or "reader")}}


@app.get("/api/user/me")
def user_me(x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u:
        raise HTTPException(401, "未登录")
    with db() as c:
        nb = c.execute("SELECT COUNT(*) FROM books WHERE owner_id=?", (u["id"],)).fetchone()[0]
        nc = c.execute("SELECT COUNT(*) FROM comments WHERE user_id=?", (u["id"],)).fetchone()[0]
    return {"user": {"id": u["id"], "username": u["username"], "nickname": u["nickname"],
                     "email": u.get("email") or "",
                     "public": u["public"], "role": (u.get("role") or "reader")}, "books": nb, "comments": nc}


class UserPwdIn(BaseModel):
    old: str = ""
    new: str = ""


@app.post("/api/user/pwd")
def user_pwd(body: UserPwdIn, x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u:
        raise HTTPException(401, "未登录")
    if not hmac.compare_digest(u["pwd"], hash_pwd(u["username"], body.old or "")):
        raise HTTPException(401, "原密码不对")
    if len((body.new or "").strip()) < 8:
        raise HTTPException(400, "新密码至少 8 位")
    with db() as c:
        c.execute("UPDATE users SET pwd=?, token_ver=COALESCE(token_ver,1)+1 WHERE id=?",
                  (hash_pwd(u["username"], body.new.strip()), u["id"]))
    return {"ok": True, "token": user_token(u["id"])}


class EmailBindIn(BaseModel):
    email: str = ""


@app.post("/api/user/email")
def user_email_bind(body: EmailBindIn, x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u:
        raise HTTPException(401, "未登录")
    email = check_email(body.email)
    if not email:
        raise HTTPException(400, "请输入邮箱")
    with db() as c:
        if c.execute("SELECT 1 FROM users WHERE lower(email)=? AND id<>?", (email, u["id"])).fetchone():
            raise HTTPException(400, "这个邮箱已绑定其他账号")
        c.execute("UPDATE users SET email=? WHERE id=?", (email, u["id"]))
    return {"ok": True, "email": email}


class ForgotIn(BaseModel):
    email: str = ""


@app.post("/api/user/forgot")
def user_forgot(body: ForgotIn, request: Request):
    """发一次性重置链接。无论邮箱是否存在都返回同样的结果，避免被枚举。"""
    email = check_email(body.email)
    if not email:
        raise HTTPException(400, "请输入邮箱")
    cfg = smtp_config()
    if not cfg["enabled"] or not cfg["host"] or not cfg["from"]:
        raise HTTPException(503, "站长还没配置邮件服务，请联系站长重置密码")
    ip = client_ip(request) or (request.client.host if request.client else "?") or "?"
    t = time.time()
    with db() as c:
        n_email = c.execute("SELECT COUNT(*) FROM pwd_reset_log WHERE email=? AND ts>?", (email, t - 3600)).fetchone()[0]
        n_ip = c.execute("SELECT COUNT(*) FROM pwd_reset_log WHERE ip=? AND ts>?", (ip, t - 3600)).fetchone()[0]
        if n_email >= 3 or n_ip >= 8:
            raise HTTPException(429, "请求太频繁，请 1 小时后再试")
        c.execute("INSERT INTO pwd_reset_log(email,ip,ts) VALUES(?,?,?)", (email, ip[:64], t))
        c.execute("DELETE FROM pwd_reset_log WHERE ts<?", (t - 86400 * 7,))
        u = c.execute("SELECT * FROM users WHERE lower(email)=? AND enabled=1", (email,)).fetchone()
        if not u:
            return {"ok": True}
        raw = secrets.token_urlsafe(32)
        h = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        c.execute("INSERT INTO pwd_reset(token_hash,uid,created_at,used,ip) VALUES(?,?,?,0,?)",
                  (h, u["id"], t, ip[:64]))
        c.execute("DELETE FROM pwd_reset WHERE created_at<?", (t - 86400 * 7,))
    link = public_base(request) + "/#/reset?token=" + urllib.parse.quote(raw, safe="")
    name = (settings_dict().get("site_name") or "星空书城")
    subject = "【%s】重置登录密码" % name
    text = ("你好，%s：\n\n有人为你的账号申请重置登录密码。\n"
            "请在 30 分钟内打开下面的链接设置新密码：\n%s\n\n"
            "如果这不是你本人操作，请忽略这封邮件，原密码仍然有效。\n\n%s"
            % (u["username"], link, name))
    html = ("<p>你好，<b>%s</b>：</p><p>有人为你的账号申请重置登录密码。</p>"
            "<p>请在 <b>30 分钟</b>内点击下面的按钮设置新密码：</p>"
            "<p><a href=\"%s\" style=\"display:inline-block;padding:11px 20px;background:#ff6b57;"
            "color:#fff;border-radius:8px;text-decoration:none\">重置登录密码</a></p>"
            "<p style=\"color:#888;font-size:13px\">按钮打不开时，复制这个链接到浏览器：<br>%s</p>"
            "<p style=\"color:#888;font-size:13px\">如果这不是你本人操作，请忽略这封邮件，原密码仍然有效。</p>"
            % (html_lib.escape(u["username"]), html_lib.escape(link), html_lib.escape(link)))
    try:
        send_site_mail(email, subject, text, html)
    except Exception as e:
        with db() as c:
            c.execute("DELETE FROM pwd_reset WHERE token_hash=?", (h,))
        print("重置邮件发送失败：", e)
        raise HTTPException(503, "邮件发送失败，请检查后台邮件配置或联系站长")
    return {"ok": True}


class ResetIn(BaseModel):
    token: str = ""
    password: str = ""


@app.post("/api/user/reset")
def user_reset(body: ResetIn):
    raw = (body.token or "").strip()
    p = (body.password or "").strip()
    if len(raw) < 16:
        raise HTTPException(400, "重置链接无效")
    if len(p) < 8:
        raise HTTPException(400, "密码至少 8 位")
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    t = time.time()
    with db() as c:
        r = c.execute("SELECT * FROM pwd_reset WHERE token_hash=?", (h,)).fetchone()
        if not r or int(r["used"] or 0) or t - float(r["created_at"] or 0) > 1800:
            raise HTTPException(400, "重置链接已失效，请重新获取")
        u = c.execute("SELECT * FROM users WHERE id=? AND enabled=1", (r["uid"],)).fetchone()
        if not u:
            raise HTTPException(400, "账号不存在或已停用")
        c.execute("UPDATE users SET pwd=?, token_ver=COALESCE(token_ver,1)+1 WHERE id=?",
                  (hash_pwd(u["username"], p), u["id"]))
        c.execute("UPDATE pwd_reset SET used=1 WHERE token_hash=?", (h,))
        c.execute("DELETE FROM pwd_reset WHERE uid=? AND token_hash<>?", (u["id"], h))
    return {"ok": True, "token": user_token(u["id"], ver=int(u["token_ver"] or 1) + 1),
            "user": {"id": u["id"], "username": u["username"], "nickname": u["nickname"],
                     "email": u["email"] if "email" in u.keys() else "",
                     "public": u["public"], "role": (u["role"] or "reader")}}


class PublicIn(BaseModel):
    on: int = 0


@app.post("/api/user/public")
def user_public_set(body: PublicIn, x_user_token: str = Header(default="")):
    """作者把自己的整间书库设为公开；书本身仍需站长审核通过。"""
    u = author_user(x_user_token)
    with db() as c:
        c.execute("UPDATE users SET public=? WHERE id=?", (1 if body.on else 0, u["id"]))
    return {"ok": True, "public": 1 if body.on else 0}


@app.get("/api/user/books")
def user_books(x_user_token: str = Header(default="")):
    u = author_user(x_user_token)
    with db() as c:
        items = rows(c, "SELECT b.*, (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count "
                        "FROM books b WHERE COALESCE(b.owner_id,0)=? ORDER BY b.id DESC", (u["id"],))
    return {"total": len(items), "items": items, "public": u["public"], "nickname": u["nickname"]}


@app.post("/api/user/books")
def user_book_create(body: BookIn, x_user_token: str = Header(default="")):
    u = author_user(x_user_token)
    title = (body.title or "").strip()
    if not title:
        raise HTTPException(400, "书名不能为空")
    with db() as c:
        cur = c.execute("INSERT INTO books(title,author,category_id,cover,intro,status,created_at,updated_at,owner_id,public,review_status) "
                        "VALUES(?,?,?,?,?,?,?,?,?,0,'pending')",
                        (title, (body.author or "").strip() or u["nickname"], body.category_id,
                         (body.cover or "").strip(), body.intro, body.status or "连载", now(), now(), u["id"]))
        bid = cur.lastrowid
    invalidate_book_cache()
    return {"id": bid}


@app.put("/api/user/books/{book_id}")
def user_book_update(book_id: int, body: BookIn, x_user_token: str = Header(default="")):
    u = author_user(x_user_token)
    with db() as c:
        r = c.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if not r or int(r["owner_id"] or 0) != int(u["id"]):
            raise HTTPException(404, "书籍不存在")
        c.execute("UPDATE books SET title=?,author=?,category_id=?,cover=?,intro=?,status=?,updated_at=?,public=0,review_status='pending' WHERE id=?",
                  (body.title, body.author, body.category_id, (body.cover or "").strip() or (r["cover"] or ""),
                   body.intro, body.status, now(), book_id))
    _CACHE.clear()
    return {"ok": True}


@app.delete("/api/user/books/{book_id}")
def user_book_delete(book_id: int, x_user_token: str = Header(default="")):
    u = author_user(x_user_token)
    with db() as c:
        r = c.execute("SELECT owner_id FROM books WHERE id=?", (book_id,)).fetchone()
        if not r or int(r["owner_id"] or 0) != int(u["id"]):
            raise HTTPException(404, "书籍不存在")
        c.execute("DELETE FROM chapters WHERE book_id=?", (book_id,))
        c.execute("DELETE FROM comments WHERE book_id=?", (book_id,))
        c.execute("DELETE FROM books WHERE id=?", (book_id,))
    _CACHE.clear()
    return {"ok": True}


@app.post("/api/user/books/{book_id}/chapters")
def user_chapter_add(book_id: int, body: ChapterIn, x_user_token: str = Header(default="")):
    u = author_user(x_user_token)
    with db() as c:
        r = c.execute("SELECT owner_id FROM books WHERE id=?", (book_id,)).fetchone()
        if not r or int(r["owner_id"] or 0) != int(u["id"]):
            raise HTTPException(404, "书籍不存在")
        seq = c.execute("SELECT COALESCE(MAX(idx),0)+1 FROM chapters WHERE book_id=?", (book_id,)).fetchone()[0]
        cur = c.execute("INSERT INTO chapters(book_id,idx,title,content,created_at,status,publish_at) VALUES(?,?,?,?,?,?,?)",
                        (book_id, seq, (body.title or "第%d章" % seq).strip(), body.content or "", now(),
                         body.status, (body.publish_at or "").strip()[:19]))
        c.execute("UPDATE books SET updated_at=? WHERE id=?", (now(), book_id))
    invalidate_book_cache()
    return {"id": cur.lastrowid, "idx": seq}


@app.post("/api/user/books/{book_id}/chapters/bulk")
def user_chapter_bulk(book_id: int, body: BulkIn, x_user_token: str = Header(default="")):
    u = author_user(x_user_token)
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(400, "正文为空")
    with db() as c:
        r = c.execute("SELECT owner_id FROM books WHERE id=?", (book_id,)).fetchone()
        if not r or int(r["owner_id"] or 0) != int(u["id"]):
            raise HTTPException(404, "书籍不存在")
        seq = c.execute("SELECT COALESCE(MAX(idx),0) FROM chapters WHERE book_id=?", (book_id,)).fetchone()[0]
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        heads = [i for i, l in enumerate(lines) if HEAD_RE.match(l) and len(l.strip()) <= 40]
        parts = []
        if heads:
            for n, st in enumerate(heads):
                en = heads[n + 1] if n + 1 < len(heads) else len(lines)
                parts.append((lines[st].strip(), "\n".join(lines[st + 1:en]).strip()))
        else:
            parts = [("第%d章" % (seq + 1), text)]
        for i, (t, cc) in enumerate(parts, start=1):
            c.execute("INSERT INTO chapters(book_id,idx,title,content,created_at,status,publish_at) VALUES(?,?,?,?,?,?,?)",
                      (book_id, seq + i, t, cc, now(), body.status, (body.publish_at or "").strip()[:19]))
        c.execute("UPDATE books SET updated_at=? WHERE id=?", (now(), book_id))
    invalidate_book_cache()
    return {"ok": True, "count": len(parts)}


@app.delete("/api/user/chapters/{chapter_id}")
def user_chapter_delete(chapter_id: int, x_user_token: str = Header(default="")):
    u = author_user(x_user_token)
    with db() as c:
        ch = c.execute("SELECT book_id FROM chapters WHERE id=?", (chapter_id,)).fetchone()
        if not ch:
            raise HTTPException(404, "章节不存在")
        ow = c.execute("SELECT owner_id FROM books WHERE id=?", (ch["book_id"],)).fetchone()
        if not ow or int(ow["owner_id"] or 0) != int(u["id"]):
            raise HTTPException(404, "章节不存在")
        c.execute("DELETE FROM chapters WHERE id=?", (chapter_id,))
    invalidate_book_cache()
    return {"ok": True}


# ---------------- 评论 ----------------

class CommentIn(BaseModel):
    book: int = 0
    chapter: int = 0
    para: int = 0
    content: str = ""
    device: str = ""
    nickname: str = ""


def _clean_comment(t):
    t = re.sub(r"<[^>]+>", "", (t or "")).strip()
    t = re.sub(r"\s{3,}", "  ", t)
    return t[:300]


@app.get("/api/comments")
def comments_list(book: int = 0, chapter: int = 0, limit: int = 20, offset: int = 0,
                  sort: str = "new", para: int = 0, device: str = "", x_user_token: str = Header(default="")):
    limit = min(50, max(1, limit))
    offset = max(0, offset)
    u = cur_user(x_user_token)
    order = "likes DESC, id DESC" if (sort or "new") == "hot" else "id DESC"
    with db() as c:
        w = "book_id=? AND status=1 AND COALESCE(parent_id,0)=0" + (" AND chapter_id=?" if chapter else "")
        if para > 0:
            w += " AND para=?"
        params = [book] + ([chapter] if chapter else []) + ([para] if para > 0 else [])
        total = c.execute("SELECT COUNT(*) FROM comments WHERE " + w, params).fetchone()[0]
        items = rows(c, "SELECT id, user_id, nickname, content, likes, created_at, chapter_id, reports, pinned, "
                        "(SELECT COUNT(*) FROM comments r WHERE r.parent_id=c.id AND r.status=1) AS reply_count "
                        "FROM comments c WHERE " + w + " ORDER BY pinned DESC, " + order + " LIMIT ? OFFSET ?",
                     params + [limit, offset])
        if device and items:
            ids = [x["id"] for x in items]
            liked = {r[0] for r in c.execute(
                "SELECT comment_id FROM comment_likes WHERE device=? AND comment_id IN (%s)"
                % ",".join("?" * len(ids)), [device] + ids).fetchall()}
        else:
            liked = set()
    for x in items:
        x["mine"] = bool(u and int(x["user_id"] or 0) == int(u["id"]))
        x["liked"] = x["id"] in liked
    return {"total": total, "items": items, "has_more": offset + limit < total}


@app.post("/api/comments")
def comment_add(body: CommentIn, x_user_token: str = Header(default="")):
    content = _clean_comment(body.content)
    if len(content) < 2:
        raise HTTPException(400, "评论太短了")
    if not body.book:
        raise HTTPException(400, "参数不全")
    u = cur_user(x_user_token)
    nick = (u["nickname"] if u else (body.nickname or "").strip())
    if not nick:
        nick = "书友" + (body.device or "0000")[-4:]
    nick = re.sub(r"[<>\r\n]", "", nick)[:12]
    with db() as c:
        bk = c.execute("SELECT id, COALESCE(owner_id,0) AS owner_id FROM books WHERE id=?",
                       (body.book,)).fetchone()
        if not bk:
            raise HTTPException(404, "书籍不存在")
        key = (u["id"] if u else ("d:" + (body.device or "")[:40]))
        last = c.execute("SELECT created_at, device, user_id FROM comments "
                         "WHERE book_id=? AND (user_id=? OR device=?) ORDER BY id DESC LIMIT 1",
                         (body.book, int(u["id"]) if u else 0, body.device or "")).fetchone()
        if last and last["created_at"]:
            try:
                dt = time.time() - time.mktime(time.strptime(last["created_at"][:19], "%Y-%m-%d %H:%M:%S"))
                if dt < 30:
                    raise HTTPException(429, "发得太快了，%d 秒后再试" % int(30 - dt))
            except ValueError:
                pass
        words = [w.strip() for w in (settings_dict().get("comment_badwords") or "").split(",") if w.strip()]
        bad = any(w in content for w in words)
        cur = c.execute("INSERT INTO comments(book_id,chapter_id,user_id,device,nickname,content,likes,status,para,created_at) "
                        "VALUES(?,?,?,?,?,?,0,?,?,?)",
                        (body.book, body.chapter or 0, int(u["id"]) if u else 0,
                         (body.device or "")[:40], nick, content, 0 if bad else 1,
                         int(body.para or 0), now()))
        bid = cur.lastrowid
    if bad:
        return {"ok": True, "pending": True, "msg": "含敏感词，已提交人工审核"}
    return {"ok": True, "id": bid, "nickname": nick, "content": content}


class DevIn(BaseModel):
    device: str = ""


@app.post("/api/comments/{cid}/like")
def comment_like(cid: int, body: DevIn, x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    dev = (body.device or "").strip() or ("u%d" % u["id"] if u else "")
    if not dev:
        raise HTTPException(400, "参数不全")
    with db() as c:
        r = c.execute("SELECT id, user_id, content FROM comments WHERE id=? AND status=1", (cid,)).fetchone()
        if not r:
            raise HTTPException(404, "评论不存在")
        had = c.execute("SELECT 1 FROM comment_likes WHERE comment_id=? AND device=?", (cid, dev)).fetchone()
        if had:
            c.execute("DELETE FROM comment_likes WHERE comment_id=? AND device=?", (cid, dev))
            c.execute("UPDATE comments SET likes=MAX(0, likes-1) WHERE id=?", (cid,))
            on = 0
        else:
            c.execute("INSERT OR IGNORE INTO comment_likes(comment_id, device) VALUES(?,?)", (cid, dev))
            c.execute("UPDATE comments SET likes=likes+1 WHERE id=?", (cid,))
            on = 1
        likes = c.execute("SELECT likes FROM comments WHERE id=?", (cid,)).fetchone()[0]
    if on:
        add_notice(r["user_id"], "like", "你的评论收到一个赞：" + str(r["content"] or "")[:40])
    return {"ok": True, "liked": on, "likes": likes}


@app.post("/api/comments/{cid}/reply")
def comment_reply(cid: int, body: CommentIn, x_user_token: str = Header(default="")):
    """回复某条评论（楼中楼），parent_id 指向被回复的那条。"""
    content = _clean_comment(body.content)[:200]
    if len(content) < 1:
        raise HTTPException(400, "回复不能为空")
    u = cur_user(x_user_token)
    nick = (u["nickname"] if u else (body.nickname or "").strip()) or ("书友" + (body.device or "0000")[-4:])
    nick = re.sub(r"[<>\r\n]", "", nick)[:12]
    with db() as c:
        r = c.execute("SELECT book_id, chapter_id, status, user_id FROM comments WHERE id=?", (cid,)).fetchone()
        if not r or not r["status"]:
            raise HTTPException(404, "评论不存在")
        cur = c.execute("INSERT INTO comments(book_id,chapter_id,user_id,device,nickname,content,likes,status,"
                        "reports,parent_id,created_at) VALUES(?,?,?,?,?,?,0,1,0,?,?)",
                        (r["book_id"], r["chapter_id"] or 0, int(u["id"]) if u else 0,
                         (body.device or "")[:40], nick, content, cid, now()))
    if int(r["user_id"] or 0) != int(u["id"] if u else 0):
        add_notice(r["user_id"], "reply", nick + " 回复了你：" + content[:40],
                   r["book_id"], r["chapter_id"] or 0)
    return {"ok": True, "id": cur.lastrowid, "nickname": nick, "content": content}


@app.get("/api/comments/counts")
def comment_counts(book: int = 0, chapter: int = 0):
    """每段有评论数量：阅读页在段落末尾显示「💬 n」。"""
    if not book:
        return {"items": []}
    with db() as c:
        items = rows(c, "SELECT para, COUNT(*) AS n FROM comments WHERE book_id=? AND chapter_id=? "
                        "AND status=1 AND para>0 AND COALESCE(parent_id,0)=0 GROUP BY para",
                     (book, chapter or 0))
    return {"items": items}


@app.get("/api/comments/{cid}/replies")
def comment_replies(cid: int, limit: int = 20, offset: int = 0):
    limit = min(50, max(1, limit))
    with db() as c:
        total = c.execute("SELECT COUNT(*) FROM comments WHERE parent_id=? AND status=1", (cid,)).fetchone()[0]
        items = rows(c, "SELECT id, nickname, content, likes, created_at FROM comments "
                        "WHERE parent_id=? AND status=1 ORDER BY id ASC LIMIT ? OFFSET ?",
                     (cid, limit, max(0, offset)))
    return {"total": total, "items": items}


@app.post("/api/comments/{cid}/report")
def comment_report(cid: int, x_user_token: str = Header(default="")):
    """举报累计到 3 次自动隐藏，后台也会看到「已隐藏」记录。"""
    with db() as c:
        r = c.execute("SELECT reports, status FROM comments WHERE id=?", (cid,)).fetchone()
        if not r:
            raise HTTPException(404, "评论不存在")
        rep_n = (r["reports"] or 0) + 1
        c.execute("UPDATE comments SET reports=?, status=? WHERE id=?",
                  (rep_n, 0 if rep_n >= 3 else r["status"], cid))
    return {"ok": True, "hidden": rep_n >= 3}


# ---------------- 后台：评论 / 用户 ----------------

@app.get("/api/admin/comments")
def admin_comments(page: int = 1, size: int = 20, q: str = "", book: int = 0,
                   status: int = -1, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    page = max(1, page)
    with db() as c:
        where, params = [], []
        if q.strip():
            where.append("c.content LIKE ?")
            params.append("%" + q.strip() + "%")
        if book:
            where.append("c.book_id=?")
            params.append(book)
        if status in (0, 1):
            where.append("c.status=?")
            params.append(status)
        w = (" WHERE " + " AND ".join(where)) if where else ""
        total = c.execute("SELECT COUNT(*) FROM comments c" + w, params).fetchone()[0]
        rows_raw = rows(c, "SELECT c.*, b.title AS book_title, ch.title AS chapter_title, ch.idx AS chapter_idx, "
                           "ch.content AS chapter_content FROM comments c "
                           "LEFT JOIN books b ON b.id=c.book_id "
                           "LEFT JOIN chapters ch ON ch.id=c.chapter_id" + w +
                           " ORDER BY c.id DESC LIMIT ? OFFSET ?",
                        params + [size, (page - 1) * size])
        items = []
        for raw in rows_raw:
            item = dict(raw)
            body = item.pop("chapter_content", "") or ""
            para = int(item.get("para") or 0)
            quote = ""
            if body and para > 0:
                paras = [x.strip() for x in body.replace("\r", "").split("\n") if x.strip()]
                if 0 <= para - 1 < len(paras):
                    quote = paras[para - 1][:120]
            item["quote"] = quote
            items.append(item)
    return {"total": total, "items": items}


class StatusIn(BaseModel):
    status: int = 1


@app.post("/api/admin/comments/{cid}/status")
def admin_comment_status(cid: int, body: StatusIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        c.execute("UPDATE comments SET status=? WHERE id=?", (1 if body.status else 0, cid))
    return {"ok": True}


@app.delete("/api/admin/comments/{cid}")
def admin_comment_delete(cid: int, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        c.execute("DELETE FROM comments WHERE id=?", (cid,))
        c.execute("DELETE FROM comment_likes WHERE comment_id=?", (cid,))
    return {"ok": True}


@app.get("/api/admin/users")
def admin_users(page: int = 1, size: int = 20, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    page = max(1, page)
    with db() as c:
        total = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        items = rows(c, "SELECT u.id,u.username,u.nickname,u.email,u.enabled,u.public,u.role,u.created_at,u.last_login,u.last_ip,"
                        "(SELECT COUNT(*) FROM books WHERE owner_id=u.id) AS books,"
                        "(SELECT COUNT(*) FROM comments WHERE user_id=u.id) AS comments "
                        "FROM users u ORDER BY u.id DESC LIMIT ? OFFSET ?", [size, (page - 1) * size])
    return {"total": total, "items": items}


@app.post("/api/admin/users/{uid}/public")
def admin_user_public(uid: int, body: PublicIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        c.execute("UPDATE users SET public=? WHERE id=?", (1 if body.on else 0, uid))
    return {"ok": True}


@app.post("/api/admin/users/{uid}/enable")
def admin_user_enable(uid: int, body: PublicIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        c.execute("UPDATE users SET enabled=? WHERE id=?", (1 if body.on else 0, uid))
    return {"ok": True}


@app.delete("/api/admin/users/{uid}")
def admin_user_delete(uid: int, x_admin_token: str = Header(default="")):
    """删除注册用户，并清理其书籍、章节、评论、书架和阅读记录。"""
    require_admin(x_admin_token)
    with db() as c:
        u = c.execute("SELECT id,username FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            raise HTTPException(404, "用户不存在")
        book_ids = [int(r[0]) for r in c.execute("SELECT id FROM books WHERE owner_id=?", (uid,)).fetchall()]
        if book_ids:
            q = ",".join("?" * len(book_ids))
            c.execute("DELETE FROM comment_likes WHERE comment_id IN (SELECT id FROM comments WHERE book_id IN (%s))" % q, book_ids)
            c.execute("DELETE FROM comments WHERE book_id IN (%s)" % q, book_ids)
            c.execute("DELETE FROM chapter_reads WHERE book_id IN (%s)" % q, book_ids)
            c.execute("DELETE FROM chapters WHERE book_id IN (%s)" % q, book_ids)
            c.execute("DELETE FROM collection_books WHERE book_id IN (%s)" % q, book_ids)
            c.execute("DELETE FROM books WHERE id IN (%s)" % q, book_ids)
        c.execute("DELETE FROM comment_likes WHERE comment_id IN (SELECT id FROM comments WHERE user_id=?)", (uid,))
        c.execute("DELETE FROM comments WHERE user_id=?", (uid,))
        for table in ("notices", "follows", "shelf_cloud", "read_time", "chapter_notes", "events"):
            c.execute("DELETE FROM %s WHERE user_id=?" % table, (uid,))
        c.execute("DELETE FROM users WHERE id=?", (uid,))
    return {"ok": True, "books": len(book_ids)}


# ---------------- 榜单 / 搜索联想 / 书单 / 封面缩略图 （1.6.19） ---------------------------

@app.get("/api/rank")
def rank_list(type: str = "hot", limit: int = 20):
    """榜单：hot 人气、new 最新、done 完结、top 评分、rising 飙升（近 30 天新书按人气）。"""
    limit = min(50, max(5, limit))
    base = ("SELECT b.*, (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count "
            "FROM books b WHERE " + TEXT_BOOKS)
    with db() as c:
        if type == "new":
            items = rows(c, base + " ORDER BY b.id DESC LIMIT ?", (limit,))
        elif type == "done":
            items = rows(c, base + " AND b.status='完结' ORDER BY b.views DESC, b.id DESC LIMIT ?", (limit,))
        elif type == "rising":
            items = rows(c, base + " AND b.id DESC ORDER BY b.views DESC, b.id DESC LIMIT ?", (limit,))
        elif type == "top":
            items = rows(c, "SELECT b.*, (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count, "
                            "(SELECT COALESCE(AVG(score),0) FROM user_state WHERE book_id=b.id AND score>0) AS avg_score, "
                            "(SELECT COUNT(*) FROM user_state WHERE book_id=b.id AND score>0) AS rate_count "
                            "FROM books b WHERE " + TEXT_BOOKS +
                            " ORDER BY avg_score DESC, rate_count DESC, b.views DESC LIMIT ?", (limit,))
        else:
            items = rows(c, base + " ORDER BY b.views DESC, b.id DESC LIMIT ?", (limit,))
    for b in items:
        b["rating"] = round(float(b.get("avg_score") or 0), 1)
        b["rating_count"] = int(b.get("rate_count") or 0)
    return {"type": type, "items": items}


@app.get("/api/search/suggest")
def search_suggest(q: str = "", limit: int = 8):
    """输入联想：书名/作者前缀命中，按人气排。"""
    kw = (q or "").strip()
    if not kw:
        return {"items": []}
    limit = min(12, max(1, limit))
    with db() as c:
        items = rows(c, "SELECT b.id, b.title, b.author, b.cover FROM books b WHERE (" + TEXT_BOOKS + ") "
                        "AND (b.title LIKE ? OR b.author LIKE ?) ORDER BY b.views DESC, b.id DESC LIMIT ?",
                     (kw + "%", kw + "%", limit))
        # 拼音首字母联想（如 dpcq → 斗破苍穹），纯字母输入才走
        if not items and kw.isascii() and kw.replace(" ", "").isalpha():
            low = kw.lower()
            pool = rows(c, "SELECT b.id, b.title, b.author, b.cover FROM books b WHERE (" + TEXT_BOOKS + ") "
                           "ORDER BY b.views DESC, b.id DESC LIMIT 400")
            items = [x for x in pool if py_initials(x["title"]).startswith(low)][:limit]
    return {"items": items}


@app.get("/api/hot_words")
def hot_words(limit: int = 10):
    """热搜词：最近 30 天搜得最多的词。"""
    limit = min(20, max(3, limit))
    with db() as c:
        items = rows(c, "SELECT kw, COUNT(*) AS n FROM search_log WHERE ts>? AND LENGTH(kw)>=2 "
                        "GROUP BY kw ORDER BY n DESC, MAX(ts) DESC LIMIT ?",
                     (time.time() - 30 * 86400, limit))
    return {"items": [{"kw": x["kw"], "n": x["n"]} for x in items]}


@app.get("/api/collections")
def collections_list():
    with db() as c:
        items = rows(c, "SELECT c.*, (SELECT COUNT(*) FROM collection_books WHERE collection_id=c.id) AS n "
                        "FROM collections c ORDER BY c.sort, c.id")
    return {"items": items}


@app.get("/api/collections/{cid}")
def collection_detail(cid: int):
    with db() as c:
        col = c.execute("SELECT * FROM collections WHERE id=?", (cid,)).fetchone()
        if not col:
            raise HTTPException(404, "书单不存在")
        items = rows(c, "SELECT b.*, (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count "
                        "FROM collection_books cb JOIN books b ON b.id=cb.book_id "
                        "WHERE cb.collection_id=? AND (" + TEXT_BOOKS + ") ORDER BY cb.sort, b.id", (cid,))
    return {"collection": dict(col), "items": items}


COVER_CACHE = UPLOAD_DIR / "_covercache"
COVER_CACHE.mkdir(exist_ok=True)


DNS_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="cover-dns")


def _public_ip(addr: str) -> bool:
    try:
        ip = ipaddress.ip_address(addr)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast)
    except Exception:
        return False


def safe_remote_cover_url(src: str) -> bool:
    """公开封面代理只允许 http(s) 公网地址，阻止拿 NAS 当 SSRF 跳板。"""
    try:
        p = urllib.parse.urlsplit(src)
        if p.scheme not in ("http", "https") or not p.hostname:
            return False
        host = p.hostname.lower()
        if host in ("localhost", "127.0.0.1", "::1"):
            return False
        try:
            ipaddress.ip_address(host)
            return _public_ip(host)
        except ValueError:
            pass
        # 给 DNS 解析加 2 秒上限，避免恶意域名拖住工作线程
        infos = DNS_POOL.submit(socket.getaddrinfo, host, 0, socket.AF_UNSPEC, socket.SOCK_STREAM).result(timeout=2)
        ips = {x[4][0] for x in infos if x and x[4]}
        return bool(ips) and all(_public_ip(x) for x in ips)
    except Exception:
        return False


@app.get("/api/cover")
def cover_thumb(u: str = "", w: int = 300, fmt: str = "jpg"):
    """封面缩略图/同源代理：省流量，也让前端 canvas 生成分享海报不被跨域污染。
    支持 fmt=webp（比 jpg 再省一半流量），老的 jpg 缓存与链接继续可用。"""
    src = (u or "").strip()
    if not src:
        raise HTTPException(404, "no cover")
    w = min(600, max(60, int(w or 300)))
    fmt = "webp" if (fmt or "").lower() == "webp" else "jpg"
    key = hashlib.sha1((src + "|" + str(w) + "|" + fmt).encode("utf-8")).hexdigest()[:20]
    fp = COVER_CACHE / (key + "." + fmt)
    media = "image/webp" if fmt == "webp" else "image/jpeg"
    if fp.exists():
        return FileResponse(fp, media_type=media, headers={"Cache-Control": "public, max-age=2592000"})
    data = None
    try:
        if src.startswith("/uploads/"):
            # 只允许 uploads 下的文件名，禁止 ../ 读库/读配置
            name = Path(src).name
            local = UPLOAD_DIR / name
            if name and local.is_file():
                data = local.read_bytes()
        else:
            if not safe_remote_cover_url(src):
                raise HTTPException(400, "cover URL not allowed")
            req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=8) as r:
                # 跟随跳转后再校验一次，防止公网 302 到内网
                if not safe_remote_cover_url(r.geturl()):
                    raise HTTPException(400, "cover redirect not allowed")
                data = r.read(6 * 1024 * 1024)
    except Exception:
        raise HTTPException(404, "cover fetch failed")
    if not data:
        raise HTTPException(404, "cover empty")
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(data)).convert("RGB")
        im.thumbnail((w, w * 2), Image.LANCZOS)
        if fmt == "webp":
            im.save(fp, "WEBP", quality=80, method=4)
        else:
            im.save(fp, "JPEG", quality=82)
        return FileResponse(fp, media_type=media, headers={"Cache-Control": "public, max-age=2592000"})
    except Exception:
        return Response(content=data, media_type="image/jpeg")


# ---------------- 后台：用户重置密码 / 书单（1.6.19） ---------------------------

@app.post("/api/admin/users/{uid}/pwd")
def admin_user_pwd(uid: int, x_admin_token: str = Header(default="")):
    """给忘记密码的用户发一个临时密码；对方可用它登录后自己再改。"""
    require_admin(x_admin_token, "owner")
    with db() as c:
        u = c.execute("SELECT username FROM users WHERE id=?", (uid,)).fetchone()
        if not u:
            raise HTTPException(404, "用户不存在")
        temp = "".join(random.choice("abcdefghijkmnpqrstuvwxyz23456789") for _ in range(8))
        c.execute("UPDATE users SET pwd=?, token_ver=COALESCE(token_ver,1)+1 WHERE id=?",
                  (hash_pwd(u["username"], temp), uid))
    return {"ok": True, "password": temp}


class MailIn(BaseModel):
    enabled: int = 0
    host: str = "smtp.qq.com"
    port: int = 465
    security: str = "ssl"
    user: str = ""
    password: str = ""
    from_addr: str = ""
    site_url: str = ""
    clear_pass: int = 0


@app.get("/api/admin/mail")
def admin_mail_get(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    cfg = smtp_config()
    return {"enabled": 1 if cfg["enabled"] else 0, "host": cfg["host"], "port": cfg["port"],
            "security": cfg["security"], "user": cfg["user"], "from_addr": cfg["from"],
            "site_url": (settings_dict().get("site_url") or ""),
            "pass_set": 1 if cfg["password"] else 0}


@app.put("/api/admin/mail")
def admin_mail_put(body: MailIn, request: Request, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    host = (body.host or "").strip()
    security = (body.security or "ssl").strip().lower()
    if security not in ("ssl", "starttls", "none"):
        raise HTTPException(400, "加密方式只能是 ssl、starttls 或 none")
    if not (1 <= int(body.port) <= 65535):
        raise HTTPException(400, "端口不对")
    from_addr = check_email(body.from_addr)
    site_url = (body.site_url or "").strip().rstrip("/")
    if site_url and not re.match(r"^https?://", site_url):
        raise HTTPException(400, "站点地址要以 http:// 或 https:// 开头")
    with db() as c:
        vals = {"smtp_enabled": "1" if body.enabled else "0", "smtp_host": host,
                "smtp_port": str(int(body.port)), "smtp_security": security,
                "smtp_user": (body.user or "").strip(), "smtp_from": from_addr,
                "site_url": site_url}
        for k, v in vals.items():
            c.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
        if body.clear_pass:
            c.execute("DELETE FROM settings WHERE key='smtp_pass_enc'")
        elif (body.password or "").strip():
            c.execute("INSERT INTO settings(key,value) VALUES('smtp_pass_enc',?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (_admin_seal(body.password.strip()),))
    audit(request, "修改邮件服务设置", host)
    return {"ok": True}


class MailTestIn(BaseModel):
    to: str = ""


@app.post("/api/admin/mail/test")
def admin_mail_test(body: MailTestIn, request: Request, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    to = check_email(body.to)
    if not to:
        raise HTTPException(400, "请输入收件邮箱")
    try:
        send_site_mail(to, "【%s】邮件配置测试" % (settings_dict().get("site_name") or "星空书城"),
                       "这是一封测试邮件。\n\n如果你收到它，说明星空书城的找回密码邮件已经可以正常发送。")
    except Exception as e:
        raise HTTPException(400, "发送失败：%s" % str(e)[:120])
    return {"ok": True}


class CollectionIn(BaseModel):
    title: str
    intro: str = ""
    sort: int = 0


@app.get("/api/admin/collections")
def admin_collections(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        items = rows(c, "SELECT c.*, (SELECT COUNT(*) FROM collection_books WHERE collection_id=c.id) AS n "
                        "FROM collections c ORDER BY c.sort, c.id")
        books = rows(c, "SELECT cb.collection_id, b.id, b.title FROM collection_books cb "
                        "JOIN books b ON b.id=cb.book_id ORDER BY cb.sort, b.id")
    for it in items:
        it["books"] = [{"id": b["id"], "title": b["title"]} for b in books if b["collection_id"] == it["id"]]
    return {"items": items}


@app.post("/api/admin/collections")
def admin_collection_create(body: CollectionIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        cur = c.execute("INSERT INTO collections(title,intro,sort,created_at) VALUES(?,?,?,?)",
                        (body.title.strip(), body.intro, body.sort, now()))
    return {"id": cur.lastrowid}


@app.put("/api/admin/collections/{cid}")
def admin_collection_update(cid: int, body: CollectionIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        c.execute("UPDATE collections SET title=?, intro=?, sort=? WHERE id=?",
                  (body.title.strip(), body.intro, body.sort, cid))
    return {"ok": True}


@app.delete("/api/admin/collections/{cid}")
def admin_collection_delete(cid: int, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        c.execute("DELETE FROM collection_books WHERE collection_id=?", (cid,))
        c.execute("DELETE FROM collections WHERE id=?", (cid,))
    return {"ok": True}


class CollBooksIn(BaseModel):
    book_ids: list[int] = []
    remove: bool = False


@app.post("/api/admin/collections/{cid}/books")
def admin_collection_books(cid: int, body: CollBooksIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        if not c.execute("SELECT 1 FROM collections WHERE id=?", (cid,)).fetchone():
            raise HTTPException(404, "书单不存在")
        seq = c.execute("SELECT COALESCE(MAX(sort),0) FROM collection_books WHERE collection_id=?",
                        (cid,)).fetchone()[0]
        for bid in body.book_ids[:200]:
            if body.remove:
                c.execute("DELETE FROM collection_books WHERE collection_id=? AND book_id=?", (cid, bid))
            else:
                seq += 1
                c.execute("INSERT OR IGNORE INTO collection_books(collection_id,book_id,sort) VALUES(?,?,?)",
                          (cid, bid, seq))
    return {"ok": True}


# ---------------- 1.9.0 新增：书架增量、相似推荐、阅读时长、笔记、进度同步、置顶 ---------------------------

@app.get("/api/shelf/meta")
def shelf_meta(ids: str = ""):
    """书架增量同步：只回传状态和章节数，不再整本拉列表。"""
    nums = [int(x) for x in (ids or "").split(",") if x.strip().isdigit()][:300]
    if not nums:
        return {"items": []}
    with db() as c:
        items = rows(c, "SELECT b.id, b.status, "
                        "(SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count "
                        "FROM books b WHERE b.id IN (%s)" % ",".join("?" * len(nums)), nums)
    return {"items": items, "at": int(time.time())}


@app.get("/api/books/{book_id}/similar")
def book_similar(book_id: int, limit: int = 6):
    limit = min(12, max(1, limit))
    with db() as c:
        b = c.execute("SELECT category_id, tags, title FROM books WHERE id=?", (book_id,)).fetchone()
        if not b:
            return {"items": []}
        cat = b["category_id"] or 0
        items = rows(c, "SELECT b.*, (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count "
                        "FROM books b WHERE (" + TEXT_BOOKS + ") AND b.id<>? "
                        "ORDER BY (b.category_id=?) DESC, b.views DESC, ABS(b.id-?) ASC LIMIT ?",
                     (book_id, cat, book_id, limit))
    return {"items": items}


class ReadTimeIn(BaseModel):
    book: int = 0
    chapter: int = 0
    seconds: int = 0


@app.post("/api/readtime")
def add_readtime(body: ReadTimeIn, request: Request, x_user_token: str = Header(default="")):
    sec = max(0, min(3600, int(body.seconds or 0)))
    if sec < 3:
        return {"ok": True, "skipped": True}
    u = cur_user(x_user_token)
    dev = (request.headers.get("x-device") or "")[:40] or "web"
    day = time.strftime("%Y-%m-%d")
    with db() as c:
        c.execute("INSERT INTO read_time(device,user_id,book_id,day,seconds) VALUES(?,?,?,?,?) "
                  "ON CONFLICT(device,book_id,day) DO UPDATE SET seconds=seconds+?",
                  (dev, int(u["id"]) if u else 0, body.book or 0, day, sec, sec))
    return {"ok": True}


@app.get("/api/readtime/sum")
def readtime_sum(days: int = 7):
    days = min(30, max(1, days))
    with db() as c:
        items = rows(c, "SELECT day, SUM(seconds) AS s FROM read_time GROUP BY day "
                        "ORDER BY day DESC LIMIT ?", (days,))
    return {"items": items}


class NoteIn(BaseModel):
    book: int = 0
    chapter: int = 0
    para: int = 0
    text: str = ""
    note: str = ""
    color: str = "yellow"


@app.post("/api/notes")
def note_add(body: NoteIn, request: Request, x_user_token: str = Header(default="")):
    if not body.book or body.para <= 0:
        raise HTTPException(400, "参数不全")
    u = cur_user(x_user_token)
    dev = (request.headers.get("x-device") or "web")[:40]
    with db() as c:
        cur = c.execute("INSERT INTO chapter_notes(device,user_id,book_id,chapter_id,para,text,note,color,created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (dev, int(u["id"]) if u else 0, body.book, body.chapter or 0, body.para,
                         (body.text or "")[:200], (body.note or "")[:500], body.color or "yellow", now()))
    return {"ok": True, "id": cur.lastrowid}


@app.get("/api/notes")
def note_list(request: Request, book: int = 0, chapter: int = 0,
              x_user_token: str = Header(default="")):
    u = cur_user(x_user_token) if x_user_token else None
    dev = ((request.headers.get("x-device") if request else "") or "web")[:40]
    with db() as c:
        if u:
            items = rows(c, "SELECT * FROM chapter_notes WHERE book_id=? AND chapter_id=? AND user_id=? "
                            "ORDER BY para, id DESC", (book, chapter or 0, int(u["id"])))
        else:
            items = rows(c, "SELECT * FROM chapter_notes WHERE book_id=? AND chapter_id=? AND device=? "
                            "ORDER BY para, id DESC", (book, chapter or 0, dev))
    return {"items": items}


@app.delete("/api/notes/{nid}")
def note_del(nid: int):
    with db() as c:
        c.execute("DELETE FROM chapter_notes WHERE id=?", (nid,))
    return {"ok": True}


class ProgressIn(BaseModel):
    book: int = 0
    chapter: int = 0
    pct: float = 0
    para: int = 0
    page: int = 0


@app.post("/api/progress")
def progress_set(body: ProgressIn, x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u:
        return {"ok": False, "login": False}
    if not body.book:
        raise HTTPException(400, "参数不全")
    with db() as c:
        c.execute("INSERT INTO user_state(device,book_id,last_ch,last_pct,last_para,updated_at) VALUES(?,?,?,?,?,?) "
                  "ON CONFLICT(device,book_id) DO UPDATE SET last_ch=?, last_pct=?, last_para=?, updated_at=?",
                  ("u%d" % u["id"], body.book, body.chapter or 0, body.pct or 0, body.para or 0, now(),
                   body.chapter or 0, body.pct or 0, body.para or 0, now()))
    return {"ok": True}


@app.get("/api/progress")
def progress_get(book: int = 0, x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u or not book:
        return {"login": bool(u), "last_ch": 0, "last_pct": 0}
    with db() as c:
        r = c.execute("SELECT last_ch, last_pct, last_para, updated_at FROM user_state WHERE device=? AND book_id=?",
                      ("u%d" % u["id"], book)).fetchone()
    return {"login": True, "last_ch": (r["last_ch"] if r else 0) or 0,
            "last_pct": (r["last_pct"] if r else 0) or 0,
            "last_para": (r["last_para"] if r else 0) or 0,
            "at": r["updated_at"] if r else ""}


class BookmarkIn(BaseModel):
    book: int = 0
    cid: int = 0
    title: str = ""
    pct: int = 0
    pos: int = 0


@app.get("/api/bookmarks")
def bookmarks_get(book: int = 0, x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u or not book:
        return {"login": bool(u), "items": []}
    with db() as c:
        items = rows(c, "SELECT chapter_id,title,pct,pos,updated_at FROM user_bookmarks "
                        "WHERE user_id=? AND book_id=? ORDER BY updated_at DESC LIMIT 100",
                     (u["id"], book))
    return {"login": True, "items": [{"cid": x["chapter_id"], "title": x["title"], "pct": x["pct"],
                                      "pos": x["pos"], "t": x["updated_at"]} for x in items]}


@app.post("/api/bookmarks")
def bookmarks_set(body: BookmarkIn, x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u:
        return {"ok": False, "login": False}
    if not body.book or not body.cid:
        raise HTTPException(400, "参数不全")
    with db() as c:
        c.execute("INSERT INTO user_bookmarks(user_id,book_id,chapter_id,title,pct,pos,updated_at) "
                  "VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id,book_id,chapter_id) DO UPDATE SET "
                  "title=excluded.title,pct=excluded.pct,pos=excluded.pos,updated_at=excluded.updated_at",
                  (u["id"], body.book, body.cid, (body.title or "")[:80], max(0, min(100, body.pct or 0)),
                   max(0, body.pos or 0), now()))
    return {"ok": True}


@app.delete("/api/bookmarks")
def bookmarks_del(book: int = 0, cid: int = 0, x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u:
        return {"ok": False, "login": False}
    with db() as c:
        c.execute("DELETE FROM user_bookmarks WHERE user_id=? AND book_id=? AND chapter_id=?",
                  (u["id"], book, cid))
    return {"ok": True}


class PinIn(BaseModel):
    pinned: int = 0


@app.post("/api/admin/comments/{cid}/pin")
def admin_comment_pin(cid: int, body: PinIn, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as c:
        c.execute("UPDATE comments SET pinned=? WHERE id=?", (1 if body.pinned else 0, cid))
    return {"ok": True}


@app.get("/api/admin/readstats")
def admin_readstats(x_admin_token: str = Header(default="")):
    """阅读时长趋势：供后台数据看板画 7 天曲线。"""
    require_admin(x_admin_token)
    with db() as c:
        items = rows(c, "SELECT day, SUM(seconds) AS seconds, COUNT(DISTINCT device) AS readers "
                        "FROM read_time WHERE day>=? GROUP BY day ORDER BY day",
                     (time.strftime("%Y-%m-%d", time.localtime(time.time() - 6 * 86400)),))
        today = c.execute("SELECT COALESCE(SUM(seconds),0) FROM read_time WHERE day=?",
                          (time.strftime("%Y-%m-%d"),)).fetchone()[0]
    return {"items": items, "today_seconds": today}


@app.get("/api/admin/import/job")
def admin_import_job(job: str = "", x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    j = IMPORT_JOBS.get(job)
    if not j:
        raise HTTPException(404, "任务不存在")
    return j


# ---------------- 1.10.0：全文搜索、作者页、站内提醒、追更、多管理员、审计、批量分类 ----------------

@app.get("/api/search/full")
def search_full(q: str = "", page: int = 0, size: int = 20):
    """全书城正文搜索：命中章节 + 片段，按书聚合顺序返回，点进去直接定位到段落。"""
    kw = (q or "").strip()
    if not kw:
        return {"q": kw, "total": 0, "items": [], "has_more": False}
    size = min(40, max(5, size))
    page = max(0, page)
    like = "%" + kw + "%"
    with db() as c:
        if len(kw) >= 3:
            try:
                ids = [r[0] for r in c.execute(
                    "SELECT f.rowid FROM chapter_fts f JOIN chapters ch ON ch.id=f.rowid "
                    "WHERE chapter_fts MATCH ? ORDER BY f.rowid LIMIT 400",
                    ('"' + kw.replace('"', '""') + '"',)).fetchall()]
            except Exception:
                ids = []
        else:
            ids = []
        if ids:
            qmarks = ",".join("?" * len(ids))
            chs = rows(c, "SELECT ch.id, ch.book_id, ch.idx, ch.title, ch.content, b.title AS book_title, b.author "
                          "FROM chapters ch JOIN books b ON b.id=ch.book_id "
                          "WHERE ch.id IN (" + qmarks + ") AND " + CH_PUB + " AND (" + TEXT_BOOKS.replace("b.", "b.") + ") "
                          "ORDER BY b.views DESC, ch.book_id, ch.idx LIMIT 400", tuple(ids))
        else:
            chs = rows(c, "SELECT ch.id, ch.book_id, ch.idx, ch.title, ch.content, b.title AS book_title, b.author "
                          "FROM chapters ch JOIN books b ON b.id=ch.book_id "
                          "WHERE ch.content LIKE ? AND " + CH_PUB + " AND (" + TEXT_BOOKS + ") "
                          "ORDER BY b.views DESC, ch.book_id, ch.idx LIMIT 200", (like,))
    hits = []
    for ch in chs:
        txt = ch.pop("content", "") or ""
        pos = txt.find(kw)
        if pos < 0:
            continue
        start = max(0, pos - 40)
        snippet = txt[start:pos + len(kw) + 60].replace("\n", " ")
        para = len([x for x in txt[:pos].split("\n") if x.strip()])
        hits.append({"book_id": ch["book_id"], "book_title": ch["book_title"], "author": ch["author"],
                     "chapter_id": ch["id"], "chapter_title": ch["title"], "idx": ch["idx"],
                     "snippet": ("…" if start else "") + snippet + "…", "pos": pos, "para": para})
    total = len(hits)
    paged = hits[page * size:(page + 1) * size]
    return {"q": kw, "total": total, "items": paged, "has_more": (page + 1) * size < total}


@app.get("/api/author")
def author_page(name: str = "", limit: int = 60):
    """作者主页：该作者名下所有公开书 + 统计。"""
    nm = (name or "").strip()
    if not nm:
        raise HTTPException(404, "作者不存在")
    limit = min(100, max(1, limit))
    with db() as c:
        items = rows(c, "SELECT b.id, b.title, b.author, b.cover, b.views, b.status, b.intro, "
                        "(SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count "
                        "FROM books b WHERE " + TEXT_BOOKS + " AND b.author=? ORDER BY b.views DESC LIMIT ?",
                     (nm, limit))
        total_views = c.execute("SELECT COALESCE(SUM(views),0) FROM books WHERE author=?", (nm,)).fetchone()[0]
        total_books = c.execute("SELECT COUNT(*) FROM books WHERE author=?", (nm,)).fetchone()[0]
    return {"name": nm, "total_books": total_books, "total_views": total_views, "items": items}


@app.get("/api/notices")
def notice_list(x_user_token: str = Header(default=""), limit: int = 30):
    """站内提醒（登录用户）：回复、点赞。未登录返回 login=False，前端只显示本地红点。"""
    u = cur_user(x_user_token)
    if not u:
        return {"login": False, "items": [], "unread": 0}
    limit = min(60, max(5, limit))
    with db() as c:
        items = rows(c, "SELECT id, kind, text, book_id, chapter_id, created_at, read_at FROM notices "
                        "WHERE user_id=? ORDER BY id DESC LIMIT ?", (int(u["id"]), limit))
        unread = c.execute("SELECT COUNT(*) FROM notices WHERE user_id=? AND read_at=''",
                           (int(u["id"]),)).fetchone()[0]
    return {"login": True, "items": items, "unread": unread}


@app.post("/api/notices/read")
def notice_read(x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u:
        return {"ok": False, "login": False}
    with db() as c:
        c.execute("UPDATE notices SET read_at=? WHERE user_id=? AND read_at=''", (now(), int(u["id"])))
    return {"ok": True}


class FollowIn(BaseModel):
    book: int = 0
    last_ch: int = 0


@app.post("/api/follow")
def follow_set(body: FollowIn, x_user_token: str = Header(default="")):
    """追更：登录用户把书架里每本书的最新章节记到服务端，有更新时提醒。"""
    u = cur_user(x_user_token)
    if not u or not body.book:
        return {"ok": False, "login": bool(u)}
    with db() as c:
        c.execute("INSERT INTO follows(user_id,book_id,last_ch,updated_at) VALUES(?,?,?,?) "
                  "ON CONFLICT(user_id,book_id) DO UPDATE SET last_ch=MAX(last_ch,?), updated_at=?",
                  (int(u["id"]), body.book, body.last_ch or 0, now(), body.last_ch or 0, now()))
    return {"ok": True}


@app.get("/api/follow/updates")
def follow_updates(x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u:
        return {"login": False, "items": [], "count": 0}
    with db() as c:
        items = rows(c, "SELECT f.book_id, b.title, b.cover, f.last_ch, "
                        "(SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) AS chapter_count, "
                        "(SELECT MAX(id) FROM chapters WHERE book_id=b.id) AS newest_ch "
                        "FROM follows f JOIN books b ON b.id=f.book_id WHERE f.user_id=? "
                        "AND (SELECT COUNT(*) FROM chapters WHERE book_id=b.id AND COALESCE(status,1)=1 AND (COALESCE(publish_at,'')='' OR publish_at<=datetime('now','localtime'))) > f.last_ch "
                        "ORDER BY b.id DESC LIMIT 60", (int(u["id"]),))
    return {"login": True, "items": items, "count": len(items)}


@app.post("/api/admin/sub-login")
def admin_sub_login(body: LoginIn, request: Request):
    """二级管理员登录：编辑权限只能改内容，不能删书/恢复备份。"""
    ip = client_ip(request) or "?"
    with db() as c:
        n = c.execute("SELECT COUNT(*) FROM login_fail WHERE ip=? AND ts>?", (ip, time.time() - 600)).fetchone()[0]
        if n >= 5:
            raise HTTPException(429, "密码错误次数过多，请 10 分钟后再试")
        r = c.execute("SELECT * FROM sub_admins WHERE name=? AND enabled=1", ((body.username or "").strip(),)).fetchone()
        pwd = (body.password or "")
        if not r or not r["pwd_hash"]:
            c.execute("INSERT INTO login_fail(ip, ts) VALUES(?,?)", (ip, time.time()))
            c.commit()
            raise HTTPException(401, "账号或密码错误")
        if not hmac.compare_digest(hash_pwd(r["name"], pwd), r["pwd_hash"]):
            c.execute("INSERT INTO login_fail(ip, ts) VALUES(?,?)", (ip, time.time()))
            c.commit()
            raise HTTPException(401, "账号或密码错误")
        c.execute("DELETE FROM login_fail WHERE ip=?", (ip,))
        sig = hmac.new(OWNER_SECRET, ("sub|%d|%s" % (r["id"], hashlib.sha1((r["pwd_hash"] + r["role"]).encode()).hexdigest())).encode(), hashlib.sha256).hexdigest()
    return {"token": "sub:%d:%s" % (r["id"], sig), "role": r["role"], "name": r["name"]}


@app.get("/api/admin/admins")
def admin_sub_list(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    with db() as c:
        return {"items": rows(c, "SELECT id, name, role, enabled, created_at FROM sub_admins ORDER BY id")}


class SubAdminIn(BaseModel):
    name: str = ""
    password: str = ""
    role: str = "editor"


@app.post("/api/admin/admins")
def admin_sub_add(body: SubAdminIn, request: Request, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    name = (body.name or "").strip()[:20]
    if len(name) < 2 or len(body.password or "") < 8:
        raise HTTPException(400, "账号至少 2 位、密码至少 8 位")
    role = "owner" if body.role == "owner" else "editor"
    with db() as c:
        try:
            c.execute("INSERT INTO sub_admins(name,pwd_hash,role,enabled,created_at) VALUES(?,?,?,1,?)",
                      (name, hash_pwd(name, body.password), role, now()))
        except sqlite3.IntegrityError:
            raise HTTPException(400, "账号已存在")
    audit(request, "新增管理员", name)
    return {"ok": True}


@app.delete("/api/admin/admins/{sid}")
def admin_sub_del(sid: int, request: Request, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    with db() as c:
        c.execute("DELETE FROM sub_admins WHERE id=?", (sid,))
    audit(request, "删除管理员", str(sid))
    return {"ok": True}


@app.get("/api/admin/audit")
def admin_audit(x_admin_token: str = Header(default=""), limit: int = 100):
    require_admin(x_admin_token, "owner")
    limit = min(300, max(10, limit))
    with db() as c:
        return {"items": rows(c, "SELECT id, actor, action, target, ip, created_at FROM audit_log ORDER BY id DESC LIMIT ?",
                              (limit,))}


@app.post("/api/admin/books/batch-cat")
def admin_batch_cat(body: dict, request: Request, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    ids = [int(x) for x in (body.get("ids") or [])][:500]
    cat = int(body.get("category_id") or 0)
    if not ids:
        raise HTTPException(400, "没选书")
    with db() as c:
        c.executemany("UPDATE books SET category_id=? WHERE id=?", [(cat, i) for i in ids])
    _CACHE.clear()
    audit(request, "批量改分类", "%d 本 → %d" % (len(ids), cat))
    return {"ok": True, "count": len(ids)}


@app.get("/api/admin/books/{book_id}/stats")
def admin_book_stats(book_id: int, x_admin_token: str = Header(default="")):
    """单书数据：在读、评论、阅读时长、读完率（按最后章节近似）。"""
    require_admin(x_admin_token)
    with db() as c:
        b = c.execute("SELECT id, title, views, status FROM books WHERE id=?", (book_id,)).fetchone()
        if not b:
            raise HTTPException(404, "书籍不存在")
        chapters = c.execute("SELECT COUNT(*) FROM chapters WHERE book_id=?", (book_id,)).fetchone()[0]
        comments = c.execute("SELECT COUNT(*) FROM comments WHERE book_id=? AND status=1", (book_id,)).fetchone()[0]
        readers = c.execute("SELECT COUNT(DISTINCT device) FROM user_state WHERE book_id=?", (book_id,)).fetchone()[0]
        secs = c.execute("SELECT COALESCE(SUM(seconds),0) FROM read_time WHERE book_id=?", (book_id,)).fetchone()[0]
        done = c.execute("SELECT COUNT(*) FROM user_state s WHERE s.book_id=? AND s.last_ch>=("
                         "SELECT MAX(id) FROM chapters WHERE book_id=?)", (book_id, book_id)).fetchone()[0]
    rate = round((done / readers) * 100, 1) if readers else 0
    return {"book": dict(b), "chapters": chapters, "comments": comments, "readers": readers,
            "read_minutes": round(secs / 60), "finish_rate": rate}


# ---------------- 1.11.0：定时发布/批量上下架/CSV 导出/标签专题/书架云同步 ----------------

@app.post("/api/admin/books/batch-status")
def admin_batch_status(body: dict, request: Request, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    ids = [int(x) for x in (body.get("ids") or [])][:500]
    st = body.get("status") or "连载"
    if not ids:
        raise HTTPException(400, "没选书")
    with db() as c:
        c.executemany("UPDATE books SET status=? WHERE id=?", [(st, i) for i in ids])
    _CACHE.clear()
    audit(request, "批量改状态", "%d 本 → %s" % (len(ids), st))
    return {"ok": True, "count": len(ids)}


@app.post("/api/admin/books/batch-public")
def admin_batch_public(body: dict, request: Request, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    ids = [int(x) for x in (body.get("ids") or [])][:500]
    if not ids:
        raise HTTPException(400, "没选书")
    pub = 1 if int(body.get("public") or 0) else 0
    with db() as c:
        c.executemany("UPDATE books SET public=? WHERE id=?", [(pub, i) for i in ids])
    _CACHE.clear()
    audit(request, "批量上下架", "%d 本 → public=%d" % (len(ids), pub))
    return {"ok": True, "count": len(ids)}


@app.post("/api/admin/books/batch-del")
def admin_books_batch_del(body: dict, request: Request, x_admin_token: str = Header(default=""),
                          x_admin_pwd: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    # 危险操作：一次密码确认即可批量删除，不再逐本重复验证
    if not verify_admin_password(x_admin_pwd or ""):
        raise HTTPException(403, "请再次输入后台密码确认删除")
    ids = [int(x) for x in (body.get("ids") or [])][:500]
    if not ids:
        raise HTTPException(400, "没选书")
    with db() as c:
        c.executemany("DELETE FROM chapters WHERE book_id=?", [(i,) for i in ids])
        c.executemany("DELETE FROM books WHERE id=?", [(i,) for i in ids])
    _CACHE.clear()
    audit(request, "批量删除书籍", str(len(ids)))
    return {"ok": True, "count": len(ids)}


@app.post("/api/admin/chapters/batch-del")
def admin_chapters_batch_del(body: dict, request: Request, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    ids = [int(x) for x in (body.get("ids") or [])][:500]
    if not ids:
        raise HTTPException(400, "没选章节")
    with db() as c:
        c.executemany("DELETE FROM chapters WHERE id=?", [(i,) for i in ids])
    invalidate_book_cache()
    audit(request, "批量删章节", str(len(ids)))
    return {"ok": True, "count": len(ids)}


def _csv_response(header, lines, name):
    body = "\ufeff" + ",".join(header) + "\n" + "\n".join(lines)
    return Response(content=body, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=%s.csv" % name})


@app.get("/api/admin/export/comments.csv")
def export_comments(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    with db() as c:
        items = rows(c, "SELECT c.id, b.title, c.chapter_id, c.nickname, c.content, c.likes, c.status, c.created_at "
                        "FROM comments c LEFT JOIN books b ON b.id=c.book_id ORDER BY c.id DESC LIMIT 5000")
    esc = lambda v: '"' + str(v == None and "" or v).replace('"', '""') + '"'
    lines = [",".join(esc(x[k]) for k in ("id", "title", "chapter_id", "nickname", "content", "likes", "status", "created_at"))
             for x in items]
    return _csv_response(["ID", "书籍", "章节ID", "昵称", "内容", "赞", "状态", "时间"], lines, "comments")


@app.get("/api/admin/export/readtime.csv")
def export_readtime(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    with db() as c:
        items = rows(c, "SELECT t.day, b.title, t.device, t.seconds FROM read_time t "
                        "LEFT JOIN books b ON b.id=t.book_id ORDER BY t.day DESC, t.seconds DESC LIMIT 5000")
    esc = lambda v: '"' + str(v == None and "" or v).replace('"', '""') + '"'
    lines = [",".join(esc(x[k]) for k in ("day", "title", "device", "seconds")) for x in items]
    return _csv_response(["日期", "书籍", "设备", "秒数"], lines, "readtime")


@app.get("/api/tag")
def tag_page(name: str = "", page: int = 1, size: int = 20):
    """标签专题页：按标签聚合书籍。"""
    raw = (name or "").strip()
    if not raw:
        raise HTTPException(404, "标签不存在")
    names = [x.strip() for x in re.split(r"[+,，]", raw) if x.strip()][:4]
    size = min(40, max(5, size)); page = max(1, page)
    where = "(" + TEXT_BOOKS + ")"
    params = []
    for n in names:
        where += " AND (' '||replace(replace(b.tags,',',' '),'，',' ')||' ') LIKE ?"
        params.append("% " + n + " %")
    with db() as c:
        total = c.execute("SELECT COUNT(*) FROM books b WHERE " + where, params).fetchone()[0]
        items = rows(c, "SELECT b.* FROM books b WHERE " + where + " ORDER BY b.views DESC LIMIT ? OFFSET ?",
                     params + [size, (page - 1) * size])
    return {"name": "+".join(names), "names": names, "total": total, "items": items}


@app.get("/api/tags")
def tags_cloud(limit: int = 30):
    """热门标签：从 books.tags 里拆开统计。"""
    limit = min(60, max(5, limit))
    with db() as c:
        raw = c.execute("SELECT tags FROM books WHERE COALESCE(tags,'')<>''").fetchall()
    cnt = {}
    for r in raw:
        tg = (r["tags"] or "").strip()
        names = []
        if tg.startswith("["):
            try:
                names = [str(x) for x in json.loads(tg)]
            except Exception:
                names = []
        else:
            names = re.split(r"[,\s，]+", tg)
        for t in names:
            t = t.strip().strip('"')
            if t:
                cnt[t] = cnt.get(t, 0) + 1
    arr = sorted(cnt.items(), key=lambda x: -x[1])[:limit]
    return {"items": [{"name": k, "count": v} for k, v in arr]}


class ShelfIn(BaseModel):
    items: list = []


@app.get("/api/shelf")
def shelf_cloud_get(x_user_token: str = Header(default="")):
    u = cur_user(x_user_token)
    if not u:
        return {"login": False, "items": []}
    with db() as c:
        items = rows(c, "SELECT book_id AS id, title, author, cover, chapter_count, status, updated_at "
                        "FROM shelf_cloud WHERE user_id=? ORDER BY updated_at DESC LIMIT 500", (int(u["id"]),))
    return {"login": True, "items": items}


@app.post("/api/shelf")
def shelf_cloud_put(body: ShelfIn, x_user_token: str = Header(default="")):
    """书架云同步：整本覆盖式写入（最多 500 本），换手机登录后自动合并。"""
    u = cur_user(x_user_token)
    if not u:
        return {"ok": False, "login": False}
    rows_in = [x for x in (body.items or []) if isinstance(x, dict) and x.get("id")][:500]
    with db() as c:
        c.execute("DELETE FROM shelf_cloud WHERE user_id=?", (int(u["id"]),))
        for x in rows_in:
            c.execute("INSERT OR REPLACE INTO shelf_cloud(user_id,book_id,title,author,cover,chapter_count,status,updated_at) "
                      "VALUES(?,?,?,?,?,?,?,?)",
                      (int(u["id"]), int(x.get("id")), str(x.get("title") or "")[:80], str(x.get("author") or "")[:40],
                       str(x.get("cover") or "")[:300], int(x.get("chapter_count") or 0), str(x.get("status") or "")[:10], now()))
    return {"ok": True, "count": len(rows_in)}


# ---------------- 1.12.0：备份/封面库/留存漏斗/多标签 ----------------
BACKUP_DIR = DATA_DIR / "backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)


def _backup_crypt(data: bytes, pwd: str, decrypt: bool = False) -> bytes:
    """用 openssl AES-256-CBC + PBKDF2 加解密备份，密码不落命令行参数。"""
    args = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-md", "sha256",
            "-pass", "env:NSBK_PWD"] + (["-d"] if decrypt else [])
    env = dict(os.environ, NSBK_PWD=pwd or "")
    p = subprocess.run(args, input=data, capture_output=True, env=env)
    if p.returncode != 0:
        raise ValueError((p.stderr or b"").decode("utf-8", "ignore")[:200] or "加解密失败")
    return p.stdout


def make_backup(tag="auto", encrypt=True):
    """整站备份：SQLite 在线快照 + uploads 封面，zip 后再用后台密码加密。"""
    name = "backup-%s-%s.zip%s" % (time.strftime("%Y%m%d-%H%M%S"), tag,
                                    ".enc" if encrypt else "")
    dst = BACKUP_DIR / name
    tmp = BACKUP_DIR / ("tmp-%d.db" % int(time.time() * 1000))
    src = sqlite3.connect(str(DB_PATH), timeout=20)
    tgt = sqlite3.connect(str(tmp))
    try:
        src.backup(tgt)
    finally:
        tgt.close(); src.close()
    try:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            z.write(str(tmp), "app.db")
            for f in sorted(UPLOAD_DIR.rglob("*")):
                if f.is_file():
                    z.write(str(f), "uploads/" + f.relative_to(UPLOAD_DIR).as_posix())
        raw = buf.getvalue()
        if encrypt:
            raw = _backup_crypt(raw, admin_password())
        dst.write_bytes(raw)
    finally:
        try: tmp.unlink()
        except Exception: pass
    try:
        with db() as c:
            c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('backup_last_at',?)", (now(),))
    except Exception:
        pass
    # 只保留最近 14 份
    olds = sorted(list(BACKUP_DIR.glob("backup-*.zip*")) + list(BACKUP_DIR.glob("backup-*.db")),
                  key=lambda p: p.stat().st_mtime, reverse=True)
    for p in olds[14:]:
        try: p.unlink()
        except Exception: pass
    return name


@app.post("/api/admin/backups")
def admin_backup_now(request: Request, encrypt: bool = True, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    name = make_backup("manual", encrypt=encrypt)
    audit(request, "手动备份", name)
    return {"ok": True, "name": name}


@app.get("/api/admin/backups")
def admin_backups(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    items = []
    for p in sorted(list(BACKUP_DIR.glob("backup-*.zip*")) + list(BACKUP_DIR.glob("backup-*.db")) + list(BACKUP_DIR.glob("delta-*.sql")),
                    key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        items.append({"name": p.name, "size": st.st_size,
                      "kind": "delta" if p.suffix == ".sql" else (
                          "enc" if p.name.endswith(".enc") else ("full" if p.suffix == ".zip" else "legacy")),
                      "at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime))})
    return {"items": items}


@app.delete("/api/admin/backups/{name}")
def admin_backup_delete(name: str, request: Request, x_admin_token: str = Header(default="")):
    """删除指定备份文件，只动备份目录，不影响当前站点数据。"""
    require_admin(x_admin_token, "owner")
    p = BACKUP_DIR / Path(name).name
    if not p.is_file() or not p.name.startswith(("backup-", "delta-")):
        raise HTTPException(404, "备份不存在")
    p.unlink()
    audit(request, "删除备份", p.name)
    return {"ok": True, "name": p.name}


@app.get("/api/admin/backups/{name}")
def admin_backup_download(name: str, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token, "owner")
    p = BACKUP_DIR / Path(name).name
    if not p.exists():
        raise HTTPException(404, "备份不存在")
    return FileResponse(str(p), filename=p.name)


@app.post("/api/admin/backups/{name}/restore")
def admin_backup_restore(name: str, request: Request, x_admin_token: str = Header(default="")):
    """一键恢复：.db 走 SQLite backup 覆盖整库，.sql 走增量回放。"""
    require_admin(x_admin_token, "owner")
    p = BACKUP_DIR / Path(name).name
    if not p.exists():
        raise HTTPException(404, "备份不存在")
    global _RESTORING
    _RESTORING = True
    try:
        # 恢复前先做一份当前整站快照，误恢复可回退
        try: make_backup("before-restore")
        except Exception: pass
        if p.suffix.lower() == ".sql":
            with db() as c:
                c.execute("PRAGMA busy_timeout=8000")
                for stmt in p.read_text(encoding="utf-8").split(";"):
                    line = "\n".join(x for x in stmt.splitlines() if not x.strip().startswith("--")).strip()
                    if line:
                        c.execute(line)
        elif p.suffix.lower() in (".zip", ".enc"):
            if p.name.endswith(".enc"):
                try:
                    raw = _backup_crypt(p.read_bytes(), admin_password(), decrypt=True)
                except Exception:
                    raise HTTPException(400, "解密失败：这份备份不是用当前后台密码加密的")
            else:
                raw = p.read_bytes()
            z = zipfile.ZipFile(io.BytesIO(raw))
            tmp = BACKUP_DIR / ("restore-%d.db" % int(time.time() * 1000))
            tmp.write_bytes(z.read("app.db"))
            src = sqlite3.connect(str(tmp), timeout=20)
            with db() as c:
                src.backup(c)
            src.close()
            try: tmp.unlink()
            except Exception: pass
            for n in z.namelist():
                if n.startswith("uploads/") and not n.endswith("/"):
                    (UPLOAD_DIR / Path(n).name).write_bytes(z.read(n))
        else:
            src = sqlite3.connect(str(p), timeout=20)
            with db() as c:
                src.backup(c)
            src.close()
    finally:
        _RESTORING = False
    _CACHE.clear()
    audit(request, "恢复备份", name)
    return {"ok": True, "name": name}


def cleanup_old_data():
    """1.14.0：定期清理过期行为数据 + TTS/封面缓存 + WAL checkpoint，避免库和磁盘无限膨胀。"""
    now_ts = time.time()
    day_365 = time.strftime("%Y-%m-%d", time.localtime(now_ts - 365 * 86400))
    day_180 = time.strftime("%Y-%m-%d", time.localtime(now_ts - 180 * 86400))
    try:
        with db() as c:
            c.execute("DELETE FROM audit_log WHERE created_at<?",
                      (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now_ts - 180 * 86400)),))
            c.execute("DELETE FROM read_time WHERE day<?", (day_365,))
            c.execute("DELETE FROM search_log WHERE ts<?", (now_ts - 90 * 86400,))
            c.execute("DELETE FROM events WHERE day<?", (day_180,))
            c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except Exception:
        pass
    # TTS 缓存最多 2000 个文件，超了删最旧的
    try:
        files = sorted([p for p in TTS_DIR.glob("*") if p.is_file()], key=lambda p: p.stat().st_mtime, reverse=True)
        for p in files[2000:]:
            p.unlink()
    except Exception:
        pass


def _daily_backup_loop():
    while True:
        try:
            today = time.strftime("%Y%m%d")
            got = any(p.name.startswith("backup-" + today)
                      for p in list(BACKUP_DIR.glob("backup-*.zip*")) + list(BACKUP_DIR.glob("backup-*.db")))
            if not got:
                make_backup("daily")
            cleanup_old_data()
        except Exception:
            pass
        time.sleep(1800)


BACKUP_THREAD = None


def start_backup_thread():
    global BACKUP_THREAD
    if BACKUP_THREAD and BACKUP_THREAD.is_alive():
        return
    BACKUP_THREAD = threading.Thread(target=_daily_backup_loop, daemon=True)
    BACKUP_THREAD.start()


from features import router as _feature_router  # 1.15.0 拆分出的扩展路由
app.include_router(_feature_router)


# ---------------- 静态页面 ---------------------------

app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


@app.get("/")
def index_page():
    # 每次发版给静态资源换版本号，避免手机 WebView 用旧缓存
    html = (BASE / "static" / "index.html").read_text(encoding="utf-8")
    html = html.replace("__VER__", APP_VERSION)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/admin")
def admin_page():
    html = (BASE / "static" / "admin.html").read_text(encoding="utf-8")
    html = html.replace("__VER__", APP_VERSION)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})

