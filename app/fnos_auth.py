"""飞牛 fnOS 账号登录（WebSocket + RSA/AES），不保存用户密码。

协议参考 fnOS Web API：util.crypto.getRSAPub → encrypted(user.login)。
同一个 NAS 上只做一次账号校验，随后由本应用签发自己的本地 token。
"""
import base64
import json
import os
import secrets
import ssl
import time
import urllib.parse
from typing import Optional

# 飞牛登录依赖按需加载：FPK 首次安装时可能还没装好，不能因为缺依赖就让整个服务起不来。
try:
    import websocket
    from cryptography.hazmat.primitives import padding as sym_padding
    from cryptography.hazmat.primitives.asymmetric import padding as asym_padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    _DEPS_OK = True
except ImportError:
    websocket = None
    _DEPS_OK = False


class FnosAuthError(Exception):
    def __init__(self, message: str, status: int = 502, code: str = ""):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def normalize_base(url: str, default_scheme: str = "http") -> str:
    """只接受 http/https 根地址；没写协议时补 http，默认端口补 5666/5667。"""
    raw = (url or "").strip()
    if not raw:
        raise FnosAuthError("没有填写飞牛系统地址", 400, "empty_base")
    if "://" not in raw:
        raw = default_scheme + "://" + raw
    p = urllib.parse.urlsplit(raw)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise FnosAuthError("飞牛系统地址格式不对", 400, "bad_base")
    if p.username or p.password:
        raise FnosAuthError("飞牛系统地址不能带账号密码", 400, "bad_base")
    port = p.port
    if port is None:
        port = 5667 if p.scheme == "https" else 5666
    # 只保留根路径，避免误把 /admin 等页面路径带进来
    return f"{p.scheme}://{p.hostname}:{port}"


def derive_base(host: str, scheme: str = "http", explicit: str = "") -> str:
    """应用与 fnOS 同机时的默认地址：沿用主机名，端口换到 5666/5667。"""
    if os.environ.get("FNOS_URL"):
        return normalize_base(os.environ["FNOS_URL"])
    if explicit:
        return normalize_base(explicit, scheme)
    h = (host or "").split(",")[0].strip()
    if not h:
        raise FnosAuthError("无法判断飞牛系统地址，请填写服务器地址", 400, "no_host")
    h = h.split(":")[0] if h.count(":") == 1 else h  # IPv4:port；IPv6 原样保留
    return normalize_base(("https://" if scheme == "https" else "http://") + h, scheme)


def _reqid(index: int) -> str:
    return f"{int(time.time()):08x}{index:04x}"


def _recv(ws, reqid: str, timeout: float = 8.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        ws.settimeout(max(0.5, deadline - time.time()))
        try:
            msg = ws.recv()
        except Exception as e:
            raise FnosAuthError("飞牛系统没有响应", 504, "timeout") from e
        if not msg:
            continue
        try:
            data = json.loads(msg)
        except Exception:
            continue
        if data.get("reqid") == reqid:
            return data
    raise FnosAuthError("飞牛系统响应超时", 504, "timeout")


def _aes_encrypt(text: str, key: bytes, iv: bytes) -> str:
    padder = sym_padding.PKCS7(128).padder()
    padded = padder.update(text.encode("utf-8")) + padder.finalize()
    enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    out = enc.update(padded) + enc.finalize()
    return base64.b64encode(out).decode()


def _aes_decrypt(text: str, key: bytes, iv: bytes) -> bytes:
    dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    data = dec.update(base64.b64decode(text)) + dec.finalize()
    unpadder = sym_padding.PKCS7(128).unpadder()
    return unpadder.update(data) + unpadder.finalize()


def login(base: str, username: str, password: str, timeout: float = 12.0) -> dict:
    """用飞牛账号登录。返回 uid/admin/token/secret 等；不落库、不写日志。"""
    base = normalize_base(base)
    if not username or not password:
        raise FnosAuthError("飞牛账号和密码都要填", 400, "empty_credentials")
    if not _DEPS_OK:
        raise FnosAuthError("服务端缺少飞牛登录依赖，请安装 1.19.1 应用包后重试", 503, "missing_deps")
    p = urllib.parse.urlsplit(base)
    ws_scheme = "wss" if p.scheme == "https" else "ws"
    ws_url = f"{ws_scheme}://{p.netloc}/websocket?type=main"

    try:
        # 飞牛本地 HTTPS 常用自签证书；只连用户自己的 NAS，允许自签
        ws = websocket.create_connection(
            ws_url, timeout=min(8.0, timeout), enable_multithread=True,
            sslopt={"cert_reqs": ssl.CERT_NONE, "check_hostname": False} if ws_scheme == "wss" else None,
        )
    except Exception as e:
        raise FnosAuthError("连不上飞牛系统，请检查地址或 HTTPS 开关", 502, "connect") from e

    try:
        # 1) 取 RSA 公钥和 si
        rid = _reqid(1)
        ws.send(json.dumps({"req": "util.crypto.getRSAPub", "reqid": rid}, separators=(",", ":")))
        pub = _recv(ws, rid, timeout)
        if pub.get("result") != "succ" or not pub.get("pub"):
            raise FnosAuthError("飞牛系统没有返回登录公钥", 502, "pubkey")
        si = pub.get("si") or ""

        # 2) 生成会话 AES key/iv，加密登录数据
        key = secrets.token_hex(16).encode()  # 32 字节，AES-256
        iv = os.urandom(16)
        plain = {
            "req": "user.login",
            "reqid": _reqid(2),
            "user": username,
            "password": password,
            "deviceType": "Browser",
            "deviceName": "StarryRead-Web",
            "stay": False,
            "si": si,
        }
        plain_text = json.dumps(plain, ensure_ascii=False, separators=(",", ":"))
        rsa_key = load_pem_public_key(pub["pub"].strip().encode())
        enc_key = base64.b64encode(rsa_key.encrypt(key, asym_padding.PKCS1v15())).decode()
        body = {
            "req": "encrypted",
            "iv": base64.b64encode(iv).decode(),
            "rsa": enc_key,
            "aes": _aes_encrypt(plain_text, key, iv),
        }
        ws.send(json.dumps(body, separators=(",", ":")))
        resp = _recv(ws, plain["reqid"], timeout)

        if resp.get("result") != "succ":
            errno = resp.get("errno")
            if errno == 8192:
                raise FnosAuthError("飞牛账号或密码不对", 401, "bad_credentials")
            raise FnosAuthError("飞牛账号登录失败", 401, "login_failed")

        uid = resp.get("uid")
        if uid is None:
            raise FnosAuthError("飞牛登录返回异常", 502, "no_uid")
        return {
            "uid": int(uid),
            "admin": bool(resp.get("admin")),
            "token": resp.get("token") or "",
            "secret": resp.get("secret") or "",
        }
    finally:
        try:
            ws.close()
        except Exception:
            pass
