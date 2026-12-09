import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "novel-site-source.zip"
EXCLUDE_DIRS = {".venv", "__pycache__", "dist", "data", "fpk/app/novelsite"}
OUT.parent.mkdir(exist_ok=True)

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT).as_posix()
        if any(rel.startswith(d) for d in EXCLUDE_DIRS):
            continue
        if rel.endswith((".pyc", ".fpk")) or rel == "docs/icon-source.png":
            continue
        z.write(p, arcname=rel)

print("zip:", OUT, OUT.stat().st_size // 1024, "KB")
