"""组装飞牛 FPK 应用包。

用法：
    python scripts/build_fpk.py            # 生成 dist/novelsite-<version>.fpk

流程：
1. 把 app/ 与 Dockerfile、requirements.txt 同步到 fpk/app/novelsite
2. 如果系统里有官方 fnpack，则调用 `fnpack build --nosign` 生成签名包
3. 没有 fnpack 时，按 FPK 目录规范打一个 tar.gz（同名 .fpk），用于结构自检与手动安装尝试
"""
import os
import os
import shutil
import sys
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FPK = ROOT / "fpk"
DIST = ROOT / "dist"

VERSION = "1.0.0"
for line in (FPK / "manifest").read_text(encoding="utf-8").splitlines():
    if line.startswith("version="):
        VERSION = line.split("=", 1)[1].strip()
        break


def sync_sources():
    """把后端源码同步到 fpk/app，原生 Python 方式运行（不再走 Docker 镜像构建）。"""
    target = FPK / "app"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(ROOT / "app", target)
    ui_src = ROOT / "packaging" / "ui"
    if ui_src.is_dir():
        shutil.copytree(ui_src, target / "ui")
    # 把 manifest 的 changelog 写进 app/notes.txt，供 /api/app/version 返回更新说明
    for line in (FPK / "manifest").read_text(encoding="utf-8").splitlines():
        if line.startswith("changelog="):
            (target / "notes.txt").write_text(line.split("=", 1)[1].strip(), encoding="utf-8")
            break
    print(f"[1/3] 源码已同步到 {target}")


def ensure_linux_fnpack(here: Path):
    """CI（Linux）上自动下载官方 fnpack，避免打成无效的 tar.gz 冒充 fpk。"""
    if sys.platform != "linux":
        return None
    cand = here / "fnpack"
    if cand.is_file():
        return str(cand)
    url = "https://static2.fnnas.com/fnpack/fnpack-1.3.4-linux-amd64"
    print(f"[2/3] 下载官方 fnpack：{url}")
    urllib.request.urlretrieve(url, cand)
    cand.chmod(0o755)
    return str(cand)


def find_fnpack():
    """优先用仓库 scripts/ 下自带的 fnpack（Windows 的 fnpack.exe 或 Linux 的 fnpack），其次找 PATH。"""
    here = Path(__file__).resolve().parent
    for name in ("fnpack.exe", "fnpack"):
        cand = here / name
        if cand.is_file():
            return str(cand)
    got = ensure_linux_fnpack(here)
    if got:
        return got
    return shutil.which("fnpack")


def build_with_fnpack():
    fnpack = find_fnpack()
    if fnpack is None:
        return None
    print(f"[2/3] 使用 fnpack 打包：{fnpack}")
    sign_dir = Path(os.environ.get("FNOS_SIGN_DIR", str(Path.home() / ".fnos-sign")))
    key = Path(os.environ.get("FNOS_SIGN_KEY", str(sign_dir / "developer.key")))
    crt = Path(os.environ.get("FNOS_SIGN_CRT", str(sign_dir / "developer.crt"))
    if key.is_file() and crt.is_file():
        print("[2/3] 检测到开发者证书，生成签名包")
        cmd = [fnpack, "build", "--key", str(key), "--cert", str(crt), "--directory", str(FPK)]
    else:
        print("[2/3] 未配置开发者证书，生成本地调试用 --nosign 包")
        cmd = [fnpack, "build", "--nosign", "--directory", str(FPK)]
    subprocess.run(cmd, cwd=FPK, check=True)
    for item in FPK.glob("*.fpk"):
        DIST.mkdir(exist_ok=True)
        out = DIST / f"novelsite-{VERSION}.fpk"
        shutil.move(str(item), out)
        print(f"[2/3] 已生成 {out}（{out.stat().st_size // 1024} KB）")
        return out
    return None


def build_tar():
    DIST.mkdir(exist_ok=True)
    out = DIST / f"novelsite-{VERSION}.fpk"
    print("[2/3] 未检测到 fnpack，按目录规范打包 tar.gz")
    files = sorted(p for p in FPK.rglob("*") if p.is_file())
    with tarfile.open(out, "w:gz") as tar:
        for p in files:
            rel = p.relative_to(FPK)
            tar.add(p, arcname=str(rel), recursive=False)
    print(f"[2/3] 已生成 {out}（{out.stat().st_size // 1024} KB）")
    return out


def main():
    sync_sources()
    out = build_with_fnpack() or build_tar()
    print(f"[3/3] 完成：{out}")


if __name__ == "__main__":
    main()

