"""局域网自动发现：手机 App 广播 UDP，服务端回自己的名字/端口。

浏览器拿不到 UDP，所以网页端只做按钮提示；安卓壳通过 UiNative.discoverServers()
发广播并接收，找到后把 host:port 填回登录页/连接页。
"""
import json
import os
import socket
import threading

MAGIC = b"NOVELSITE_DISCOVER_V1"
DEFAULT_PORT = 8099


def start_responder(get_info, http_port=8090):
    """后台线程监听 UDP 广播；端口被占用时静默跳过，不影响主服务。"""
    try:
        port = int(os.environ.get("DISCOVERY_PORT", str(DEFAULT_PORT)))
    except Exception:
        port = DEFAULT_PORT
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(1.2)
        sock.bind(("0.0.0.0", port))
    except Exception as e:
        print("局域网发现端口不可用，跳过：", e)
        return None

    def loop():
        while True:
            try:
                data, addr = sock.recvfrom(512)
            except socket.timeout:
                continue
            except Exception:
                break
            if data.strip() != MAGIC:
                continue
            try:
                info = get_info() or {}
                body = {
                    "magic": "NOVELSITE",
                    "name": str(info.get("name") or "星空书城"),
                    "version": str(info.get("version") or ""),
                    "port": int(http_port),
                }
                sock.sendto(json.dumps(body, ensure_ascii=False).encode("utf-8"), addr)
            except Exception:
                continue

    threading.Thread(target=loop, name="novelsite-discovery", daemon=True).start()
    return sock
