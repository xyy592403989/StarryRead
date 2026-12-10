"""接口安全回归：公开配置、封面 SSRF/穿越、默认密码、token 失效。"""
import os
import sqlite3
import sys
import tempfile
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
