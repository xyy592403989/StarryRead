"""把本目录推到 GitHub，不需要本机装 git。

用法（PowerShell）：
    $env:GH_TOKEN="ghp_xxx"
    $env:GH_OWNER="你的GitHub用户名"
    $env:GH_REPO="novel-site"
    python scripts/push_github.py

token 需要 `repo` 权限（classic PAT）或 "Contents: Read and write" + "Administration: Read and write"（fine-grained）。
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com"

EXCLUDE_DIRS = {".venv", "__pycache__", ".git", "data", "dist", ".gradle", "build"}
EXCLUDE_PREFIXES = {"fpk/app/"}
EXCLUDE_FILES = {"icon-source.png", "local.properties", "app.db", "fnpack.exe", "fnpack", "novelsite_debug.log"}


def call(method, path, payload=None, token=""):
    url = path if path.startswith("http") else API + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + token)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "novel-site-pusher")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
            return r.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = {"message": body}
        return e.code, parsed


def iter_files():
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        rel_posix = rel.as_posix()
        if any(rel_posix.startswith(pre) for pre in EXCLUDE_PREFIXES):
            continue
        parts = set(rel.parts)
        if parts & EXCLUDE_DIRS:
            continue
        if p.name in EXCLUDE_FILES:
            continue
        if p.name.endswith((".pyc", ".fpk")):
            continue
        yield p, rel.as_posix()


def main():
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        sys.exit("缺少环境变量 GH_TOKEN")
    owner = os.environ.get("GH_OWNER", "").strip()
    repo = os.environ.get("GH_REPO", "novel-site").strip()

    if not owner:
        code, me = call("GET", "/user", token=token)
        if code != 200:
            sys.exit(f"读取 GitHub 用户失败：{code} {me}")
        owner = me["login"]
    print(f"目标仓库：{owner}/{repo}")

    desc = "自建小说阅读站：FastAPI + SQLite，飞牛 FPK / Docker / 安卓 APK"
    code, body = call("POST", "/user/repos", {
        "name": repo, "description": desc, "private": False,
        "has_issues": True, "has_wiki": False,
    }, token=token)
    if code not in (200, 201):
        if code == 422:
            print("仓库已存在，直接覆盖内容")
        else:
            sys.exit(f"创建仓库失败：{code} {body}")
    else:
        print("仓库已创建")

    full = f"{owner}/{repo}"
    code, ref = call("GET", f"/repos/{full}/git/ref/heads/main", token=token)
    if code != 200:
        # 空仓库无法直接建 blob，先用 contents API 落一个初始提交
        print("空仓库，先初始化 main 分支")
        code, init = call("PUT", f"/repos/{full}/contents/README.md", {
            "message": "chore: init repository",
            "content": base64.b64encode("# novel-site\n".encode()).decode(),
        }, token=token)
        if code not in (200, 201):
            sys.exit(f"初始化仓库失败：{code} {init}")
        code, ref = call("GET", f"/repos/{full}/git/ref/heads/main", token=token)
    parent = ref.get("object", {}).get("sha") if code == 200 else None
    print("当前提交：", parent or "（空仓库）")

    tree = []
    for file, rel in iter_files():
        raw = base64.b64encode(file.read_bytes()).decode()
        code, blob = call("POST", f"/repos/{full}/git/blobs", {"content": raw, "encoding": "base64"}, token=token)
        if code != 201:
            sys.exit(f"上传 {rel} 失败：{code} {blob}")
        mode = "100755" if rel.startswith("fpk/cmd/") or rel.startswith("scripts/") and rel.endswith(".sh") else "100644"
        tree.append({"path": rel, "mode": mode, "type": "blob", "sha": blob["sha"]})
        print("  +", rel)

    code, tree_res = call("POST", f"/repos/{full}/git/trees", {"tree": tree}, token=token)
    if code != 201:
        sys.exit(f"创建文件树失败：{code} {tree_res}")

    payload = {"tree": tree_res["sha"], "message": "feat: 番茄书城（飞牛 FPK / Docker / 安卓 APK）"}
    if parent:
        payload["parents"] = [parent]
    code, commit = call("POST", f"/repos/{full}/git/commits", payload, token=token)
    if code not in (200, 201):
        sys.exit(f"创建提交失败：{code} {commit}")

    if parent:
        code, r = call("PATCH", f"/repos/{full}/git/refs/heads/main", {"sha": commit["sha"], "force": False}, token=token)
    else:
        code, r = call("POST", f"/repos/{full}/git/refs", {"ref": "refs/heads/main", "sha": commit["sha"]}, token=token)
    if code not in (200, 201):
        sys.exit(f"更新分支失败：{code} {r}")

    call("PUT", f"/repos/{full}/topics", {"names": ["fastapi", "novel", "fnos", "docker", "android"]}, token=token)
    print(f"\n完成：https://github.com/{full}")


if __name__ == "__main__":
    main()


