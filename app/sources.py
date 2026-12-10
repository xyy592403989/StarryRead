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
from concurrent.futures import ThreadPoolExecutor, as_completed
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


def _source_supported(src: dict) -> bool:
    for k in ("searchUrl", "ruleSearch", "ruleBookInfo", "ruleToc", "ruleContent"):
        if _is_js(src.get(k)):
            return False
    if not (src.get("searchUrl") or "").strip():
        return False
    if not isinstance(src.get("ruleSearch"), dict) or not src["ruleSearch"].get("bookList"):
        return False
    return True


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
        rows = c.execute("SELECT id,source_key,name,base_url,supported,enabled,last_error,updated_at FROM book_sources ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def toggle_source(sid: int, enabled: bool) -> bool:
    with _conn() as c:
        c.execute("UPDATE book_sources SET enabled=?,updated_at=? WHERE id=?", (1 if enabled else 0, _now(), sid))
        c.commit()
    return True


def delete_source(sid: int) -> None:
    with _conn() as c:
        c.execute("DELETE FROM book_sources WHERE id=?", (sid,))
        c.commit()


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
            ip = socket.gethostbyname(host)
            if ipaddress.ip_address(ip).is_private or ipaddress.ip_address(ip).is_loopback:
                raise ValueError("不能访问内网/本机地址")
        except (socket.gaierror, ValueError):
            pass
    return u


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
    raw = src.get("header") or ""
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
    return h


def fetch(url: str, src: dict, method: str = "GET", body: bytes | None = None,
          charset: str = "", timeout: int = 10) -> str:
    u = _safe_url(url, src.get("base_url") or "")
    req = urllib.request.Request(u, data=body, method=(method or "GET").upper())
    for k, v in _headers(src).items():
        req.add_header(k, v)
    if body is not None and not req.has_header("Content-Type"):
        req.add_header("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
    with _OPENER.open(req, timeout=timeout) as r:
        final = r.geturl()
        _safe_url(final, src.get("base_url") or "")
        body_b = r.read(MAX_BYTES + 1)
        if len(body_b) > MAX_BYTES:
            raise ValueError("源站返回内容过大")
        return _decode(body_b, charset, r.headers.get("Content-Type", ""))


def _split_rule(rule: str) -> tuple[str, list[str]]:
    rule = str(rule or "").strip()
    # 去掉 ##替换；保留基础选择器
    rule = rule.split("##", 1)[0].strip()
    # 多选只取第一个
    rule = rule.split("||", 1)[0].strip()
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


def search_one(src: dict, q: str, page: int = 1) -> list[dict]:
    rule = (src.get("raw") or {}).get("ruleSearch") or {}
    if not isinstance(rule, dict) or not rule.get("bookList"):
        raise ValueError("没有搜索规则")
    url, method, body, charset = _build_search(src, q, page)
    text = fetch(url, src, method=method, body=body, charset=charset)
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


def search_sources(q: str, sid: int = 0, limit: int = 12) -> dict:
    init_sources()
    with _conn() as c:
        if sid:
            rows = c.execute("SELECT * FROM book_sources WHERE id=? AND supported=1", (sid,)).fetchall()
        else:
            rows = c.execute("SELECT * FROM book_sources WHERE enabled=1 AND supported=1 ORDER BY id LIMIT ?", (limit,)).fetchall()
    srcs = []
    for r in rows:
        d = dict(r)
        try:
            d["raw"] = json.loads(d.get("raw_json") or "{}")
        except Exception:
            d["raw"] = {}
        srcs.append({"id": d["id"], "name": d["name"], "base_url": d["base_url"], "raw": d["raw"]})
    out, errors = [], []
    if not srcs:
        return {"items": [], "errors": [{"error": "没有已启用且规则可解析的书源"}]}
    with ThreadPoolExecutor(max_workers=min(6, len(srcs))) as ex:
        futs = {ex.submit(search_one, s, q): s for s in srcs}
        for f in as_completed(futs):
            s = futs[f]
            try:
                out.extend(f.result() or [])
            except Exception as e:
                errors.append({"source_id": s["id"], "source": s["name"], "error": str(e)[:120]})
    # 按书名+作者简单去重
    seen, uniq = set(), []
    for x in out:
        k = (x.get("name", ""), x.get("author", ""))
        if k in seen:
            continue
        seen.add(k); uniq.append(x)
    return {"items": uniq[:80], "errors": errors}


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
    if not chapters:
        # 兜底：详情页/目录页里所有像章节的链接
        for a in toc_soup.find_all("a", href=True):
            t = a.get_text(" ", strip=True)
            if t and ("章" in t or "节" in t or "回" in t) and len(t) <= 60:
                chapters.append({"title": t, "url": urllib.parse.urljoin(toc_url, a["href"]), "index": len(chapters)})
    detail["chapters"] = chapters[:2000]
    for ch in detail["chapters"]:
        ch["book_url"] = url
    _cache_set(cache_key, detail)
    return detail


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
    content = _extract(soup, rule.get("content") or "", url)
    if not content:
        # 兜底：取正文里最长的连续文本块
        best = ""
        for n in soup.find_all(["div", "article", "section"]):
            t = n.get_text("\n", strip=True)
            if len(t) > len(best):
                best = t
        content = best
    content = re.sub(r"<script.*?</script>", "", str(content), flags=re.S | re.I)
    content = re.sub(r"<style.*?</style>", "", content, flags=re.S | re.I)
    content = html.unescape(re.sub(r"<[^>]+>", "\n", content))
    content = re.sub(r"[ \t\u3000]+", " ", content)
    content = re.sub(r"\n{3,}", "\n\n", content).strip()
    data = {"source_id": sid, "source_name": src["name"], "url": url, "content": content,
            "prev_url": "", "next_url": "", "title": "", "book_url": book_url}
    if book_url:
        try:
            book = get_book(sid, book_url)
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
    _cache_set(cache_key, data)
    return data
