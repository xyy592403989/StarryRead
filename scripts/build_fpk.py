"""组装飞牛 FPK 应用包（按 x86 / arm 分别出包）。

用法：
    python scripts/build_fpk.py            # 生成 dist/StarryRead-<version>-x86.fpk 和 -arm.fpk

流程：
1. 把 app/ 同步到 fpk/app，并把 packaging/ui 生成为 app/ui
2. 复制两份临时包目录，分别把 manifest 的 platform 改成 x86 / arm
3. 有官方 fnpack 时分别打包（有开发者证书则签名，否则 --nosign 本地调试）
4. 没有 fnpack 时按目录规范打 tar.gz，仅用于结构自检
"""
import os
import shutil
import sys
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FPK = ROOT / "fpk"
DIST = ROOT / "dist"
PLATFORMS = ("x86", "arm")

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
    for p in target.rglob("__pycache__"):
        shutil.rmtree(p, ignore_errors=True)
    for line in (FPK / "manifest").read_text(encoding="utf-8").splitlines():
        if line.startswith("changelog="):
            (target / "notes.txt").write_text(line.split("=", 1)[1].strip(), encoding="utf-8")
            break
    print(f"[1/4] 源码已同步到 {target}")


def ensure_linux_fnpack(here: Path):
    if sys.platform != "linux":
        return None
    cand = here / "fnpack"
    if cand.is_file():
        return str(cand)
    url = "https://static2.fnnas.com/fnpack/fnpack-1.3.4-linux-amd64"
    print(f"[2/4] 下载官方 fnpack：{url}")
    urllib.request.urlretrieve(url, cand)
    cand.chmod(0o755)
    return str(cand)


def find_fnpack():
    here = Path(__file__).resolve().parent
    for name in ("fnpack.exe", "fnpack"):
        cand = here / name
        if cand.is_file():
            return str(cand)
    got = ensure_linux_fnpack(here)
    if got:
        return got
    return shutil.which("fnpack")


def stage(platform: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=f"novelsite-{platform}-"))
    pkg = tmp / "pkg"
    shutil.copytree(FPK, pkg)
    # 内置 wheel 里 pypdfium2 / Pillow 带平台二进制，按架构只留对应的一份
    for wheel in (pkg / "app" / "wheels").glob("*.whl"):
        name = wheel.name.lower()
        if platform == "x86" and ("aarch64" in name or "arm64" in name):
            wheel.unlink()
        elif platform == "arm" and ("x86_64" in name or "amd64" in name):
            wheel.unlink()
    manifest = pkg / "manifest"
    lines = manifest.read_text(encoding="utf-8").splitlines()
    lines = [f"platform={platform}" if x.startswith("platform=") else x for x in lines]
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return pkg


def build_with_fnpack(src: Path, platform: str):
    fnpack = find_fnpack()
    if fnpack is None:
        return None
    sign_dir = Path(os.environ.get("FNOS_SIGN_DIR", str(Path.home() / ".fnos-sign")))
    key = Path(os.environ.get("FNOS_SIGN_KEY", str(sign_dir / "developer.key")))
    crt = Path(os.environ.get("FNOS_SIGN_CRT", str(sign_dir / "developer.crt")))
    if key.is_file() and crt.is_file():
        print(f"[3/4] {platform}: 使用开发者证书签名")
        cmd = [fnpack, "build", "--key", str(key), "--cert", str(crt), "--directory", str(src)]
    else:
        print(f"[3/4] {platform}: 未配置证书，生成 --nosign 本地调试包")
        cmd = [fnpack, "build", "--nosign", "--directory", str(src)]
    subprocess.run(cmd, cwd=src, check=True)
    for item in src.glob("*.fpk"):
        DIST.mkdir(exist_ok=True)
        out = DIST / f"StarryRead-{VERSION}-{platform}.fpk"
        shutil.move(str(item), out)
        print(f"[3/4] 已生成 {out}（{out.stat().st_size // 1024} KB）")
        return out
    return None


def build_tar(src: Path, platform: str):
    DIST.mkdir(exist_ok=True)
    out = DIST / f"StarryRead-{VERSION}-{platform}.fpk"
    print(f"[3/4] {platform}: 未检测到 fnpack，按目录规范打 tar.gz")
    files = sorted(p for p in src.rglob("*") if p.is_file())
    with tarfile.open(out, "w:gz") as tar:
        for p in files:
            rel = p.relative_to(src)
            tar.add(p, arcname=str(rel), recursive=False)
    print(f"[3/4] 已生成 {out}（{out.stat().st_size // 1024} KB）")
    return out


def main():
    sync_sources()
    outputs = []
    for platform in PLATFORMS:
        src = stage(platform)
        try:
            out = build_with_fnpack(src, platform) or build_tar(src, platform)
            outputs.append(out)
        finally:
            shutil.rmtree(src.parent, ignore_errors=True)
    print("[4/4] 完成：")
    for out in outputs:
        print(f"  {out}")


if __name__ == "__main__":
    main()
