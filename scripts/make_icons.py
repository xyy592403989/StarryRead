from pathlib import Path
from PIL import Image

ROOT = Path(r"C:\Users\薛洋\DoubaoWork\chats\2026-11-27\new-chat-5\novel-site")
src = Image.open(ROOT / "docs" / "icon-source.png").convert("RGBA")


def save(img, rel, size):
    p = ROOT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    img.resize((size, size), Image.LANCZOS).save(p, "PNG")


save(src, "fpk/ICON.PNG", 64)
save(src, "fpk/ICON_256.PNG", 256)
save(src, "fpk/app/ui/images/icon_64.png", 64)
save(src, "fpk/app/ui/images/icon_256.png", 256)
save(src, "docs/icon.png", 512)
for dpi, size in [("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)]:
    save(src, f"android/app/src/main/res/mipmap-{dpi}/ic_launcher.png", size)
print("icons generated")
