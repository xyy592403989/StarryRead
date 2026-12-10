"""接口安全回归：公开配置、封面 SSRF/穿越、默认密码、token 失效。"""
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

_TMP = tempfile.mkdtemp(prefix="novelsite-test-")
os.environ["DATA_DIR"] = _TMP
os.environ["ADMIN_PASSWORD"] = "test123456"
os.environ.pop("TRUST_PROXY", None)

from fastapi.testclient import TestClient  # noqa: E402
import main  # noqa: E402

client = TestClient(main.app)
client.__enter__()  # 触发 lifespan / init_db


def test_public_site_hides_secrets():
    r = client.get("/api/site")
    assert r.status_code == 200
    data = r.json()
    for k in ("admin_password", "admin_password_enc", "admin_pwd_hash",
              "tts_local_token", "tts_local_url"):
        assert k not in data


def test_admin_password_seal_roundtrip():
    token = main._admin_seal("hello-密码")
    assert main._admin_unseal(token) == "hello-密码"


def test_old_fnos_login_is_gone():
    r = client.post("/api/fnos/login", json={"base": "x", "username": "a", "password": "b"})
    assert r.status_code == 404


def test_cover_blocks_local_traversal_and_ssrf():
    assert client.get("/api/cover", params={"u": "/uploads/../../app.db"}).status_code == 404
    assert client.get("/api/cover", params={"u": "http://127.0.0.1:8108/api/site"}).status_code == 404
    assert not main.safe_remote_cover_url("http://10.0.0.1/a.jpg")
    assert main.safe_remote_cover_url("http://8.8.8.8/a.jpg")


def test_admin_password_is_hashed_and_not_plaintext():
    r = client.post("/api/admin/login", json={"password": "test123456"})
    assert r.status_code == 200
    assert r.json()["token"]
    with sqlite3.connect(main.DB_PATH) as c:
        assert c.execute("SELECT COUNT(*) FROM settings WHERE key='admin_password'").fetchone()[0] == 0
        assert c.execute("SELECT LENGTH(value) FROM settings WHERE key='admin_pwd_hash'").fetchone()[0] == 64
        assert c.execute("SELECT LENGTH(value) FROM settings WHERE key='admin_password_enc'").fetchone()[0] > 40


def test_reader_ads_are_disabled():
    assert client.get("/api/ads/interstitial").json()["enabled"] is False
    assert client.get("/api/ads").json() == []


def test_tts_has_its_own_rate_limit():
    codes = [client.get("/api/tts", params={"t": ""}).status_code for _ in range(31)]
    assert codes[-1] == 429


def test_change_password_invalidates_old_token():
    old = client.post("/api/admin/login", json={"password": "test123456"}).json()["token"]
    r = client.post("/api/password", json={"old": "test123456", "new": "newpass123"})
    assert r.status_code == 200
    new = r.json()["token"]
    assert client.get("/api/admin/settings", headers={"X-Admin-Token": old}).status_code == 401
    assert client.get("/api/admin/settings", headers={"X-Admin-Token": new}).status_code == 200


def _admin_headers():
    return {"X-Admin-Token": main.admin_token()}


def _create_book(**kwargs):
    payload = {"title": "可见性测试书", "author": "测试", **kwargs}
    r = client.post("/api/admin/books", json=payload, headers=_admin_headers())
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_hidden_book_and_draft_chapter_are_not_directly_readable():
    book_id = _create_book()
    r = client.post("/api/admin/books/%d/chapters" % book_id,
                    json={"title": "草稿章", "content": "草稿正文", "status": 0},
                    headers=_admin_headers())
    assert r.status_code == 200, r.text
    chapter_id = r.json()["id"]
    # 草稿章节必须 404
    assert client.get("/api/chapters/%d" % chapter_id).status_code == 404
    # 再补一个已发布章节，下架书籍后章节直链也必须 404
    r = client.post("/api/admin/books/%d/chapters" % book_id,
                    json={"title": "已发布章", "content": "正文", "status": 1},
                    headers=_admin_headers())
    assert r.status_code == 200, r.text
    published_chapter = r.json()["id"]
    # 下架后目录、整本、搜索、详情都必须 404
    assert client.post("/api/admin/books/batch-public", json={"ids": [book_id], "public": 0},
                       headers=_admin_headers()).status_code == 200
    for path in ("/api/books/%d" % book_id, "/api/books/%d/toc" % book_id,
                 "/api/books/%d/full" % book_id, "/api/books/%d/search?q=草稿" % book_id):
        assert client.get(path).status_code == 404, path
    assert client.get("/api/chapters/%d" % published_chapter).status_code == 404


def test_scheduled_book_is_not_visible_early():
    book_id = _create_book(publish_at="2099-01-01 00:00")
    assert client.get("/api/books/%d" % book_id).status_code == 404
    assert client.get("/api/books/%d/toc" % book_id).status_code == 404


def test_editor_cannot_touch_backup_restore_or_tts_engine():
    name = "editor_%d" % int(time.time() * 1000)
    pwd = "editor12345"
    assert client.post("/api/admin/admins", json={"name": name, "password": pwd, "role": "editor"},
                       headers=_admin_headers()).status_code == 200
    sub = client.post("/api/admin/sub-login", json={"username": name, "password": pwd})
    assert sub.status_code == 200, sub.text
    tok = {"X-Admin-Token": sub.json()["token"]}
    for method, path in (("get", "/api/admin/backups"), ("get", "/api/admin/backup"),
                         ("get", "/api/admin/tts/engine")):
        r = getattr(client, method)(path, headers=tok)
        assert r.status_code == 403, (path, r.status_code)
    r = client.post("/api/admin/restore", files={"file": ("x.zip", b"x", "application/zip")}, headers=tok)
    assert r.status_code == 403, r.text
    # 编辑仍可改评论词表
    r = client.put("/api/admin/settings", json={"values": {"comment_badwords": "加微信"}}, headers=tok)
    assert r.status_code == 200, r.text
    # 但不能改 TTS 本地地址
    r = client.put("/api/admin/settings", json={"values": {"tts_local_url": "file:///data/app.db"}}, headers=tok)
    assert r.status_code == 403, r.text


def test_book_cache_is_invalidated_after_create():
    main._CACHE.clear()
    title = "缓存测试书_%d" % int(time.time() * 1000)
    book_id = _create_book(title=title)
    r = client.get("/api/books", params={"size": 100, "page": 1})
    assert r.status_code == 200
    assert any(x["id"] == book_id for x in r.json()["items"]), "新增书籍后书城仍返回旧缓存"


def test_change_password_rejects_weak_and_limits_attempts():
    old = main.admin_password()
    # 常见弱密码必须被拒绝
    assert client.post("/api/password", json={"old": old, "new": "12345678"}).status_code == 400
    # 连续失败 5 次后锁定（使用独立 IP 键由 TestClient 默认 testclient）
    for _ in range(5):
        client.post("/api/password", json={"old": "wrong", "new": "newpass12345"})
    r = client.post("/api/password", json={"old": "wrong", "new": "newpass12345"})
    assert r.status_code == 429


def test_author_can_create_book_on_current_schema():
    name = "author_%d" % int(time.time() * 1000)
    pwd = "author12345"
    r = client.post("/api/user/author/register", json={"username": name, "password": pwd})
    assert r.status_code == 200, r.text
    tok = {"X-User-Token": r.json()["token"]}
    r = client.post("/api/user/books", json={"title": "作者新书", "author": name}, headers=tok)
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    # 默认待审/不公开：作者本人能看到，未登录看不到
    assert client.get("/api/books/%d" % bid, headers=tok).status_code == 200
    assert client.get("/api/books/%d" % bid).status_code == 404


def test_admin_delete_user_cascades():
    r = client.post("/api/user/register", json={"username": "待删除用户", "password": "deletepass123", "nickname": "待删除"})
    assert r.status_code == 200, r.text
    uid = r.json()["user"]["id"]
    assert client.get("/api/admin/users", headers=_admin_headers()).json()["total"] >= 1
    r = client.delete("/api/admin/users/%s" % uid, headers=_admin_headers())
    assert r.status_code == 200, r.text
    with sqlite3.connect(main.DB_PATH) as c:
        assert c.execute("SELECT COUNT(*) FROM users WHERE id=?", (uid,)).fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM notices WHERE user_id=?", (uid,)).fetchone()[0] == 0


def test_trust_proxy_reads_forwarded_for(monkeypatch):
    from starlette.requests import Request
    req = Request({"type": "http", "headers": [(b"x-forwarded-for", b"1.2.3.4, 10.0.0.1")], "client": ("192.168.1.99", 1234)})
    monkeypatch.setattr(main, "TRUST_PROXY", True)
    assert main.client_ip(req) == "1.2.3.4"
    monkeypatch.setattr(main, "TRUST_PROXY", False)
    assert main.client_ip(req) == "192.168.1.99"


def test_trust_proxy_ignores_public_direct_spoof(monkeypatch):
    from starlette.requests import Request
    req = Request({"type": "http", "headers": [(b"x-forwarded-for", b"1.2.3.4")], "client": ("8.8.8.8", 1234)})
    monkeypatch.setattr(main, "TRUST_PROXY", True)
    monkeypatch.setattr(main, "TRUSTED_PROXY_IPS", [])
    assert main.client_ip(req) == "8.8.8.8"


def test_trust_proxy_ip_whitelist_and_headers(monkeypatch):
    from starlette.requests import Request
    monkeypatch.setattr(main, "TRUST_PROXY", True)
    monkeypatch.setattr(main, "TRUSTED_PROXY_IPS", ["192.168.1.0/24"])
    req = Request({"type": "http", "headers": [(b"x-real-ip", b"5.6.7.8")], "client": ("192.168.1.99", 1)})
    assert main.client_ip(req) == "5.6.7.8"
    req2 = Request({"type": "http", "headers": [(b"forwarded", b'for="9.9.9.9";proto=https')], "client": ("192.168.1.99", 1)})
    assert main.client_ip(req2) == "9.9.9.9"
    req3 = Request({"type": "http", "headers": [(b"x-forwarded-for", b"1.1.1.1")], "client": ("10.0.0.1", 1)})
    assert main.client_ip(req3) == "10.0.0.1"
