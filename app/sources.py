"""Legado/阅读书源适配器（受控版）。

只解析规则可静态执行的源；含 JS 的源会导入但标记为 unsupported，不参与搜索。
手机端、后台都只通过本模块访问源站，统一做超时、限流、SSRF 校验和缓存。
"""
from __future__ import annotations

import ast
import hashlib
import html
import ipaddress
import json
import os
import re
import socket
import sqlite3
import time
import urllib.parse
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
DB_PATH = DATA_DIR / "app.db"
UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"
MAX_BYTES = 2 * 1024 * 1024


def _conn():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(DB_PATH), timeout=15)
    c.row_factory = sqlite3.Row
    return c


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def init_sources() -> None:
    with _conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS book_sources(
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              source_key TEXT NOT NULL UNIQUE,
              name TEXT NOT NULL,
              base_url TEXT NOT NULL DEFAULT '',
              raw_json TEXT NOT NULL DEFAULT '',
              supported INTEGER NOT NULL DEFAULT 0,
              enabled INTEGER NOT NULL DEFAULT 0,
              last_error TEXT NOT NULL DEFAULT '',
              created_at TEXT NOT NULL DEFAULT '',
              updated_at TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS ix_book_sources_enabled ON book_sources(enabled, supported);
            CREATE TABLE IF NOT EXISTS source_score(
              source_id INTEGER PRIMARY KEY,
              fail_count INTEGER NOT NULL DEFAULT 0,
              ok_count INTEGER NOT NULL DEFAULT 0,
              last_ok TEXT NOT NULL DEFAULT '',
              last_try TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS source_cache(
              key TEXT PRIMARY KEY,
              data TEXT NOT NULL,
              ts REAL NOT NULL
            );
            """
        )
        c.commit()


def _is_js(v: Any) -> bool:
    if isinstance(v, dict):
        return any(_is_js(x) for x in v.values())
    if isinstance(v, list):
        return any(_is_js(x) for x in v)
    s = str(v or "")
    if not s:
        return False
    return ("<js>" in s or "@js:" in s or re.search(r"\bjava\.", s) is not None
            or re.search(r"\bcookie\.", s) is not None
            or re.search(r"\bsource\.", s) is not None
            or re.search(r"\beval\(", s) is not None)


BAD_SOURCE_WORDS = ("红人小说", "色情小说", "成人小说", "18禁", "情色小说", "禁书网")


def _source_supported(src: dict) -> bool:
    name = str(src.get("bookSourceName") or "")
    blob = name.lower()
    if any(w.lower() in blob for w in BAD_SOURCE_WORDS):
        return False
    for k in ("searchUrl", "ruleSearch", "ruleBookInfo", "ruleToc", "ruleContent"):
        if _is_js(src.get(k)):
            return False
    if not (src.get("searchUrl") or "").strip():
        return False
    if not isinstance(src.get("ruleSearch"), dict) or not src["ruleSearch"].get("bookList"):
        return False
    return True


RULES_VER = "2"


def refresh_supported() -> int:
    """按当前规则重算书源可用性；规则版本升级时把可用源重新启用一次（修复旧版本误杀）。"""
    init_sources()
    n = 0
    with _conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS source_meta(k TEXT PRIMARY KEY, v TEXT NOT NULL DEFAULT '')")
        row = c.execute("SELECT v FROM source_meta WHERE k='rules_ver'").fetchone()
        force = (not row) or str(row["v"] or "") != RULES_VER
        rows = c.execute("SELECT id, supported, enabled, raw_json FROM book_sources").fetchall()
        for r in rows:
            try:
                src = json.loads(r["raw_json"] or "{}")
            except Exception:
                src = {}
            ok = 1 if _source_supported(src) else 0
            was = int(r["supported"] or 0)
            on = int(r["enabled"] or 0)
            if ok == 0:
                if was or on:
                    n += 1
                c.execute("UPDATE book_sources SET supported=0, enabled=0 WHERE id=?", (r["id"],))
            elif was == 0 or (force and on == 0):
                n += 1
                c.execute("UPDATE book_sources SET supported=1, enabled=1 WHERE id=?", (r["id"],))
        if force:
            c.execute("INSERT OR REPLACE INTO source_meta(k,v) VALUES('rules_ver',?)", (RULES_VER,))
        c.commit()
    return n


def _clean_base(url: str) -> str:
    return (url or "").split("##", 1)[0].strip().rstrip("/#")


def _source_key(src: dict) -> str:
    raw = (_clean_base(src.get("bookSourceUrl") or "") + "|" + str(src.get("bookSourceName") or ""))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def seed_if_empty() -> dict:
    """首次启动自动载入内置书源；已有书源时绝不覆盖用户导入。"""
    if os.environ.get("SOURCE_SEED", "").strip().lower() not in ("1", "true", "yes", "on"):
        return {"seeded": 0}
    try:
        init_sources()
        with _conn() as c:
            n = c.execute("SELECT COUNT(*) FROM book_sources").fetchone()[0]
        if n:
            return {"seeded": 0}
        f = Path(__file__).resolve().parent / "seed_sources.json"
        if not f.exists():
            return {"seeded": 0}
        data = json.loads(f.read_text("utf-8"))
        r = import_sources(data if isinstance(data, list) else [])
        r["seeded"] = r.get("total", 0)
        return r
    except Exception:
        return {"seeded": 0}


def import_sources(items: list[dict]) -> dict:
    init_sources()
    added = updated = supported = 0
    with _conn() as c:
        for src in items:
            if not isinstance(src, dict) or not src.get("bookSourceName"):
                continue
            key = _source_key(src)
            ok = 1 if _source_supported(src) else 0
            name = str(src.get("bookSourceName") or "").strip()[:120]
            base = _clean_base(str(src.get("bookSourceUrl") or ""))
            raw = json.dumps(src, ensure_ascii=False)
            row = c.execute("SELECT id, supported FROM book_sources WHERE source_key=?", (key,)).fetchone()
            if row:
                c.execute(
                    "UPDATE book_sources SET name=?,base_url=?,raw_json=?,supported=?,updated_at=? WHERE source_key=?",
                    (name, base, raw, ok, _now(), key),
                )
                updated += 1
            else:
                c.execute(
                    "INSERT INTO book_sources(source_key,name,base_url,raw_json,supported,enabled,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (key, name, base, raw, ok, ok, _now(), _now()),
                )
                added += 1
            supported += ok
        c.commit()
    return {"added": added, "updated": updated, "supported": supported, "total": len(items)}


def list_sources() -> list[dict]:
    init_sources()
    with _conn() as c:
        rows = c.execute(
            "SELECT s.id,s.source_key,s.name,s.base_url,s.supported,s.enabled,s.last_error,s.updated_at,"
            "COALESCE(sc.fail_count,0) AS fail_count, COALESCE(sc.last_ok,'') AS last_ok "
            "FROM book_sources s LEFT JOIN source_score sc ON sc.source_id=s.id ORDER BY s.id"
        ).fetchall()
    return [dict(r) for r in rows]


def toggle_source(sid: int, enabled: bool) -> bool:
    with _conn() as c:
        c.execute("UPDATE book_sources SET enabled=?,updated_at=? WHERE id=?", (1 if enabled else 0, _now(), sid))
        c.commit()
    return True


def delete_source(sid: int) -> None:
    with _conn() as c:
        c.execute("DELETE FROM book_sources WHERE id=?", (sid,))
        c.execute("DELETE FROM source_score WHERE source_id=?", (sid,))
        c.commit()


def enable_all(only_supported: bool = True) -> int:
    """重新启用被自动降权的书源，并清零失败计数。"""
    init_sources()
    with _conn() as c:
        where = "WHERE supported=1" if only_supported else ""
        rows = c.execute("SELECT id FROM book_sources " + where).fetchall()
        ids = [r["id"] for r in rows]
        c.executemany("UPDATE book_sources SET enabled=1, last_error='' WHERE id=?", [(i,) for i in ids])
        c.executemany("DELETE FROM source_score WHERE source_id=?", [(i,) for i in ids])
        c.commit()
    return len(ids)


def _get_source(sid: int) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM book_sources WHERE id=?", (sid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    try:
        d["raw"] = json.loads(d.get("raw_json") or "{}")
    except Exception:
        d["raw"] = {}
    return d


def _cache_get(key: str, ttl: int) -> Any:
    try:
        with _conn() as c:
            r = c.execute("SELECT data,ts FROM source_cache WHERE key=?", (key,)).fetchone()
        if r and time.time() - float(r["ts"] or 0) <= ttl:
            return json.loads(r["data"])
    except Exception:
        pass
    return None


def _cache_set(key: str, data: Any) -> None:
    try:
        with _conn() as c:
            c.execute("INSERT OR REPLACE INTO source_cache(key,data,ts) VALUES(?,?,?)",
                      (key, json.dumps(data, ensure_ascii=False), time.time()))
            c.commit()
    except Exception:
        pass


_DNS_CACHE: dict[str, tuple[bool, float]] = {}
_DNS_PUBLIC = tuple(x for x in (os.environ.get("SOURCE_DNS", "223.5.5.5,119.29.29.29").split(",")) if x.strip())
_DNS_PATCHED = False


def _dns_query_a(host: str, server: str, timeout: float = 3.0) -> list[str]:
    """极简 DNS 查询（A 记录），仅在系统 DNS 解析失败时兜底。"""
    import random
    import struct
    tid = random.randint(0, 0xFFFF)
    q = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    for part in host.split("."):
        b = part.encode("idna")[:63]
        q += bytes([len(b)]) + b
    q += b"\x00" + struct.pack(">HH", 1, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(q, (server, 53))
        data, _ = s.recvfrom(4096)
    finally:
        s.close()
    if len(data) < 12 or data[:2] != q[:2]:
        return []
    ancount = struct.unpack(">H", data[6:8])[0]
    pos = 12
    # 跳过 question
    while pos < len(data) and data[pos] != 0:
        if data[pos] & 0xC0:
            pos += 2
            break
        pos += data[pos] + 1
    else:
        pos += 1
    pos += 4
    ips = []
    for _ in range(ancount):
        if pos >= len(data):
            break
        if data[pos] & 0xC0:
            pos += 2
        else:
            while pos < len(data) and data[pos] != 0:
                pos += data[pos] + 1
            pos += 1
        if pos + 10 > len(data):
            break
        rtype, _rclass, _ttl, rdlen = struct.unpack(">HHIH", data[pos:pos + 10])
        pos += 10
        rdata = data[pos:pos + rdlen]
        pos += rdlen
        if rtype == 1 and rdlen == 4:
            ips.append(".".join(str(b) for b in rdata))
    return ips


_IP_CACHE: dict[str, tuple[list[str], float]] = {}


def resolve_host(host: str, timeout: float = 2.0) -> list[str]:
    """解析域名：优先公共 DNS（超时可控），失败再退回系统解析，结果缓存 5 分钟。"""
    host = (host or "").strip().lower()
    if not host:
        return []
    try:
        ipaddress.ip_address(host)
        return [host]
    except ValueError:
        pass
    hit = _IP_CACHE.get(host)
    if hit and time.time() - hit[1] < 300:
        return hit[0]
    ips: list[str] = []
    for srv in _DNS_PUBLIC:
        try:
            ips = _dns_query_a(host, srv.strip(), timeout)
            if ips:
                break
        except Exception:
            continue
    if not ips:
        try:
            ips = [x[4][0] for x in socket.getaddrinfo(host, None)]
        except Exception:
            ips = []
    _IP_CACHE[host] = (ips, time.time())
    return ips


def install_dns_fallback() -> None:
    """系统 DNS 解析失败时用公共 DNS 兜底，解决容器 Name or service not known。"""
    global _DNS_PATCHED
    if _DNS_PATCHED:
        return
    _DNS_PATCHED = True
    orig = socket.getaddrinfo

    def patched(host, port, family=0, type=0, proto=0, flags=0, *a, **kw):
        try:
            return orig(host, port, family, type, proto, flags)
        except socket.gaierror:
            if not host or str(host).replace(".", "").isdigit():
                raise
            ips = resolve_host(str(host))
            if not ips:
                raise
            out = []
            for ip in ips:
                try:
                    fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
                    out.append((fam, socket.SOCK_STREAM, 6, "", (ip, port if port is not None else 0)))
                except Exception:
                    continue
            if not out:
                raise
            return out

    socket.getaddrinfo = patched


def _quick_resolve(host: str, timeout: float = 1.5) -> list[str]:
    """只查公共 DNS，不做系统解析兜底——预检必须快且可控。"""
    for srv in _DNS_PUBLIC:
        try:
            ips = _dns_query_a(host, srv.strip(), timeout)
            if ips:
                return ips
        except Exception:
            continue
    return []


def dns_ready(host: str, timeout: float = 1.5, ttl: float = 300.0) -> bool:
    """快速判断域名能否解析；结果缓存 5 分钟，避免每次搜索都等系统级超时。"""
    host = (host or "").strip().lower()
    if not host:
        return False
    hit = _DNS_CACHE.get(host)
    if hit and time.time() - hit[1] < ttl:
        return hit[0]
    try:
        ipaddress.ip_address(host)
        ok = True
    except ValueError:
        ok = bool(_quick_resolve(host, timeout))
    _DNS_CACHE[host] = (ok, time.time())
    return ok


def _host_of(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except Exception:
        return ""


def _score_record(sid: int, ok: bool, err: str = "") -> None:
    """记录书源健康度：成功的优先复用，连续失败的自动降权直至停用。"""
    try:
        with _conn() as c:
            row = c.execute("SELECT fail_count FROM source_score WHERE source_id=?", (sid,)).fetchone()
            fail = int(row["fail_count"] or 0) if row else 0
            if ok:
                c.execute(
                    "INSERT INTO source_score(source_id,fail_count,ok_count,last_ok,last_try) VALUES(?,?,?,?,?) "
                    "ON CONFLICT(source_id) DO UPDATE SET fail_count=0, ok_count=ok_count+1, last_ok=excluded.last_ok, last_try=excluded.last_try",
                    (sid, 0, 1, _now(), _now()),
                )
                c.execute("UPDATE book_sources SET last_error='' WHERE id=?", (sid,))
            else:
                fail += 1
                c.execute(
                    "INSERT INTO source_score(source_id,fail_count,ok_count,last_try) VALUES(?,?,?,?) "
                    "ON CONFLICT(source_id) DO UPDATE SET fail_count=excluded.fail_count, last_try=excluded.last_try",
                    (sid, fail, 0, _now()),
                )
                c.execute("UPDATE book_sources SET last_error=? WHERE id=?", (str(err or "")[:160], sid))
                if fail >= 8:
                    c.execute("UPDATE book_sources SET enabled=0 WHERE id=?", (sid,))
            c.commit()
    except Exception:
        pass


def _safe_url(url: str, base: str = "") -> str:
    u = urllib.parse.urljoin(base or "", (url or "").strip())
    p = urllib.parse.urlparse(u)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("只允许 http/https 地址")
    host = p.hostname.strip().lower()
    try:
        if ipaddress.ip_address(host).is_private or ipaddress.ip_address(host).is_loopback:
            raise ValueError("不能访问内网/本机地址")
    except ValueError as e:
        if "内网" in str(e):
            raise
        # 域名：解析一次，拒绝私网解析结果，降低 SSRF 风险
        try:
            for ip in resolve_host(host, timeout=3.0)[:4]:
                if ipaddress.ip_address(ip).is_private or ipaddress.ip_address(ip).is_loopback:
                    raise ValueError("不能访问内网/本机地址")
        except ValueError as e:
            if "内网" in str(e):
                raise
        except Exception:
            # 解析失败交给下层请求抛出更明确的网络错误
            pass
    # 中文路径/参数必须转义，urllib 不会自动处理
    return urllib.parse.quote(u, safe=":/?#[]@!$&'()*+,;=%~")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        newurl = _safe_url(newurl, req.full_url)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_SafeRedirect())


def _decode(body: bytes, charset: str, ctype: str) -> str:
    guesses = [charset]
    m = re.search(r"charset=([^\s;]+)", ctype or "", re.I)
    if m:
        guesses.append(m.group(1))
    head = body[:300].decode("ascii", "ignore")
    m = re.search(r'charset=["\']?([^\s"\'>]+)', head, re.I)
    if m:
        guesses.append(m.group(1))
    guesses += ["utf-8", "gb18030", "gbk"]
    for g in guesses:
        if not g:
            continue
        try:
            return body.decode(g, errors="replace")
        except Exception:
            continue
    return body.decode("utf-8", errors="replace")


def _headers(src: dict) -> dict:
    h = {"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"}
    raw_src = src.get("raw") if isinstance(src.get("raw"), dict) else {}
    base = (src.get("base_url") or raw_src.get("bookSourceUrl") or "").strip()
    if base:
        try:
            h["Referer"] = base if base.endswith("/") else base + "/"
        except Exception:
            pass
    raw = src.get("header") or raw_src.get("header") or ""
    if raw:
        try:
            d = json.loads(raw) if str(raw).strip().startswith("{") else None
            if isinstance(d, dict):
                h.update({str(k): str(v) for k, v in d.items()})
        except Exception:
            for line in str(raw).splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    h[k.strip()] = v.strip()
    clean = {}
    for k, v in h.items():
        try:
            str(k).encode("latin-1")
            str(v).encode("latin-1")
            clean[k] = v
        except UnicodeEncodeError:
            continue   # 含中文/emoji 的头会让 urllib 直接崩溃，丢弃
    return clean


def fetch(url: str, src: dict, method: str = "GET", body: bytes | None = None,
          charset: str = "", timeout: int = 8, retry: int = 1) -> str:
    u = _safe_url(url, src.get("base_url") or "")
    hdrs = _headers(src)
    last = None
    for attempt in range(retry + 1):
        req = urllib.request.Request(u, data=body, method=(method or "GET").upper())
        for k, v in hdrs.items():
            req.add_header(k, v)
        if body is not None and not req.has_header("Content-Type"):
            req.add_header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
        try:
            with _OPENER.open(req, timeout=timeout) as r:
                final = r.geturl()
                _safe_url(final, src.get("base_url") or "")
                body_b = r.read(MAX_BYTES + 1)
                if len(body_b) > MAX_BYTES:
                    raise ValueError("源站返回内容过大")
                return _decode(body_b, charset, r.headers.get("Content-Type", ""))
        except ValueError:
            raise
        except Exception as e:
            last = e
            if attempt < retry:
                time.sleep(0.6)
                continue
            raise
    raise last if last else ValueError("请求失败")


def _split_rule(rule: str) -> tuple[str, list[str]]:
    rule = str(rule or "").strip()
    # 去掉 ##替换；保留基础选择器
    rule = rule.split("##", 1)[0].strip()
    # 多选只取第一个
    rule = rule.split("&&", 1)[0].strip()
    parts = rule.split("@")
    return parts[0].strip(), [p.strip() for p in parts[1:]]


def _css_nodes(soup: BeautifulSoup, css: str) -> list:
    css = (css or "").strip()
    if not css:
        return []
    m = re.match(r"^(.*)\.(-?\d+)$", css)
    idx = None
    if m:
        css = m.group(1)
        idx = int(m.group(2))
    try:
        nodes = soup.select(css)
    except Exception:
        return []
    if idx is not None:
        try:
            return [nodes[idx]]
        except IndexError:
            return []
    return nodes


def _text_match(soup: BeautifulSoup, wanted: str) -> list:
    wanted = wanted.strip()
    out = []
    for n in soup.find_all(True):
        if n.name in ("script", "style"):
            continue
        t = n.get_text(" ", strip=True)
        if t == wanted or (wanted and wanted in t and len(t) <= max(30, len(wanted) + 20)):
            out.append(n)
    return out


def _extract(node, rule: str, base: str = "", many: bool = False):
    """支持 a||b 备选链：前一个规则取不到内容就换下一个。"""
    if node is None or not rule:
        return [] if many else ""
    parts = [x for x in str(rule).split("||") if x.strip()]
    for i, part in enumerate(parts):
        got = _extract_one(node, part, base, many)
        if got:
            return got
        if i == len(parts) - 1:
            return got
    return [] if many else ""


def _extract_one(node, rule: str, base: str = "", many: bool = False):
    if node is None or not rule:
        return [] if many else ""
    css, tails = _split_rule(rule)
    if not css:
        return [] if many else ""
    if css.startswith("text."):
        nodes = _text_match(node, css[5:])
    else:
        nodes = _css_nodes(node, css)
    # .content@p@html：先按 p 取子节点
    if tails and tails[0] and tails[0] not in ("text", "html", "href", "src", "content", "textNodes", "value"):
        sub = tails[0]
        tails = tails[1:]
        nodes = [x for n in nodes for x in _css_nodes(n, sub)]
    attr = tails[0] if tails else "text"
    vals = []
    for n in nodes:
        if attr in ("text", "textNodes"):
            v = n.get_text(" ", strip=True)
        elif attr in ("html", "innerHtml"):
            v = n.decode_contents() if hasattr(n, "decode_contents") else str(n)
        elif attr == "outerHtml":
            v = str(n)
        else:
            v = n.get(attr, "") if hasattr(n, "get") else ""
            if attr in ("href", "src") and v:
                v = urllib.parse.urljoin(base or "", v)
        if v is not None:
            vals.append(str(v).strip())
    if many:
        return vals
    return vals[0] if vals else ""


def _pick_search_config(raw: str) -> tuple[str, dict]:
    raw = str(raw or "").strip()
    m = re.search(r",\s*(\{.*\})\s*$", raw, re.S)
    if m:
        cfg_s = m.group(1)
        try:
            cfg = ast.literal_eval(cfg_s)
        except Exception:
            try:
                cfg = json.loads(cfg_s)
            except Exception:
                cfg = {}
        if isinstance(cfg, dict):
            return raw[:m.start()].strip(), cfg
    return raw, {}


def _build_search(src: dict, q: str, page: int = 1) -> tuple[str, str, bytes | None, str]:
    raw_src = src.get("raw") if isinstance(src.get("raw"), dict) else src
    base = src.get("base_url") or raw_src.get("bookSourceUrl") or ""
    raw, cfg = _pick_search_config(raw_src.get("searchUrl") or "")
    if _is_js(raw):
        raise ValueError("该源搜索规则含 JS/登录，暂不支持")
    if not raw:
        raise ValueError("没有搜索地址")
    key = urllib.parse.quote(q)
    raw = raw.replace("{{key[0]}}", urllib.parse.quote((q or " ")[0]))
    raw = raw.replace("{{key}}", key).replace("{{page}}", str(page))
    method = str(cfg.get("method") or "GET").upper()
    body_s = cfg.get("body")
    charset = str(cfg.get("charset") or "")
    if raw.startswith("{{"):
        raise ValueError("该源搜索地址依赖 JS 拼接，暂不支持")
    if not raw.startswith(("http://", "https://")):
        raw = urllib.parse.urljoin(base or "", raw)
    body = None
    if body_s is not None:
        body_s = str(body_s).replace("{{key}}", q).replace("{{page}}", str(page))
        body = body_s.encode(charset or "utf-8", errors="replace")
    return _safe_url(raw, base or ""), method, body, charset


def _source_row_to_dict(row: dict) -> dict:
    raw = row.get("raw") or {}
    return {"id": row["id"], "name": row["name"], "base_url": row["base_url"],
            "supported": int(row.get("supported") or 0), "enabled": int(row.get("enabled") or 0),
            "raw": raw}


def search_one(src: dict, q: str, page: int = 1, timeout: int = 6) -> list[dict]:
    rule = (src.get("raw") or {}).get("ruleSearch") or {}
    if not isinstance(rule, dict) or not rule.get("bookList"):
        raise ValueError("没有搜索规则")
    url, method, body, charset = _build_search(src, q, page)
    text = fetch(url, src, method=method, body=body, charset=charset, timeout=timeout)
    soup = BeautifulSoup(text, "html.parser")
    items = []
    for node in _css_nodes(soup, rule.get("bookList", "")):
        name = _extract(node, rule.get("name") or "", url)
        book_url = _extract(node, rule.get("bookUrl") or "a@href", url)
        if not name or not book_url:
            continue
        items.append({
            "source_id": src["id"], "source_name": src["name"],
            "name": name,
            "author": _extract(node, rule.get("author") or "", url),
            "cover": _extract(node, rule.get("coverUrl") or "", url),
            "intro": _extract(node, rule.get("intro") or "", url)[:300],
            "kind": _extract(node, rule.get("kind") or "", url),
            "url": book_url,
        })
        if len(items) >= 20:
            break
    return items


# 长期验证可用的源优先跑，缩短首屏等待；后续由 source_score 自动学习调整
PRIORITY_SOURCES = ("笔迷读吧", "下书小说", "无奈书库")


_SEARCH_MEM: dict = {}


def _relevant(items: list, q: str) -> tuple:
    """过滤掉与关键词毫无关系的脏结果；同时判断这个源是不是没按关键词搜（返回全站列表）。"""
    if not q:
        return items, False
    keep, hit = [], 0
    for x in items:
        nm = str(x.get("name") or "")
        au = str(x.get("author") or "")
        if q in nm or q in au:
            keep.append(x)
            hit += 1
    noisy = bool(items) and hit == 0
    return keep, noisy


def _rank(x: dict, q: str) -> float:
    name = str(x.get("name") or "")
    author = str(x.get("author") or "")
    s = 0
    if name == q:
        s += 100
    elif name.startswith(q):
        s += 60
    elif q in name:
        s += 30
    if q and q in author:
        s += 15
    s -= min(len(name) - len(q), 30) * 0.2 if len(name) > len(q) else 0
    return s


def search_sources(q: str, sid: int = 0, limit: int = 0) -> dict:
    init_sources()
    # 同一个关键词 10 分钟内直接复用结果，手机上反复搜同一本书秒开
    _ck = (str(q or "").strip(), int(sid or 0))
    _hit = _SEARCH_MEM.get(_ck)
    if _hit and time.time() - _hit[0] < 600:
        _d = dict(_hit[1])
        _d["cached"] = True
        return _d
    min_hits = int(os.environ.get("SOURCE_MIN_HITS", "6") or 6)
    with _conn() as c:
        if sid:
            rows = c.execute("SELECT * FROM book_sources WHERE id=? AND supported=1", (sid,)).fetchall()
        else:
            cap = limit or 120
            rows = c.execute(
                "SELECT s.* FROM book_sources s LEFT JOIN source_score sc ON sc.source_id=s.id "
                "WHERE s.enabled=1 AND s.supported=1 "
                "ORDER BY COALESCE(sc.last_ok,'') DESC, COALESCE(sc.fail_count,0) ASC, s.id LIMIT ?",
                (cap,),
            ).fetchall()
    srcs = []
    for r in rows:
        d = dict(r)
        try:
            d["raw"] = json.loads(d.get("raw_json") or "{}")
        except Exception:
            d["raw"] = {}
        srcs.append({"id": d["id"], "name": d["name"], "base_url": d["base_url"], "raw": d["raw"]})
    if not srcs:
        return {"items": [], "errors": [{"error": "没有已启用且规则可解析的书源"}],
                "stats": {"checked": 0, "dns_failed": 0, "ok": 0, "empty": 0}}
    # 白名单源插到最前面，其余保持健康度顺序
    srcs.sort(key=lambda s: 0 if s["name"] in PRIORITY_SOURCES else 1)

    errors = []
    alive, dns_dead = list(srcs), []

    budget = float(os.environ.get("SOURCE_SEARCH_BUDGET", "9") or 9)
    deadline = time.time() + budget
    out, empty = [], 0
    pool = ThreadPoolExecutor(max_workers=min(64, max(1, len(alive))))
    futs = {pool.submit(search_one, s, q): s for s in alive}
    pending = set(futs)
    try:
        while pending:
            remain = deadline - time.time()
            if remain <= 0:
                break
            done, pending = wait(pending, timeout=min(remain, 3), return_when=FIRST_COMPLETED)
            for f in done:
                s = futs[f]
                try:
                    items = f.result() or []
                except Exception as e:
                    msg = str(e)[:120]
                    kind = "dns" if ("Name or service not known" in msg or "getaddrinfo" in msg) else (
                        "timeout" if "timed out" in msg.lower() else "http")
                    errors.append({"source_id": s["id"], "source": s["name"], "error": msg, "kind": kind})
                    _score_record(s["id"], False, msg)
                    continue
                if items:
                    items, noisy = _relevant(items, q)
                    if noisy:
                        _score_record(s["id"], False, "搜索未按关键词返回")
                    elif items:
                        out.extend(items)
                        _score_record(s["id"], True)
                else:
                    empty += 1
                    _score_record(s["id"], False, "搜索页无结果")
            # 已有命中就只再等一小会儿补量，避免整页被慢源拖住
            if out:
                deadline = min(deadline, time.time() + 2.5)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    seen, uniq = set(), []
    for x in out:
        k = (x.get("name", ""), x.get("author", ""))
        if k in seen:
            continue
        seen.add(k); uniq.append(x)

    uniq.sort(key=lambda x: (-_rank(x, q), len(str(x.get("name") or ""))))
    res = {"items": uniq[:80], "errors": errors,
           "stats": {"checked": len(srcs), "dns_failed": len(dns_dead),
                     "ok": len(alive), "empty": empty}}
    _SEARCH_MEM[_ck] = (time.time(), res)
    if len(_SEARCH_MEM) > 120:
        for k in [k for k, v in _SEARCH_MEM.items() if time.time() - v[0] > 600]:
            _SEARCH_MEM.pop(k, None)
    return res


_CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}


def _cn2int(t: str) -> int:
    """把中文数字（含"一百二十三"）转成整数，失败返回 -1。"""
    t = str(t or "").strip()
    if not t:
        return -1
    if t.isdigit():
        return int(t)
    total, section, num = 0, 0, 0
    for ch in t:
        if ch in _CN_DIGIT:
            num = _CN_DIGIT[ch]
        elif ch in ("十", "百", "千"):
            unit = {"十": 10, "百": 100, "千": 1000}[ch]
            section += (num or 1) * unit
            num = 0
        else:
            return -1
    return total + section + num


def _chapter_no(title: str) -> int:
    m = re.search(r"第\s*([0-9零〇一二三四五六七八九十百千万两]+)\s*[章节回]", str(title or ""))
    if not m:
        return -1
    return _cn2int(m.group(1))


def get_book(sid: int, url: str) -> dict:
    init_sources()
    src = _get_source(sid)
    if not src or not src.get("supported"):
        raise ValueError("书源不存在或暂不支持")
    cache_key = f"book:{sid}:{url}"
    hit = _cache_get(cache_key, 1800)
    if hit:
        return hit
    raw = src["raw"]
    info = raw.get("ruleBookInfo") or {}
    page = fetch(url, src)
    soup = BeautifulSoup(page, "html.parser")
    detail = {
        "source_id": sid, "source_name": src["name"], "url": url,
        "name": _extract(soup, info.get("name") or "h1@text", url) or "",
        "author": _extract(soup, info.get("author") or "", url),
        "cover": _extract(soup, info.get("coverUrl") or "", url),
        "intro": _extract(soup, info.get("intro") or "", url)[:2000],
        "toc_url": _extract(soup, info.get("tocUrl") or "", url) or url,
    }
    def _meta(*names):
        for nm in names:
            t = soup.find("meta", attrs={"property": nm}) or soup.find("meta", attrs={"name": nm})
            if t and t.get("content"):
                return str(t["content"]).strip()
        return ""
    if not detail["name"]:
        detail["name"] = _meta("og:novel:book_name", "og:title", "book_name") or (
            soup.find("h1").get_text(" ", strip=True) if soup.find("h1") else "")
    if not detail["author"]:
        detail["author"] = _meta("og:novel:author", "author")
    if not detail["cover"]:
        detail["cover"] = _meta("og:image") or _extract(soup, "img@src", url)
    if not detail["intro"]:
        detail["intro"] = _meta("og:description", "description")
    detail["intro"] = str(detail["intro"] or "")[:2000]
    toc_url = detail["toc_url"]
    toc_page = page if toc_url == url else fetch(toc_url, src)
    toc_soup = soup if toc_url == url else BeautifulSoup(toc_page, "html.parser")
    toc_rule = raw.get("ruleToc") or {}
    chapters = []
    for node in _css_nodes(toc_soup, toc_rule.get("chapterList") or "a"):
        title = _extract(node, toc_rule.get("chapterName") or "text", toc_url)
        href = _extract(node, toc_rule.get("chapterUrl") or "href", toc_url)
        if title and href:
            chapters.append({"title": title, "url": href, "index": len(chapters)})
    # 去掉"最新章节/阅读第一章/加入书签"等非正式目录项，并按 URL 去重
    _bad_title = ("最新章节", "阅读第一章", "加入书签", "开始阅读", "章节目录", "返回目录", "上一页", "下一页")
    _seen_url, _filtered = set(), []
    for ch in chapters:
        if any(b in ch["title"] for b in _bad_title) and len(ch["title"]) <= 12:
            continue
        if ch["url"] in _seen_url:
            continue
        _seen_url.add(ch["url"])
        _filtered.append(ch)
    if len(_filtered) >= 3:
        chapters = _filtered
    for i, ch in enumerate(chapters):
        ch["index"] = i
    if not chapters:
        # 兜底：详情页/目录页里所有像章节的链接
        for a in toc_soup.find_all("a", href=True):
            t = a.get_text(" ", strip=True)
            if t and ("章" in t or "节" in t or "回" in t) and len(t) <= 60:
                chapters.append({"title": t, "url": urllib.parse.urljoin(toc_url, a["href"]), "index": len(chapters)})
    # 最终清洗：去垃圾条目与重复 URL（对兜底路径同样生效）
    _bad = ("最新章节", "阅读第一章", "加入书签", "开始阅读", "章节目录", "返回目录", "上一页", "下一页", "首页")
    _fin, _seen = [], set()
    for ch in chapters:
        t = str(ch.get("title") or "").strip()
        u = str(ch.get("url") or "").strip()
        if not t or not u or u in _seen:
            continue
        if len(t) <= 14 and any(b in t for b in _bad):
            continue
        _seen.add(u)
        ch["title"], ch["url"] = t, u
        _fin.append(ch)
    if len(_fin) < 3:
        _fin = chapters
    detail["chapters"] = _fin[:2000]
    # 目录顺序常常是乱的（下载站拼了"最新章节"），能解析出章节号就按序号排
    _nos = [_chapter_no(c["title"]) for c in detail["chapters"]]
    _valid = sum(1 for n in _nos if n >= 0)
    if _valid >= len(_nos) * 0.6 and _valid >= 3:
        _order = sorted(range(len(_nos)), key=lambda i: (_nos[i] if _nos[i] >= 0 else 10 ** 9, i))
        detail["chapters"] = [detail["chapters"][i] for i in _order]
    for i, ch in enumerate(detail["chapters"]):
        ch["index"] = i
        ch["book_url"] = url
    _cache_set(cache_key, detail)
    return detail


_AD_LINE_RE = re.compile(
    r"(本章未完|点击下一页|下一页继续|记住本站|请收藏本站|收藏本站|本站域名|最新网址|首发域名|"
    r"手机版阅读|备用网址|加入书签|投推荐票|求月票|求推荐票|求收藏|求订阅|笔趣阁|顶点小说|"
    r"八一中文|新笔趣|uu看书|天才一秒记住|一秒记住|秒记住|百度搜索|搜狗搜索|搜索书名|"
    r"章节错误|内容举报|https?://|www\.|QQ群|qq群|微信号|公众号|加群|下载APP|下载客户端|"
    r"关灯|护眼|字体：|上一章|下一章|返回目录|章节目录|投推荐票|加入书签|阅读记录|"
    r"手机用户请|请记住本站|永久免费|无弹窗|全文阅读|本站所有|如有侵权|转载小说|"
    r"仅供试读|请支持正版|版权归作者|内容仅供|举报|投诉)",
    re.I,
)
_DOMAIN_ONLY_RE = re.compile(r"^[\w\-\.]+\.[a-z]{2,}(/[\w\-./?=&%]*)?$", re.I)
# 阅读器 UI 按钮/导航，整行出现时直接丢弃
_UI_LINE_RE = re.compile(
    r"^(返回|首页|设置|目录|书架|书签|搜索|夜|日|夜间|日间|护眼|关灯|大|中|小|特大|特小|"
    r"字体|字号|背景|上滑|下滑|更多|分享|评论|投票|推荐|加入书架|加入书签|开始阅读|"
    r"上一章|下一章|上一页|下一页|章节目录|返回目录|返回书页|目录列表|阅读设置|"
    r"加书签|回目录|回顶部|影院|热门作者|我的书架|阅读历史|书架列表|我的收藏|用户中心|登录|注册)$")


def _clean_ads(text: str) -> str:
    """去掉书源正文里夹带的站点广告、引流行，保留正文段落。"""
    lines = []
    for raw in str(text or "").split("\n"):
        ln = raw.strip()
        if not ln:
            lines.append("")
            continue
        # 短行且命中广告关键词 → 丢弃；长段落不动，避免误删正文
        if _UI_LINE_RE.match(ln):
            continue
        if len(ln) <= 60 and (_AD_LINE_RE.search(ln) or _DOMAIN_ONLY_RE.match(ln)):
            continue
        if len(ln) <= 30 and ln.count("请") >= 1 and ("收藏" in ln or "订阅" in ln or "投票" in ln):
            continue
        lines.append(ln)
    out, blank = [], 0
    for ln in lines:
        if not ln:
            blank += 1
            if blank > 1:
                continue
        else:
            blank = 0
        out.append(ln)
    return "\n".join(out).strip()


def _body_text(soup, rule: dict, url: str) -> str:
    """按规则取正文；取不到就在常见正文容器里找段落最多的块，避免把整页导航当正文。"""
    c = _extract(soup, (rule or {}).get("content") or "", url)
    if c:
        return c
    best, best_n = "", 0
    for sel in ("#nr", "#content", "#chaptercontent", ".txt_tcontent", ".content",
                ".read-content", "article", ".article-content", "#booktxt"):
        for n in soup.select(sel):
            t = n.get_text("\n", strip=True)
            ps = len(n.find_all("p"))
            if len(t) > best_n and (ps >= 3 or len(t) > 800):
                best, best_n = t, len(t)
    if not best:
        for n in soup.find_all(["div", "article", "section"]):
            t = n.get_text("\n", strip=True)
            if len(t) > best_n:
                best, best_n = t, len(t)
    return best


def get_chapter(sid: int, url: str, book_url: str = "", index: int = -1) -> dict:
    src = _get_source(sid)
    if not src or not src.get("supported"):
        raise ValueError("书源不存在或暂不支持")
    cache_key = f"ch:{sid}:{url}"
    hit = _cache_get(cache_key, 86400)
    if hit:
        return hit
    raw = src["raw"]
    rule = raw.get("ruleContent") or {}
    page = fetch(url, src)
    soup = BeautifulSoup(page, "html.parser")
    content = _body_text(soup, rule, url)
    # 章节标题：优先页面标题，去掉站点后缀
    title = ""
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(" ", strip=True)
    if not title and soup.title:
        title = re.split(r"[_\-|—]", soup.title.get_text(" ", strip=True))[0].strip()
    # 续页拼接：正文分页时把后面的 -2.html、-3.html 抓全
    extra, seen_pages = [], {url}
    cur_url, cur_soup = url, soup
    # 先按"第1/N页"直接推算续页地址（最可靠），再退回找"下一页"链接
    _m = re.search(r"第\s*1\s*/\s*(\d+)\s*页", page)
    _total = int(_m.group(1)) if _m else 1
    _stem = re.sub(r"\.html?$", "", url)
    _queue = []
    if 2 <= _total <= 10:
        for _i in range(2, _total + 1):
            _queue.append(_stem + "_%d.html" % _i)
            _queue.append(_stem + "-%d.html" % _i)
    for _ in range(7):
        nxt = ""
        while _queue:
            cand = _queue.pop(0)
            if cand not in seen_pages:
                nxt = cand
                break
        if not nxt:
            for a in cur_soup.find_all("a", href=True):
                if "下一页" in a.get_text(" ", strip=True):
                    nxt = urllib.parse.urljoin(cur_url, a["href"])
                    break
        if not nxt or nxt in seen_pages:
            break
        # 只跟同章节的续页（形如 xxx-2.html），不跨章
        base_cur = re.sub(r"([-_]\d+)?\.html?$", "", cur_url)
        base_nxt = re.sub(r"([-_]\d+)?\.html?$", "", nxt)
        if base_cur != base_nxt:
            break
        try:
            p2 = fetch(nxt, src, timeout=6)
        except Exception:
            break
        seen_pages.add(nxt)
        s2 = BeautifulSoup(p2, "html.parser")
        c2 = _body_text(s2, rule, nxt)
        if not c2:
            break
        extra.append(c2)
        cur_url, cur_soup = nxt, s2
    if extra:
        content = content + "\n" + "\n".join(extra)
    content = re.sub(r"<script.*?</script>", "", str(content), flags=re.S | re.I)
    content = re.sub(r"<style.*?</style>", "", content, flags=re.S | re.I)
    content = html.unescape(re.sub(r"<[^>]+>", "\n", content))
    content = re.sub(r"[ \t\u3000]+", " ", content)
    content = re.sub(r"\n{3,}", "\n\n", content).strip()
    content = re.sub(r"第\s*\d+\s*/\s*\d+\s*页", "", content)
    content = _clean_ads(content)
    data = {"source_id": sid, "source_name": src["name"], "url": url, "content": content,
            "prev_url": "", "next_url": "", "title": title, "book_url": book_url}
    book_name = ""
    if book_url:
        try:
            book = get_book(sid, book_url)
            book_name = str(book.get("name") or "").strip()
            chapters = book.get("chapters") or []
            idx = index
            if idx < 0:
                idx = next((i for i, c in enumerate(chapters) if c.get("url") == url), -1)
            if 0 <= idx < len(chapters):
                data["title"] = chapters[idx].get("title", "")
                if idx > 0:
                    data["prev_url"] = chapters[idx - 1].get("url", "")
                if idx + 1 < len(chapters):
                    data["next_url"] = chapters[idx + 1].get("url", "")
        except Exception:
            pass
    # 正文首行常常重复章节标题（源站自带），去掉它
    _t = re.sub(r"[\(（]\s*[\)）]", "", str(data.get("title") or title or "")).strip()
    if _t:
        _lines, _dropped = [], False
        for ln in data["content"].split("\n"):
            _l = ln.strip().replace("(", "").replace(")", "").replace("（", "").replace("）", "").strip()
            if not _dropped and _l and _l == _t:
                _dropped = True
                continue
            _lines.append(ln)
        data["content"] = "\n".join(_lines).strip()
    # 开头几行里的书名/站点名也去掉
    if book_name:
        _ls = data["content"].split("\n")
        _head = []
        for i, ln in enumerate(_ls):
            _l = ln.strip()
            if i < 6 and _l and (_l == book_name or _l == _t):
                continue
            _head.append(ln)
        data["content"] = "\n".join(_head).strip()
    _cache_set(cache_key, data)
    return data


def search_sources_stream(q: str, sid: int = 0, limit: int = 0):
    """流式搜索：每跑完一批源就吐一次结果，前端先看到先显示，不必等最慢的源。"""
    init_sources()
    q = str(q or "").strip()
    if not q:
        yield ("done", {"items": [], "errors": [], "stats": {"checked": 0}})
        return
    _ck = (q, int(sid or 0))
    _hit = _SEARCH_MEM.get(_ck)
    if _hit and time.time() - _hit[0] < 600:
        d = dict(_hit[1])
        d["cached"] = True
        if d.get("items"):
            yield ("batch", d["items"])
        yield ("done", d)
        return

    with _conn() as c:
        if sid:
            rows = c.execute("SELECT * FROM book_sources WHERE id=? AND supported=1", (sid,)).fetchall()
        else:
            cap = limit or 120
            rows = c.execute(
                "SELECT s.* FROM book_sources s LEFT JOIN source_score sc ON sc.source_id=s.id "
                "WHERE s.enabled=1 AND s.supported=1 "
                "ORDER BY COALESCE(sc.last_ok,'') DESC, COALESCE(sc.fail_count,0) ASC, s.id LIMIT ?",
                (cap,),
            ).fetchall()
    srcs = []
    for r in rows:
        d = dict(r)
        try:
            d["raw"] = json.loads(d.get("raw_json") or "{}")
        except Exception:
            d["raw"] = {}
        srcs.append({"id": d["id"], "name": d["name"], "base_url": d["base_url"], "raw": d["raw"]})
    if not srcs:
        yield ("done", {"items": [], "errors": [{"error": "没有已启用且规则可解析的书源"}],
                        "stats": {"checked": 0, "ok": 0, "empty": 0}})
        return
    srcs.sort(key=lambda s: 0 if s["name"] in PRIORITY_SOURCES else 1)

    budget = float(os.environ.get("SOURCE_SEARCH_BUDGET", "9") or 9)
    deadline = time.time() + budget
    errors, seen, allitems = [], set(), []
    total = len(srcs)
    emitted = 0
    pool = ThreadPoolExecutor(max_workers=min(64, max(1, total)))
    futs = {pool.submit(search_one, s, q): s for s in srcs}
    pending = set(futs)
    empty = 0
    try:
        while pending:
            remain = deadline - time.time()
            if remain <= 0:
                break
            done, pending = wait(pending, timeout=min(remain, 1.2), return_when=FIRST_COMPLETED)
            batch = []
            for f in done:
                s = futs[f]
                try:
                    items = f.result() or []
                except Exception as e:
                    msg = str(e)[:120]
                    kind = "dns" if ("Name or service not known" in msg or "getaddrinfo" in msg) else (
                        "timeout" if "timed out" in msg.lower() else "http")
                    errors.append({"source_id": s["id"], "source": s["name"], "error": msg, "kind": kind})
                    _score_record(s["id"], False, msg)
                    continue
                if items:
                    items, noisy = _relevant(items, q)
                    if noisy:
                        _score_record(s["id"], False, "搜索未按关键词返回")
                        continue
                    _score_record(s["id"], True)
                    for x in items:
                        k = (x.get("name", ""), x.get("author", ""))
                        if k in seen:
                            continue
                        seen.add(k)
                        batch.append(x)
                else:
                    empty += 1
                    _score_record(s["id"], False, "搜索页无结果")
            if batch:
                batch.sort(key=lambda x: (-_rank(x, q), len(str(x.get("name") or ""))))
                emitted += len(batch)
                allitems.extend(batch)
                yield ("batch", batch)
            # 已经有命中，就不再等慢源，最多再等 2.5 秒补量
            if emitted:
                deadline = min(deadline, time.time() + 2.5)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    res = {"items": allitems[:80], "errors": errors,
           "stats": {"checked": total, "dns_failed": len([e for e in errors if e.get("kind") == "dns"]),
                     "ok": total - empty - len(errors), "empty": empty}}
    yield ("done", res)
